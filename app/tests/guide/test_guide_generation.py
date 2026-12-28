"""가이드 생성 시작·실행(app/services/guide_service.py) 테스트. 테스트 DB를 사용합니다."""

import asyncio
import json
import logging
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.llm.client import LlmCallFailed, get_llm_client
from app.core.llm.prompts import PromptRef, prompt_model, reset_prompt_cache
from app.core.queue import enqueue_guide
from app.models.drugs import Drug
from app.models.enums import (
    AttemptType,
    ConditionCode,
    DrugDataSource,
    GuideStatus,
    GuideType,
    PrescriptionSource,
    PromptKind,
)
from app.models.guides import Guide, GuideAttempt, PromptVersion
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.server_logs import ServerLog
from app.models.users import HealthProfile, User, UserCondition
from app.services import guide_service
from app.services.drug_names import clear_drug_names_cache
from app.services.guide_service import _medication_writer, run_guide_generation, start_guide_generation
from app.services.guide_verify import VerifyError, verify_guide
from app.services.lifestyle_guide import LIFESTYLE_PROMPT
from app.services.medication_guide import MEDICATION_PROMPT
from app.services.prescription_query import PrescriptionNotFoundError
from app.tests.prescription import test_confirmed_prescription as seed

# 가짜 LLM 응답 (Case 01 두 약 중 첫 약 d1만 공공데이터와 일치)
LLM_TEXT = json.dumps(
    {"drugs": [{"drug_no": "d1", "cautions": ["어지러울 수 있어요."], "side_effects": [], "see_doctor_if": []}]}
)


async def same_embedding(texts, **_):
    """모든 문장이 같은 방향 → 유사도 1.0 (근거 있음)."""
    return [[1.0, 0.0] for _ in texts]


async def distinct_embedding(texts, **_):
    """문장마다 다른 축 → 유사도 0.0 (근거 없음)."""
    return [[1.0 if i == k else 0.0 for i in range(len(texts))] for k in range(len(texts))]


class FakeWriter:
    """`MedicationWriter`의 테스트용 대역으로 전달받은 약 목록을 `drugs`에 기록하고, 준비한 응답을 반환하거나 예외를 발생시킵니다.
    delay: 응답 지연 재현을 위한 대기 시간(초 단위)"""

    def __init__(self, result: str | Exception, delay: float = 0):
        self.result = result
        self.delay = delay
        self.drugs: list = []

    async def write(self, drugs, *, user_id):
        self.drugs = drugs
        await asyncio.sleep(self.delay)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class GuideGenerationTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-guide", nickname="가이드테스터")
        self.prescription = await Prescription.create(user=self.user, source=PrescriptionSource.MANUAL)

    async def test_start_makes_two_generating_guides(self):
        tasks = BackgroundTasks()
        async with in_transaction() as db:
            guide_ids = await start_guide_generation(db, self.prescription.id, tasks)

        assert set(guide_ids) == {"medication", "lifestyle"}
        guides = await Guide.filter(prescription_id=self.prescription.id).order_by("id")
        assert [(g.guide_type, g.status, g.user_id) for g in guides] == [
            (GuideType.MEDICATION, GuideStatus.GENERATING, self.user.id),
            (GuideType.LIFESTYLE, GuideStatus.GENERATING, self.user.id),
        ]

    async def test_start_registers_one_task_per_guide(self):
        tasks = BackgroundTasks()
        async with in_transaction() as db:
            guide_ids = await start_guide_generation(db, self.prescription.id, tasks)

        assert [(task.func, task.args) for task in tasks.tasks] == [
            (enqueue_guide, (guide_ids["medication"],)),
            (enqueue_guide, (guide_ids["lifestyle"],)),
        ]

    async def test_start_rolls_back_with_prescription(self):
        """처방 저장이 실패해 트랜잭션이 취소되면 가이드 행도 남지 않아요(같은 트랜잭션)."""
        try:
            async with in_transaction() as db:
                await start_guide_generation(db, self.prescription.id, BackgroundTasks())
                raise RuntimeError("처방 저장 실패")
        except RuntimeError:
            pass

        assert await Guide.filter(prescription_id=self.prescription.id).count() == 0

    async def test_run_with_unknown_guide_does_nothing(self):
        await run_guide_generation(999999)

    async def test_run_does_not_touch_finished_guide(self):
        """이미 끝난 가이드에 대한 늦게 시작한 작업의 덮어쓰기 방지"""
        async with in_transaction() as db:
            guide_ids = await start_guide_generation(db, self.prescription.id, BackgroundTasks())
        await Guide.filter(id=guide_ids["medication"]).update(status=GuideStatus.COMPLETED, content={"drugs": []})

        await run_guide_generation(guide_ids["medication"])

        guide = await Guide.get(id=guide_ids["medication"])
        assert guide.status == GuideStatus.COMPLETED
        assert guide.content == {"drugs": []}

    async def test_run_updates_updated_at(self):
        """상태를 바꿀 때 updated_at도 현재 시각으로 바뀜."""
        async with in_transaction() as db:
            guide_ids = await start_guide_generation(db, self.prescription.id, BackgroundTasks())
        old = datetime(2026, 1, 1, tzinfo=config.TIMEZONE)
        await Guide.filter(id=guide_ids["lifestyle"]).update(updated_at=old)

        await run_guide_generation(guide_ids["lifestyle"])

        guide = await Guide.get(id=guide_ids["lifestyle"])
        assert guide.updated_at > old


