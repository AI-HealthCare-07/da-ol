"""공용 LLM 클라이언트(app/core/llm/client.py) 테스트. 실제 Claude는 부르지 않습니다(FakeAnthropic)."""

import asyncio
import logging
from contextlib import aclosing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import anthropic
import anyio
import httpx2
import pytest
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.llm import client as client_mod
from app.core.llm.client import LlmCallFailed, LlmClient, build_llm_client, get_llm_client
from app.core.llm.prompts import (
    CHAT_V1,
    GUIDE_MEDICATION_V2,
    PARSE_DOCUMENT_V1,
    load_prompt_text,
    register_prompts,
    reset_prompt_cache,
)
from app.models.enums import LlmPurpose, PromptKind, SignupType
from app.models.guides import PromptVersion
from app.models.llm_logs import LlmCallLog
from app.models.users import User
from app.tests.core.fakes import FakeAnthropic, stream_response, text_response, thinking_only_response

MODEL = "claude-haiku-5-5"
SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"], "additionalProperties": False}
SECRET_LINE = "[p1-l3] 노바스크정 5mg"


class TestLlmClient(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        reset_prompt_cache()
        await LlmCallLog.all().delete()
        await PromptVersion.all().delete()
        await register_prompts(MODEL)
        self.pv = await PromptVersion.get(kind=PromptKind.PARSE_DOCUMENT, version="v1")
        self.user = await User.create(kakao_id="llm-1", nickname="llm", email="llm@example.com")

    def client(self, responses, **kw) -> tuple[LlmClient, FakeAnthropic]:
        fake = FakeAnthropic(responses, delay=kw.pop("delay", 0.0))
        return LlmClient(fake, model=MODEL, max_concurrency=kw.pop("max_concurrency", 4)), fake

    async def call(self, c: LlmClient, **kw) -> str:
        args = dict(
            purpose=LlmPurpose.PARSE,
            prompt=PARSE_DOCUMENT_V1,
            user_content=SECRET_LINE,
            user_id=self.user.id,
            max_tokens=1000,
            json_schema=SCHEMA,
        )
        args.update(kw)
        return await c.complete(**args)

    async def test_success_returns_text_and_logs(self):
        c, _ = self.client([text_response('{"a": "x"}', input_tokens=120, output_tokens=30, cache_read=5)])
        assert await self.call(c) == '{"a": "x"}'
        log = await LlmCallLog.get()
        assert log.success is True
        assert log.purpose == LlmPurpose.PARSE
        assert log.prompt_version_id == self.pv.id
        assert (log.input_tokens, log.output_tokens, log.cache_read_tokens) == (120, 30, 5)
        assert log.user_id == self.user.id
        assert log.model == MODEL
        assert log.latency_ms >= 0

    async def test_request_has_no_temperature_and_has_schema(self):
        c, fake = self.client([text_response("{}")])
        await self.call(c)
        req = fake.calls[0]
        assert "temperature" not in req
        assert "thinking" not in req
        assert req["model"] == MODEL
        assert req["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
        assert req["output_config"]["effort"] == "low"
        assert req["system"] == load_prompt_text(PARSE_DOCUMENT_V1)
        assert req["messages"] == [{"role": "user", "content": SECRET_LINE}]

    async def test_no_schema_means_no_format(self):
        c, fake = self.client([text_response("hi")])
        await self.call(c, json_schema=None)
        assert "format" not in fake.calls[0]["output_config"]

    async def test_refusal_fails_and_logs(self):
        c, _ = self.client([text_response("", stop_reason="refusal", input_tokens=50, output_tokens=3)])
        with pytest.raises(LlmCallFailed) as e:
            await self.call(c)
        assert e.value.kind == "refusal"
        log = await LlmCallLog.get()
        assert log.success is False
        assert (log.input_tokens, log.output_tokens) == (50, 3)

    async def test_max_tokens_fails(self):
        c, _ = self.client([text_response('{"a":', stop_reason="max_tokens")])
        with pytest.raises(LlmCallFailed) as e:
            await self.call(c)
        assert e.value.kind == "max_tokens"

    async def test_thinking_only_response_fails(self):
        c, _ = self.client([thinking_only_response()])
        with pytest.raises(LlmCallFailed) as e:
            await self.call(c)
        assert e.value.kind == "empty"
        assert (await LlmCallLog.get()).success is False

    async def test_api_error_fails_with_zero_tokens(self):
        err = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
        c, _ = self.client([err])
        with pytest.raises(LlmCallFailed) as e:
            await self.call(c)
        assert e.value.kind == "api"
        assert e.value.__cause__ is None
        log = await LlmCallLog.get()
        assert (log.success, log.input_tokens, log.output_tokens) == (False, 0, 0)

    async def test_api_status_error_shows_type_and_status_only(self):
        req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        body = {"error": {"type": "authentication_error", "message": "노바스크정 secret detail"}}
        err = anthropic.AuthenticationError(
            "노바스크정 secret detail", response=httpx2.Response(401, request=req, json=body), body=body
        )
        c, _ = self.client([err])
        with self.assertLogs(client_mod.logger, level=logging.WARNING) as logs:
            with pytest.raises(LlmCallFailed) as e:
                await self.call(c)
        assert e.value.detail == "AuthenticationError status=401"
        assert "AuthenticationError status=401" in str(e.value)
        joined = "\n".join(logs.output)
        assert "AuthenticationError" in joined and "401" in joined
        assert "노바스크" not in joined + str(e.value)

    async def test_unregistered_prompt_fails(self):
        await PromptVersion.all().delete()
        reset_prompt_cache()
        c, fake = self.client([text_response("{}")])
        with pytest.raises(LlmCallFailed) as e:
            await self.call(c)
        assert e.value.kind == "prompt"
        assert fake.calls == []

    async def test_log_save_failure_is_swallowed(self):
        c, _ = self.client([text_response("{}")])
        with patch.object(LlmCallLog, "create", side_effect=RuntimeError("db down")):
            assert await self.call(c) == "{}"

    # ---- 데모 회원 여부 기록 (REQ-USER-014, 명세 7장 llm_call_logs.is_demo) ----
    async def demo_user(self) -> User:
        return await User.create(kakao_id="demo:llm", nickname="체험llm", signup_type=SignupType.DEMO)

    async def test_demo_user_call_is_logged_as_demo(self):
        demo = await self.demo_user()
        c, _ = self.client([text_response("{}")])
        await self.call(c, user_id=demo.id)
        assert (await LlmCallLog.get()).is_demo is True

    async def test_kakao_user_and_no_user_calls_are_not_demo(self):
        c, _ = self.client([text_response("{}"), text_response("{}")])
        await self.call(c)
        await self.call(c, user_id=None)
        assert [log.is_demo for log in await LlmCallLog.all()] == [False, False]

    async def test_demo_user_deleted_during_call_stays_demo(self):
        # 24시간 정리가 호출 도중 회원을 지워도 데모 비용으로 남아야 함
        demo = await self.demo_user()
        c, fake = self.client([text_response("{}")])
        answer = fake.messages.create

        async def delete_user_then_answer(**kwargs):
            await User.filter(id=demo.id).delete()
            return await answer(**kwargs)

        fake.messages = SimpleNamespace(create=delete_user_then_answer)
        assert await self.call(c, user_id=demo.id) == "{}"
        log = await LlmCallLog.get()
        assert (log.is_demo, log.user_id, log.success) == (True, None, True)

    async def test_concurrency_limit(self):
        c, fake = self.client([text_response("{}") for _ in range(3)], delay=0.05, max_concurrency=1)
        await asyncio.gather(*(self.call(c) for _ in range(3)))
        assert fake.max_in_flight == 1

    async def test_latency_excludes_concurrency_wait(self):
        # 동시 호출 1개, API 0.2초 × 3건: 대기를 넣으면 마지막 건이 약 600ms로 쌓임
        c, _ = self.client([text_response("{}") for _ in range(3)], delay=0.2, max_concurrency=1)
        await asyncio.gather(*(self.call(c) for _ in range(3)))
        latencies = [log.latency_ms for log in await LlmCallLog.all()]
        assert len(latencies) == 3
        assert max(latencies) < 380

    async def test_failure_log_has_no_content(self):
        c, _ = self.client([text_response("노바스크정", stop_reason="refusal")])
        with self.assertLogs(client_mod.logger, level=logging.WARNING) as logs:
            with pytest.raises(LlmCallFailed):
                await self.call(c)
        joined = "\n".join(logs.output)
        assert "노바스크" not in joined
        assert "refusal" in joined

    async def test_model_mismatch_warns(self):
        await PromptVersion.filter(id=self.pv.id).update(model="other-model")
        c, _ = self.client([text_response("{}")])
        with self.assertLogs(client_mod.logger, level=logging.WARNING) as logs:
            await self.call(c)
        assert any("model" in line for line in logs.output)

    async def test_model_follows_prompt(self):
        """모델을 지정하지 않은 클라이언트는 프롬프트별 모델로 호출합니다(복약 가이드 v2만 따로 정함, #313)."""
        fake = FakeAnthropic([text_response("{}"), text_response("{}")])
        c = LlmClient(fake, model=None, max_concurrency=4)
        with patch.object(config, "LLM_GUIDE_MEDICATION_MODEL", "guide-model"):
            await self.call(c)
            await self.call(c, purpose=LlmPurpose.GUIDE, prompt=GUIDE_MEDICATION_V2)
        expected = [config.LLM_MODEL, "guide-model"]
        assert [req["model"] for req in fake.calls] == expected
        assert [log.model for log in await LlmCallLog.all().order_by("id")] == expected

    async def test_timeout_is_sent_only_when_given(self):
        """호출별 제한을 넘기면 그 값으로, 아니면 클라이언트 기본값(LLM_TIMEOUT_SEC)으로 호출합니다."""
        c, fake = self.client([text_response("{}"), text_response("{}")])
        await self.call(c)
        await self.call(c, timeout=60.0)
        assert "timeout" not in fake.calls[0]
        assert fake.calls[1]["timeout"] == 60.0

    def test_default_models_are_haiku(self):
        """기본 모델은 모두 Haiku입니다(복약 가이드는 effort high, 12/19 결정)."""
        fields = type(config).model_fields
        assert fields["LLM_MODEL"].default == MODEL
        assert fields["LLM_GUIDE_MEDICATION_MODEL"].default == MODEL

    async def collect(self, c: LlmClient, **kw) -> list[str]:
        args = dict(
            purpose=LlmPurpose.CHAT,
            prompt=CHAT_V1,
            messages=[{"role": "user", "content": SECRET_LINE}],
            user_id=self.user.id,
            max_tokens=1000,
        )
        args.update(kw)
        return [text async for text in c.stream(**args)]

    async def test_stream_yields_chunks_and_logs(self):
        c, fake = self.client([stream_response(["가상정은 ", "식후에 드세요."], output_tokens=12)])
        assert await self.collect(c) == ["가상정은 ", "식후에 드세요."]
        log = await LlmCallLog.get()
        assert (log.success, log.purpose, log.output_tokens) == (True, LlmPurpose.CHAT, 12)
        assert log.prompt_version_id == (await PromptVersion.get(kind=PromptKind.CHAT, version="v1")).id
        assert fake.streams[0].closed is True

    async def test_stream_model_follows_prompt(self):
        """스트림도 프롬프트별 모델로 호출하고 기록합니다(#313 리뷰)."""
        fake = FakeAnthropic([stream_response(["답"]), stream_response(["답"])])
        c = LlmClient(fake, model=None, max_concurrency=4)
        with patch.object(config, "LLM_GUIDE_MEDICATION_MODEL", "guide-model"):
            await self.collect(c)
            await self.collect(c, purpose=LlmPurpose.GUIDE, prompt=GUIDE_MEDICATION_V2)
        expected = [config.LLM_MODEL, "guide-model"]
        assert [req["model"] for req in fake.calls] == expected
        assert [log.model for log in await LlmCallLog.all().order_by("id")] == expected

    async def test_stream_demo_user_is_logged_as_demo(self):
        # 데모 챗봇 답변도 데모 전체 하루 상한에 들어가야 함(USER-014, 명세 7장)
        demo = await self.demo_user()
        c, _ = self.client([stream_response(["답"]), stream_response(["답"])])
        await self.collect(c, user_id=demo.id)
        await self.collect(c)
        assert [log.is_demo for log in await LlmCallLog.all().order_by("id")] == [True, False]

    async def test_stream_request_shape(self):
        messages = [{"role": "user", "content": "이전 질문"}, {"role": "assistant", "content": "이전 답"}]
        messages.append({"role": "user", "content": SECRET_LINE})
        c, fake = self.client([stream_response(["답"])])
        await self.collect(c, messages=messages)
        req = fake.calls[0]
        assert "temperature" not in req and "thinking" not in req
        assert req["system"] == load_prompt_text(CHAT_V1)
        assert req["messages"] == messages
        assert req["output_config"] == {"effort": "low"}

    async def test_stream_refusal_after_chunks_fails_and_logs(self):
        # 조각 전송 이후 `refusal` 발생 시에도 실패 처리(호출부에서 `error` 이벤트 송출)
        c, _ = self.client([stream_response(["가상정은 "], stop_reason="refusal")])
        got = []
        with pytest.raises(LlmCallFailed) as e:
            async for text in c.stream(
                purpose=LlmPurpose.CHAT, prompt=CHAT_V1, messages=[], user_id=self.user.id, max_tokens=1000
            ):
                got.append(text)
        assert got == ["가상정은 "]
        assert e.value.kind == "refusal"
        assert (await LlmCallLog.get()).success is False

    async def test_stream_empty_fails(self):
        c, _ = self.client([stream_response([])])
        with pytest.raises(LlmCallFailed) as e:
            await self.collect(c)
        assert e.value.kind == "empty"

    async def test_stream_api_error_fails_with_zero_tokens(self):
        err = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
        c, _ = self.client([err])
        with pytest.raises(LlmCallFailed) as e:
            await self.collect(c)
        assert e.value.kind == "api"
        log = await LlmCallLog.get()
        assert (log.success, log.input_tokens, log.output_tokens) == (False, 0, 0)

    async def test_stream_close_midway_closes_claude_stream(self):
        # 회원 연결 종료: 첫 청크 이후 중단 시 `Claude` 스트림 종료, 실패 기록 1건
        c, fake = self.client([stream_response(["가상정은 ", "식후에 ", "드세요."])])
        async with aclosing(
            c.stream(purpose=LlmPurpose.CHAT, prompt=CHAT_V1, messages=[], user_id=self.user.id, max_tokens=1000)
        ) as chunks:
            async for _ in chunks:
                break
        assert fake.streams[0].closed is True
        log = await LlmCallLog.get()
        assert (log.success, log.output_tokens) == (False, 0)

    async def test_stream_cancelled_still_logs(self):
        # 회원 연결 종료로 인한 `Starlette` 작업 취소 시에도 Claude 스트림 종료, 실패 기록 1건
        c, fake = self.client([stream_response(["가상정은 ", "식후에 ", "드세요."])])
        saved: list[bool] = []
        save_log = LlmClient._save_log

        async def slow_save_log(self, **kwargs) -> None:
            await asyncio.sleep(0.01)  # DB 응답 대기 중 취소 재현
            await save_log(self, **kwargs)
            saved.append(kwargs["success"])

        async def consume() -> None:
            async with aclosing(
                c.stream(purpose=LlmPurpose.CHAT, prompt=CHAT_V1, messages=[], user_id=self.user.id, max_tokens=1000)
            ) as chunks:
                async for _ in chunks:
                    await anyio.sleep(10)  # 응답 송출 중 회원 연결 종료

        with patch.object(LlmClient, "_save_log", slow_save_log):
            async with anyio.create_task_group() as tg:
                tg.start_soon(consume)
                await anyio.sleep(0.05)
                tg.cancel_scope.cancel()
            assert fake.streams[0].closed is True
            assert saved == [False]
            assert (await LlmCallLog.get()).success is False


def test_build_without_key_raises(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    with pytest.raises(ValueError):
        build_llm_client()


def test_build_with_key_uses_settings(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key-not-real")
    c = build_llm_client()
    assert c.model is None  # 프롬프트별 모델(prompt_model)


def test_build_with_model_uses_given_model(monkeypatch):
    """모델 비교 스크립트(이슈#72)는 설정과 다른 모델을 지정합니다."""
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key-not-real")
    assert build_llm_client("claude-sonnet-5-5").model == "claude-sonnet-5-5"


def test_get_llm_client_returns_same_client(monkeypatch):
    """처방 인식·가이드 생성이 공유하는 LlmClient 인스턴스입니다(동시 호출 제한 공유, #183리뷰)."""
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key-not-real")
    get_llm_client.cache_clear()
    try:
        assert get_llm_client() is get_llm_client()
    finally:
        get_llm_client.cache_clear()


def test_prompt_dir_has_parse_document_v1():
    assert (Path(client_mod.__file__).parent / "prompts" / "parse_document_v1.md").exists()


def test_prompt_dir_has_chat_v1():
    assert (Path(client_mod.__file__).parent / "prompts" / "chat_v1.md").exists()


def test_prompt_dir_has_chat_v2():
    assert (Path(client_mod.__file__).parent / "prompts" / "chat_v2.md").exists()
