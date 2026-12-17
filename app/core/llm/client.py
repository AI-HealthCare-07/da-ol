"""Claude 호출 공용 클라이언트 (#102, ARCHITECTURE D7·NFR-006).

- 앱 전체에서 LlmClient 하나를 씁니다. 안의 Semaphore로 동시 호출 수를 제한합니다.
- 재시도: 429·5xx·연결 오류는 SDK 내장 재시도(LLM_SDK_MAX_RETRIES)가 맡고, 형식 오류 재요청은 부르는 쪽이 맡습니다.
- temperature는 보내지 않습니다. Haiku 5.5는 기본값이 아닌 temperature에 400을 냅니다(NFR-017과의 차이는 D7에 기록).
- 호출마다 llm_call_logs에 메타 정보만 남깁니다(본문 저장 금지). 에러 종류는 앱 로그에 종류 이름만 남깁니다.
"""

from __future__ import annotations

import asyncio
import logging
import time
from functools import lru_cache
from typing import Any

import anthropic

from app.core import config
from app.core.llm.prompts import PromptNotRegistered, PromptRef, get_prompt_version_id, load_prompt_text
from app.models.enums import LlmPurpose, SignupType
from app.models.guides import PromptVersion
from app.models.llm_logs import LlmCallLog
from app.models.users import User

logger = logging.getLogger(__name__)


class LlmCallFailed(Exception):  # noqa: N818
    """kind: refusal / max_tokens / empty / api / prompt. 메시지에 프롬프트·응답 글자를 넣지 않습니다.
    detail: API 오류의 종류 이름과 상태 코드만(예: "AuthenticationError status=401"). API 오류 메시지 본문은 넣지 않습니다."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind} ({detail})" if detail else kind)
        self.kind = kind
        self.detail = detail


def _api_error_detail(e: anthropic.APIError) -> str:
    status = getattr(e, "status_code", None)
    return f"{type(e).__name__} status={status}" if status is not None else type(e).__name__


class LlmClient:
    def __init__(self, anthropic_client: Any, *, model: str, max_concurrency: int):
        self._api = anthropic_client
        self.model = model
        self._limit = asyncio.Semaphore(max_concurrency)
        self._checked_models: set[int] = set()

    async def complete(
        self,
        *,
        purpose: LlmPurpose,
        prompt: PromptRef,
        user_content: str,
        user_id: int | None,
        max_tokens: int,
        json_schema: dict | None = None,
        effort: str = "low",
    ) -> str:
        try:
            prompt_version_id = await get_prompt_version_id(prompt)
        except PromptNotRegistered:
            logger.warning("llm call failed: purpose=%s kind=prompt", purpose.value)
            raise LlmCallFailed("prompt") from None
        await self._warn_model_mismatch(prompt_version_id)
        # 호출 전에 한 번 정해 둠. 호출 도중 데모 회원이 지워져도 데모 비용으로 남음(USER-014, 명세 7장)
        is_demo = user_id is not None and await User.filter(id=user_id, signup_type=SignupType.DEMO).exists()

        output_config: dict[str, Any] = {"effort": effort}
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}

        response = None
        success = False
        started = time.monotonic()
        try:
            async with self._limit:
                started = time.monotonic()  # latency_ms는 API 호출 시간만(동시 호출 대기 제외)
                try:
                    response = await self._api.messages.create(
                        model=self.model,
                        max_tokens=max_tokens,
                        system=load_prompt_text(prompt),
                        messages=[{"role": "user", "content": user_content}],
                        output_config=output_config,
                    )
                except anthropic.APIError as e:
                    raise LlmCallFailed("api", _api_error_detail(e)) from None
            text = _text_of(response)
            success = True
            return text
        except LlmCallFailed as e:
            logger.warning("llm call failed: purpose=%s kind=%s %s", purpose.value, e.kind, e.detail)
            raise
        finally:
            await self._save_log(
                purpose=purpose,
                prompt_version_id=prompt_version_id,
                user_id=user_id,
                is_demo=is_demo,
                response=response,
                latency_ms=int((time.monotonic() - started) * 1000),
                success=success,
            )

    async def _warn_model_mismatch(self, prompt_version_id: int) -> None:
        if prompt_version_id in self._checked_models:
            return
        self._checked_models.add(prompt_version_id)
        row = await PromptVersion.get_or_none(id=prompt_version_id)
        if row is not None and row.model != self.model:
            logger.warning("llm model differs from prompt_versions.model: prompt_version_id=%s", prompt_version_id)

    async def _save_log(
        self,
        *,
        purpose: LlmPurpose,
        prompt_version_id: int,
        user_id: int | None,
        is_demo: bool,
        response: Any,
        latency_ms: int,
        success: bool,
    ) -> None:
        usage = getattr(response, "usage", None)
        try:
            if user_id is not None and not await User.filter(id=user_id).exists():
                user_id = None  # 호출 중 회원이 지워짐. 없는 회원으로 넣으면 외래 키 오류로 기록이 사라짐
            await LlmCallLog.create(
                user_id=user_id,
                purpose=purpose,
                model=self.model,
                prompt_version_id=prompt_version_id,
                input_tokens=getattr(usage, "input_tokens", 0) or 0,
                output_tokens=getattr(usage, "output_tokens", 0) or 0,
                cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
                latency_ms=latency_ms,
                success=success,
                is_demo=is_demo,
            )
        except Exception as e:
            logger.warning("llm call log save failed: error=%s", type(e).__name__)


def _text_of(response: Any) -> str:
    if response.stop_reason in ("refusal", "max_tokens"):
        raise LlmCallFailed(response.stop_reason)
    text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
    if not text.strip():
        raise LlmCallFailed("empty")
    return text


def build_llm_client(model: str | None = None) -> LlmClient:
    """model이 있으면 해당 모델, 없으면 설정값(`LLM_MODEL`)으로 클라이언트를 생성합니다. 모델 비교 스크립트(이슈#72)에서 model을 지정합니다.
    앱 코드는 이 함수를 직접 부르지 말고 `get_llm_client()`만 씁니다(동시 호출 제한을 앱 전체가 공유)."""
    if not config.ANTHROPIC_API_KEY:
        raise ValueError("ANTHROPIC_API_KEY가 비어 있어요")
    api = anthropic.AsyncAnthropic(
        api_key=config.ANTHROPIC_API_KEY,
        timeout=config.LLM_TIMEOUT_SEC,
        max_retries=config.LLM_SDK_MAX_RETRIES,
    )
    return LlmClient(api, model=model or config.LLM_MODEL, max_concurrency=config.LLM_MAX_CONCURRENCY)


@lru_cache(maxsize=1)
def get_llm_client() -> LlmClient:
    """앱 전체에서 공유하는 LlmClient 인스턴스. 처방 인식과 가이드 생성이 동시 호출 제한(`LLM_MAX_CONCURRENCY`)을 함께 사용합니다.
    API 키가 없으면 `ValueError`를 발생시킵니다. 예외 발생 시에는 캐시에 저장되지 않으므로, 키 설정 후 재호출하면 새로 생성합니다.
    """
    return build_llm_client()