class MedicationGenerationTest(TestCase):
    """복약 가이드 생성 연결 (7-7 처리 순서 2~6). 처방은 공용 테스트 처방 Case 01, LLM은 가짜."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        clear_drug_names_cache()  # 다른 테스트에서 사용한 상표명 사전 데이터 제거
        reset_prompt_cache()  # 다른 테스트가 남긴 프롬프트 버전 id 제거 (VERI-006에서 가이드마다 조회)
        self.user = await User.create(kakao_id="kakao-med-guide", nickname="복약가이드테스터")
        self.amozaltan = await Drug.create(
            item_seq="TEST_2001",
            item_name="아모잘탄정5/50밀리그램",
            item_name_norm="아모잘탄정5/50mg",
            data_fetched_at=date(2026, 11, 20),
            data_source=DrugDataSource.EASY_DRUG,
            precautions="어지러움이 나타날 수 있습니다.",
            is_oral=True,
        )
        rx = await seed.create_seed_prescription(self.user, 1, {"SEED_1001": self.amozaltan})
        async with in_transaction() as db:
            self.guide_id = (await start_guide_generation(db, rx.id, BackgroundTasks()))["medication"]

    async def asyncTearDown(self):
        clear_drug_names_cache()
        await super().asyncTearDown()

    async def test_completed_with_llm_text(self):
        writer = FakeWriter(LLM_TEXT)

        await run_guide_generation(self.guide_id, writer)

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.COMPLETED
        assert [(d.drug_name, d.has_public_data) for d in writer.drugs] == [
            ("아모잘탄정5/50밀리그램", True),
            ("리바로정 2mg", False),
        ]
        assert guide.content["drugs"][0]["cautions"][0]["text"] == "어지러울 수 있어요."
        assert guide.content["drugs"][1]["cautions"] == []

    async def test_deleted_guide_during_write_only_warns(self):
        # 24시간 정리가 생성 도중 데모 회원을 지움(REQ-USER-014). 회원을 지우면 가이드도 CASCADE로 지워짐
        user_id = self.user.id

        class DeletingWriter(FakeWriter):
            async def write(self, drugs, *, user_id):
                await User.filter(id=owner_id).delete()
                return await super().write(drugs, user_id=user_id)

        owner_id = user_id
        with self.assertLogs("app", level=logging.WARNING) as logs:
            await run_guide_generation(self.guide_id, DeletingWriter(LlmCallFailed("api")))

        assert not await Guide.filter(id=self.guide_id).exists()
        assert [r.getMessage() for r in logs.records if r.levelno >= logging.ERROR] == []
        assert any("guide deleted" in r.getMessage() for r in logs.records)

    async def test_deleted_guide_during_verify_only_warns(self):
        user_id = self.user.id
        real_verify = guide_service._verify_written

        async def delete_then_verify(*args, **kwargs):
            await User.filter(id=user_id).delete()
            return await real_verify(*args, **kwargs)

        with (
            patch.object(guide_service, "_verify_written", side_effect=delete_then_verify),
            self.assertLogs("app", level=logging.WARNING) as logs,
        ):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        assert not await Guide.filter(id=self.guide_id).exists()
        assert [r.getMessage() for r in logs.records if r.levelno >= logging.ERROR] == []
        assert any("guide deleted" in r.getMessage() for r in logs.records)

    async def test_llm_error_marks_failed(self):
        await run_guide_generation(self.guide_id, FakeWriter(LlmCallFailed("api")))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    async def test_wrong_llm_text_marks_failed(self):
        # 약 번호가 맞지 않는 응답도 failed 처리 (MedicationFormatError)
        await run_guide_generation(self.guide_id, FakeWriter('{"drugs": []}'))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED

    async def test_timeout_marks_failed(self):
        # 5분(GUIDE_TIMEOUT) 안에 가이드 생성 미완료 시 failed 처리 (테스트에서는 0.1초 적용)
        with patch("app.services.guide_service.GUIDE_TIMEOUT", timedelta(seconds=0.1)):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT, delay=1))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    async def test_missing_prescription_marks_failed(self):
        # 처방 없음 → failed 처리 (처방 삭제 시 가이드 행도 `CASCADE`로 삭제되므로 조회 함수에서 PrescriptionNotFoundError를 발생시키는 방식으로 대체)
        not_found = AsyncMock(side_effect=PrescriptionNotFoundError(0))
        with patch("app.services.prescription_query.get_confirmed_prescription", not_found):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    async def test_no_api_key_marks_failed(self):
        # writer 미전달 + Claude API 키 미설정 상태에서도 failed 처리
        _medication_writer.cache_clear()
        get_llm_client.cache_clear()
        try:
            with patch.object(config, "ANTHROPIC_API_KEY", ""):
                await run_guide_generation(self.guide_id)
        finally:
            _medication_writer.cache_clear()
            get_llm_client.cache_clear()

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    async def test_forbidden_sentence_replaced(self):
        # 금지 표현 문장은 주의사항 원문으로 대체 후 completed_with_replacements 처리 (7-1 비고 표)
        bad_text = json.dumps(
            {
                "drugs": [
                    {
                        "drug_no": "d1",
                        "cautions": ["술과 함께 드시면 안 돼요."],
                        "side_effects": [],
                        "see_doctor_if": [],
                    }
                ]
            }
        )

        await run_guide_generation(self.guide_id, FakeWriter(bad_text))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.COMPLETED_WITH_REPLACEMENTS
        caution = guide.content["drugs"][0]["cautions"][0]
        assert (caution["text"], caution["check"]) == ("어지러움이 나타날 수 있습니다.", "fallback")

    async def test_drug_level_failure_marks_failed(self):
        # 약 단위 실패(item_id 없음)는 코드 오류로 보고 failed 처리 (명세 7-7)
        result = {"fail_reasons": [{"type": "missing_drug", "item_id": None}], "item_checks": {}}
        with patch("app.services.guide_service.verify_guide", return_value=result):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    async def test_verify_error_marks_failed(self):
        # 검증 함수 오류(VerifyError)는 failed 처리 (명세 7-7)
        with patch("app.services.guide_service.verify_guide", side_effect=VerifyError("boom")):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    async def test_fallback_error_marks_failed(self):
        # 문장 대체 중 오류 발생 시 `failed` 처리 (`verifying` 상태에 머무름 방지)
        result = {"fail_reasons": [{"type": "forbidden", "item_id": "d1-c1"}], "item_checks": {"d1-c1": "fallback"}}
        with (
            patch("app.services.guide_service.verify_guide", return_value=result),
            patch("app.services.guide_service.apply_fallbacks", side_effect=ValueError("boom")),
        ):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    # ── 같은 입력 캐시 (REQ-NFR-013) ──

    async def _second_guide(self) -> int:
        """다른 회원이 같은 약 구성(Case 01)으로 처방을 저장했을 때의 복약 가이드 id."""
        other = await User.create(kakao_id="kakao-med-guide-2", nickname="두번째회원")
        rx = await seed.create_seed_prescription(other, 1, {"SEED_1001": self.amozaltan})
        async with in_transaction() as db:
            return (await start_guide_generation(db, rx.id, BackgroundTasks()))["medication"]

    async def test_saves_input_hash(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        guide = await Guide.get(id=self.guide_id)
        assert guide.input_hash is not None and len(guide.input_hash) == 64

    async def test_saves_prompt_version_even_on_cache_hit(self):
        # 평가(7-B)를 프롬프트 버전별로 집계할 수 있도록 캐시 재사용 가이드에도 버전 저장 (#260 리뷰)
        prompt = await PromptVersion.create(
            kind=MEDICATION_PROMPT.kind, version=MEDICATION_PROMPT.version, content="본문", model="m"
        )
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()
        writer = FakeWriter(LLM_TEXT)
        await run_guide_generation(second_id, writer)

        assert writer.drugs == []
        assert (await Guide.get(id=self.guide_id)).prompt_version_id == prompt.id
        assert (await Guide.get(id=second_id)).prompt_version_id == prompt.id

    async def test_hash_uses_shared_medication_prompt(self):
        # 프롬프트 버전 상향 시 동일 약물 구성이라도 캐시 키가 달라져 기존 가이드 재사용 중단(#253 리뷰)
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()
        writer = FakeWriter(LLM_TEXT)

        with patch("app.services.guide_service.MEDICATION_PROMPT", PromptRef(PromptKind.GUIDE_MEDICATION, "v3")):
            await run_guide_generation(second_id, writer)

        second = await Guide.get(id=second_id)
        assert second.input_hash != (await Guide.get(id=self.guide_id)).input_hash
        assert writer.drugs != []

    async def test_hash_uses_medication_model(self):
        # 복약 가이드 모델 변경 시 동일한 약 구성이라도 캐시 키가 달라져 기존 가이드 재사용 중단(#313 리뷰)
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()
        writer = FakeWriter(LLM_TEXT)

        with patch.object(config, "LLM_GUIDE_MEDICATION_MODEL", "other-model"):
            await run_guide_generation(second_id, writer)

        second = await Guide.get(id=second_id)
        assert second.input_hash != (await Guide.get(id=self.guide_id)).input_hash
        assert writer.drugs != []

    async def test_medication_prompt_uses_guide_model(self):
        # 복약 가이드 새 버전 파일 추가 시 `prompt_model()` 누락 방지(#313 리뷰)
        assert prompt_model(MEDICATION_PROMPT) == config.LLM_GUIDE_MEDICATION_MODEL

    async def test_cache_hit_skips_llm(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()
        writer = FakeWriter(LlmCallFailed("api"))  # 호출 시 예외 발생(결과: 실패)

        await run_guide_generation(second_id, writer)

        second = await Guide.get(id=second_id)
        item_ids = (
            await PrescriptionItem.filter(prescription_id=second.prescription_id)
            .order_by("id")
            .values_list("id", flat=True)
        )
        assert writer.drugs == []
        assert second.status == GuideStatus.COMPLETED
        assert second.input_hash == (await Guide.get(id=self.guide_id)).input_hash
        assert second.content["drugs"][0]["cautions"][0]["text"] == "어지러울 수 있어요."
        assert [d["prescription_item_id"] for d in second.content["drugs"]] == list(item_ids)

    async def test_cache_hit_runs_verify_again(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()

        with patch("app.services.guide_service.verify_guide", wraps=verify_guide) as spy:
            await run_guide_generation(second_id, FakeWriter(LlmCallFailed("api")))

        # 다시 쓰기 전 미리 검증 1번 + 저장 전 검증 1번, 둘 다 지금 처방·지금 가이드 기준
        assert spy.call_count == 2
        assert all(c.kwargs["guide_id"] == second_id for c in spy.call_args_list)

    async def test_cache_hit_without_api_key(self):
        # 다시 쓸 가이드가 있으면 작성기(API 키)가 없어도 완성됨
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()
        _medication_writer.cache_clear()
        get_llm_client.cache_clear()
        try:
            with patch.object(config, "ANTHROPIC_API_KEY", ""):
                await run_guide_generation(second_id)
        finally:
            _medication_writer.cache_clear()
            get_llm_client.cache_clear()

        assert (await Guide.get(id=second_id)).status == GuideStatus.COMPLETED

    async def test_use_cache_false_calls_llm(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()
        writer = FakeWriter(LLM_TEXT)

        await run_guide_generation(second_id, writer, use_cache=False)

        assert writer.drugs != []
        assert (await Guide.get(id=second_id)).status == GuideStatus.COMPLETED

    async def test_failed_guide_not_reused(self):
        await run_guide_generation(self.guide_id, FakeWriter(LlmCallFailed("api")))
        second_id = await self._second_guide()
        writer = FakeWriter(LLM_TEXT)

        await run_guide_generation(second_id, writer)

        assert writer.drugs != []

    async def test_cache_rejected_when_verify_fails_for_this_prescription(self):
        # 다시 쓸 내용이 지금 처방 검증(예: 용량 숫자)에서 약 단위로 실패하면 버리고 LLM으로 새로 만듦 (리뷰 3)
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()
        drug_level_fail = {"fail_reasons": [{"type": "dose_mismatch", "item_id": None}], "item_checks": {}}
        calls = iter([drug_level_fail])

        def verify_once_failing(*args, **kwargs):
            return next(calls, None) or verify_guide(*args, **kwargs)

        writer = FakeWriter(LLM_TEXT)
        with patch("app.services.guide_service.verify_guide", side_effect=verify_once_failing):
            await run_guide_generation(second_id, writer)

        assert writer.drugs != []
        assert (await Guide.get(id=second_id)).status == GuideStatus.COMPLETED

    async def test_cache_rejected_when_reuse_raises(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()
        writer = FakeWriter(LLM_TEXT)

        with patch("app.services.guide_service.reuse_content", side_effect=ValueError("boom")):
            await run_guide_generation(second_id, writer)

        assert writer.drugs != []
        assert (await Guide.get(id=second_id)).status == GuideStatus.COMPLETED

    async def test_cache_rejected_when_brand_name_added_later(self):
        # 캐시 저장 뒤 상표명 사전에 들어온 이름이 있으면 미리 검증에서 걸러 LLM으로 새로 만듦 (#253 리뷰 참고 1)
        brand_text = json.dumps(
            {
                "drugs": [
                    {
                        "drug_no": "d1",
                        "cautions": ["타이레놀을 같이 드시면 어지러움이 심해질 수 있어요."],
                        "side_effects": [],
                        "see_doctor_if": [],
                    }
                ]
            }
        )
        await run_guide_generation(self.guide_id, FakeWriter(brand_text))
        assert (await Guide.get(id=self.guide_id)).status == GuideStatus.COMPLETED
        await Drug.create(
            item_seq="TEST_2003",
            item_name="타이레놀정500밀리그램",
            item_name_norm="타이레놀정500mg",
            data_fetched_at=date(2026, 11, 20),
            data_source=DrugDataSource.EASY_DRUG,
            is_oral=True,
        )
        clear_drug_names_cache()  # 사전은 처음 한 번만 읽으므로 서버를 다시 띄운 것처럼 다시 읽게 함
        second_id = await self._second_guide()
        writer = FakeWriter(LLM_TEXT)

        await run_guide_generation(second_id, writer)

        second = await Guide.get(id=second_id)
        assert writer.drugs != []
        assert second.status == GuideStatus.COMPLETED
        assert second.content["drugs"][0]["cautions"][0]["text"] == "어지러울 수 있어요."

    async def test_brand_name_sentence_replaced(self):
        # 처방에 없는 상표명 문장은 drugs 제품명 사전으로 검출 및 대체 (VERI-004 ⓑ, #224 리뷰)
        await Drug.create(
            item_seq="TEST_2002",
            item_name="타이레놀정500밀리그램",
            item_name_norm="타이레놀정500mg",
            data_fetched_at=date(2026, 11, 20),
            data_source=DrugDataSource.EASY_DRUG,
            is_oral=True,
        )
        brand_text = json.dumps(
            {
                "drugs": [
                    {
                        "drug_no": "d1",
                        "cautions": ["타이레놀을 같이 드시면 어지러움이 심해질 수 있어요."],
                        "side_effects": [],
                        "see_doctor_if": [],
                    }
                ]
            }
        )

        await run_guide_generation(self.guide_id, FakeWriter(brand_text))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.COMPLETED_WITH_REPLACEMENTS
        caution = guide.content["drugs"][0]["cautions"][0]
        assert (caution["text"], caution["check"]) == ("어지러움이 나타날 수 있습니다.", "fallback")

    async def test_drug_names_error_marks_failed(self):
        # 상표명 사전 조회 오류 시 failed 처리 ('만드는 중'에 멈춤 방지)
        with patch("app.services.guide_service.load_drug_names", AsyncMock(side_effect=RuntimeError("db"))):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    async def test_drug_names_called_once(self):
        # 상표명 사전 조회 `5분` 제한 안에서 `1회`만 실행 (try 밖 중복 호출 방지, #243 리뷰)
        mock = AsyncMock(return_value=frozenset())
        with patch("app.services.guide_service.load_drug_names", mock):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        mock.assert_awaited_once()

    # ── 시도 기록·출처 확인됨 (REQ-VERI-006, 명세 6-5·7-1) ──

    async def _attempts(self, guide_id: int | None = None) -> list[GuideAttempt]:
        return await GuideAttempt.filter(guide_id=guide_id or self.guide_id).order_by("attempt_no")

    async def _worker_logs(self) -> list[tuple[str, str, int]]:
        return await ServerLog.filter(logger_name="daol.worker").values_list("path", "error_type", "user_id")

    async def test_completed_records_initial_attempt(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        [row] = await self._attempts()
        assert (row.attempt_no, row.attempt_type, row.verify_passed, row.failure_reasons, row.error_message) == (
            1,
            AttemptType.INITIAL,
            True,
            [],
            None,
        )
        assert row.verify_ms is not None

    async def test_replaced_records_failure_reasons_without_sentence(self):
        bad_text = json.dumps(
            {
                "drugs": [
                    {
                        "drug_no": "d1",
                        "cautions": ["술과 함께 드시면 안 돼요."],
                        "side_effects": [],
                        "see_doctor_if": [],
                    }
                ]
            }
        )

        await run_guide_generation(self.guide_id, FakeWriter(bad_text))

        [row] = await self._attempts()
        assert row.verify_passed is False
        assert [(r["type"], r["item_id"]) for r in row.failure_reasons] == [("forbidden", "d1-c1")]
        assert "술과 함께" not in json.dumps(row.failure_reasons, ensure_ascii=False)
        assert all("drug_name" not in r for r in row.failure_reasons)

    async def test_drug_level_failure_records_result(self):
        result = {
            "passed": False,
            "fail_reasons": [{"type": "missing_drug", "prescription_item_id": 1, "item_id": None, "detail": "x"}],
            "item_checks": {},
            "duration_ms": 3,
        }
        with patch("app.services.guide_service.verify_guide", return_value=result):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        [row] = await self._attempts()
        assert (row.verify_passed, row.verify_ms, row.error_message) == (False, 3, None)
        assert row.failure_reasons[0]["type"] == "missing_drug"
        assert await self._worker_logs() == [(f"generate_guide/{self.guide_id}", "VerifyFailed", self.user.id)]

    async def test_verify_error_records_error_type(self):
        with patch("app.services.guide_service.verify_guide", side_effect=VerifyError("boom")):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        [row] = await self._attempts()
        assert (row.verify_passed, row.failure_reasons, row.error_message) == (None, None, "VerifyError")
        assert await self._worker_logs() == [(f"generate_guide/{self.guide_id}", "VerifyError", self.user.id)]

    async def test_fallback_error_records_error_type(self):
        result = {"fail_reasons": [{"type": "forbidden", "item_id": "d1-c1"}], "item_checks": {"d1-c1": "fallback"}}
        with (
            patch("app.services.guide_service.verify_guide", return_value=result),
            patch("app.services.guide_service.apply_fallbacks", side_effect=ValueError("boom")),
        ):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        [row] = await self._attempts()
        assert (row.verify_passed, row.error_message) == (None, "ValueError")
        assert await self._worker_logs() == [(f"generate_guide/{self.guide_id}", "ValueError", self.user.id)]

    async def test_llm_error_records_error_type(self):
        await run_guide_generation(self.guide_id, FakeWriter(LlmCallFailed("api")))

        [row] = await self._attempts()
        assert (row.verify_passed, row.failure_reasons, row.error_message, row.verify_ms) == (
            None,
            None,
            "LlmCallFailed",
            None,
        )

    async def test_timeout_records_error_type(self):
        with patch("app.services.guide_service.GUIDE_TIMEOUT", timedelta(seconds=0.1)):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT, delay=1))

        [row] = await self._attempts()
        assert row.error_message == "TimeoutError"

    async def test_cache_hit_records_one_attempt(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        second_id = await self._second_guide()

        await run_guide_generation(second_id, FakeWriter(LlmCallFailed("api")))

        [row] = await self._attempts(second_id)
        assert (row.attempt_no, row.verify_passed) == (1, True)

    async def test_retry_records_next_attempt_number(self):
        await run_guide_generation(self.guide_id, FakeWriter(LlmCallFailed("api")))
        await Guide.filter(id=self.guide_id).update(status=GuideStatus.GENERATING)  # 7-2 [다시 시도]가 바꾼 것처럼

        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT), attempt_type=AttemptType.USER_RETRY)

        rows = await self._attempts()
        assert [(r.attempt_no, r.attempt_type, r.verify_passed) for r in rows] == [
            (1, AttemptType.INITIAL, None),
            (2, AttemptType.USER_RETRY, True),
        ]

    async def test_attempt_record_error_keeps_guide_status(self):
        with patch.object(GuideAttempt, "create", side_effect=RuntimeError("db down")):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        assert (await Guide.get(id=self.guide_id)).status == GuideStatus.COMPLETED

    async def test_saves_prompt_version_on_guide_and_attempt(self):
        version = await PromptVersion.create(
            kind=MEDICATION_PROMPT.kind, version=MEDICATION_PROMPT.version, content="…", model="test-model"
        )

        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        [row] = await self._attempts()
        assert row.prompt_version_id == version.id
        assert (await Guide.get(id=self.guide_id)).prompt_version_id == version.id

    async def test_unregistered_prompt_leaves_version_null(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        [row] = await self._attempts()
        assert row.prompt_version_id is None
        assert (await Guide.get(id=self.guide_id)).prompt_version_id is None

    async def test_completed_marks_verified(self):
        with patch("app.services.guide_evidence.embed_texts", same_embedding):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        guide = await Guide.get(id=self.guide_id)
        assert guide.content["drugs"][0]["cautions"][0]["check"] == "verified"

    async def test_replaced_marks_only_passed_items_verified(self):
        text = json.dumps(
            {
                "drugs": [
                    {
                        "drug_no": "d1",
                        "cautions": ["술과 함께 드시면 안 돼요.", "어지러울 수 있어요."],
                        "side_effects": [],
                        "see_doctor_if": [],
                    }
                ]
            }
        )

        with patch("app.services.guide_evidence.embed_texts", same_embedding):
            await run_guide_generation(self.guide_id, FakeWriter(text))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.COMPLETED_WITH_REPLACEMENTS
        assert [c["check"] for c in guide.content["drugs"][0]["cautions"]] == ["fallback", "verified"]

    async def test_cache_hit_marks_verified_again(self):
        with patch("app.services.guide_evidence.embed_texts", same_embedding):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
            second_id = await self._second_guide()

            await run_guide_generation(second_id, FakeWriter(LlmCallFailed("api")))

        second = await Guide.get(id=second_id)
        assert second.content["drugs"][0]["cautions"][0]["check"] == "verified"

    # ── 근거 대조 (REQ-VERI-003 3차, 명세 6-6) ──

    async def test_low_similarity_leaves_unmarked(self):
        with patch("app.services.guide_evidence.embed_texts", distinct_embedding):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.COMPLETED
        assert guide.content["drugs"][0]["cautions"][0]["check"] is None

    async def test_evidence_embedding_logged_with_guide_user(self):
        """근거 대조 임베딩은 그 가이드 회원으로 `llm_call_logs`에 남깁니다(명세 6-6, #290 리뷰)."""
        calls: list[dict] = []

        async def recording_embedding(texts, **kwargs):
            calls.append(kwargs)
            return await same_embedding(texts)

        with patch("app.services.guide_evidence.embed_texts", recording_embedding):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))

        user_id = (await Guide.get(id=self.guide_id)).user_id
        assert calls and all(c == {"log_call": True, "user_id": user_id} for c in calls)

    async def test_embedding_failure_keeps_status_and_leaves_unmarked(self):
        await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))  # conftest 기본 가짜는 실패

        guide = await Guide.get(id=self.guide_id)
        assert guide.status == GuideStatus.COMPLETED
        assert guide.content["drugs"][0]["cautions"][0]["check"] is None


# 허가정보 모양을 흉내 낸 가상 주의사항
LIFESTYLE_PRECAUTIONS = """1. 다음 환자에는 투여하지 말 것.
1) 중증의 신장애 환자
2. 일반적 주의
1) 이 약을 복용하는 동안 음주를 피할 것.
2) 어지러움이 나타날 수 있으므로 운전에 주의할 것.
3) 고령자에게는 신중히 투여할 것.
"""


class FakeLifestyleWriter:
    """`LifestyleWriter`의 테스트용 대역. `texts`에 있는 주제는 그 문장으로, 나머지는 기본 문장으로 응답합니다."""

    def __init__(self, texts: dict[str, str] | None = None, error: Exception | None = None, delay: float = 0):
        self.texts = texts or {}
        self.error = error
        self.delay = delay
        self.topics: list[str] | None = None

    async def write(self, cards, topics, *, user_id):
        self.topics = topics
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        items = [
            {
                "item_id": card["item_id"],
                "text": self.texts.get(card["topic"], "의사·약사에게 꼭 알려 주세요."),
                "my_situation": "건강 프로필에 입력하신 내용이라 알려 드려요.",
            }
            for card in cards
        ]
        return json.dumps({"items": items}, ensure_ascii=False)


class LifestyleGenerationTest(TestCase):
    """생활습관 가이드 생성 연결 (7-7 처리 순서 2~6). 처방은 공용 테스트 처방 Case 01, LLM은 가짜."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        clear_drug_names_cache()
        reset_prompt_cache()  # 프롬프트 버전 id 캐시가 다른 테스트의 행을 가리키지 않게
        self.user = await User.create(
            kakao_id="kakao-life-guide", nickname="생활가이드테스터", birth_date=date(1950, 1, 1)
        )
        self.drug = await Drug.create(
            item_seq="TEST_2001",
            item_name="아모잘탄정5/50밀리그램",
            item_name_norm="아모잘탄정5/50mg",
            data_fetched_at=date(2026, 11, 20),
            data_source=DrugDataSource.PERMIT,
            precautions=LIFESTYLE_PRECAUTIONS,
            is_oral=True,
        )
        rx = await seed.create_seed_prescription(self.user, 1, {"SEED_1001": self.drug})
        async with in_transaction() as db:
            self.guide_id = (await start_guide_generation(db, rx.id, BackgroundTasks()))["lifestyle"]

    async def asyncTearDown(self):
        clear_drug_names_cache()
        await super().asyncTearDown()

    async def _add_profile(self, *conditions: ConditionCode) -> None:
        await HealthProfile.create(user=self.user, drinks_per_week=2, is_smoker=False)
        for code in conditions:
            await UserCondition.create(user=self.user, condition_code=code)

    async def _run(self, writer: FakeLifestyleWriter) -> Guide:
        await run_guide_generation(self.guide_id, writer)
        return await Guide.get(id=self.guide_id)

    async def test_completed_with_profile_topics(self):
        # 음주·신장·나이는 건강 프로필 기준, 공통은 항상 포함
        await self._add_profile(ConditionCode.KIDNEY)
        writer = FakeLifestyleWriter()

        guide = await self._run(writer)

        assert writer.topics == ["음주", "신장", "65세 이상", "공통"]
        assert guide.status == GuideStatus.COMPLETED
        assert [(i["topic"], i["is_contraindication"]) for i in guide.content["items"]] == [
            ("음주", False),
            ("신장", True),
            ("65세 이상", False),
            ("공통", False),
        ]
        assert guide.used_default_profile is False

    async def test_without_profile_uses_common_topic_only(self):
        # 생년월일이 있어도 건강 프로필이 없으면 공통만 확인 (명세 7-1 topics)
        writer = FakeLifestyleWriter()

        guide = await self._run(writer)

        assert writer.topics == ["공통"]
        assert guide.status == GuideStatus.COMPLETED
        assert guide.used_default_profile is True

    async def test_retry_after_profile_added_updates_flag(self):
        # 실패 뒤 프로필을 입력하고 다시 시도하면 새 프로필 기준으로 생성
        guide = await self._run(FakeLifestyleWriter(error=LlmCallFailed("api")))
        assert (guide.status, guide.used_default_profile) == (GuideStatus.FAILED, True)
        await self._add_profile()
        await Guide.filter(id=self.guide_id).update(status=GuideStatus.GENERATING)

        guide = await self._run(FakeLifestyleWriter())

        assert (guide.status, guide.used_default_profile) == (GuideStatus.COMPLETED, False)

    async def test_retry_without_cards_clears_prompt_version(self):
        # 재시도에서 고른 줄이 없으면 LLM을 호출하지 않아 이전 프롬프트 버전을 삭제 (7-7 비고, #264 리뷰)
        prompt = await PromptVersion.create(
            kind=LIFESTYLE_PROMPT.kind, version=LIFESTYLE_PROMPT.version, content="본문", model="m"
        )
        await Drug.filter(id=self.drug.id).update(
            precautions="1. 일반적 주의\n1) 이 약을 복용하는 동안 음주를 피할 것."
        )
        await self._add_profile()
        guide = await self._run(FakeLifestyleWriter(error=LlmCallFailed("api")))
        assert (guide.status, guide.prompt_version_id) == (GuideStatus.FAILED, prompt.id)
        await HealthProfile.filter(user=self.user).update(drinks_per_week=0)
        await Guide.filter(id=self.guide_id).update(status=GuideStatus.GENERATING)

        guide = await self._run(FakeLifestyleWriter())

        assert (guide.status, guide.content["items"]) == (GuideStatus.COMPLETED, [])
        assert guide.prompt_version_id is None

    async def test_no_lines_completes_without_llm(self):
        await Drug.filter(id=self.drug.id).update(precautions="1. 일반적 주의\n1) 정해진 용법을 지킬 것.")
        writer = FakeLifestyleWriter()

        guide = await self._run(writer)

        assert writer.topics is None
        assert guide.status == GuideStatus.COMPLETED
        assert (guide.content["topics"], guide.content["items"]) == (["공통"], [])

    async def test_bad_card_removed_and_contraindication_replaced(self):
        # 금기가 아닌 카드는 제외, 금기 카드는 고정 문장으로 대체 (7-1 비고 표)
        await self._add_profile(ConditionCode.KIDNEY)
        bad = "이 약을 드시면 안 돼요."

        guide = await self._run(FakeLifestyleWriter({"음주": bad, "신장": bad}))

        assert guide.status == GuideStatus.COMPLETED_WITH_REPLACEMENTS
        assert [(i["topic"], i["check"]) for i in guide.content["items"]] == [
            ("신장", "fallback"),
            ("65세 이상", None),
            ("공통", None),
        ]
        assert guide.content["items"][0]["text"] == "이 약은 신장 관련 주의가 필요해요. 의사·약사에게 꼭 알려 주세요"

    async def test_passes_kind_and_user_conditions_to_verify(self):
        # 기저질환을 넘기지 않으면 신장 카드의 my_situation이 질환 단정으로 걸림 (VERI-004 ⓒ)
        await self._add_profile(ConditionCode.KIDNEY, ConditionCode.DIABETES)

        with patch("app.services.guide_service.verify_guide", wraps=verify_guide) as spy:
            await self._run(FakeLifestyleWriter())

        assert spy.call_args.kwargs["kind"] == "lifestyle"
        assert spy.call_args.kwargs["user_conditions"] == ["diabetes", "kidney"]

    async def test_saves_prompt_version(self):
        prompt = await PromptVersion.create(
            kind=LIFESTYLE_PROMPT.kind, version=LIFESTYLE_PROMPT.version, content="본문", model="m"
        )

        guide = await self._run(FakeLifestyleWriter())

        assert guide.prompt_version_id == prompt.id

    # ── 시도 기록 (REQ-VERI-006, 명세 6-5: 생활습관도 한 줄) ──

    async def test_records_attempt_with_lifestyle_prompt_version(self):
        prompt = await PromptVersion.create(
            kind=LIFESTYLE_PROMPT.kind, version=LIFESTYLE_PROMPT.version, content="본문", model="m"
        )

        await self._run(FakeLifestyleWriter())

        [row] = await GuideAttempt.filter(guide_id=self.guide_id)
        assert (row.attempt_no, row.attempt_type, row.verify_passed, row.prompt_version_id) == (
            1,
            AttemptType.INITIAL,
            True,
            prompt.id,
        )

    async def test_llm_error_records_error_type(self):
        await self._run(FakeLifestyleWriter(error=LlmCallFailed("api")))

        [row] = await GuideAttempt.filter(guide_id=self.guide_id)
        assert (row.verify_passed, row.error_message) == (None, "LlmCallFailed")

    async def test_no_lines_records_passed_attempt(self):
        await Drug.filter(id=self.drug.id).update(precautions="1. 일반적 주의\n1) 정해진 용법을 지킬 것.")

        await self._run(FakeLifestyleWriter())

        [row] = await GuideAttempt.filter(guide_id=self.guide_id)
        assert (row.verify_passed, row.failure_reasons) == (True, [])

    async def test_llm_error_marks_failed(self):
        guide = await self._run(FakeLifestyleWriter(error=LlmCallFailed("api")))

        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

    async def test_empty_text_marks_failed(self):
        guide = await self._run(FakeLifestyleWriter({"공통": " "}))

        assert guide.status == GuideStatus.FAILED

    async def test_timeout_marks_failed(self):
        with patch("app.services.guide_service.GUIDE_TIMEOUT", timedelta(seconds=0.1)):
            guide = await self._run(FakeLifestyleWriter(delay=1))

        assert guide.status == GuideStatus.FAILED
