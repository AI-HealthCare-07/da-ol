"""가이드 생성 시작·실행(app/services/guide_service.py) 테스트. 테스트 DB를 사용합니다."""

import asyncio
import json
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.llm.client import LlmCallFailed, get_llm_client
from app.models.drugs import Drug
from app.models.enums import DrugDataSource, GuideStatus, GuideType, PrescriptionSource
from app.models.guides import Guide
from app.models.prescriptions import Prescription
from app.models.users import User
from app.services.drug_names import clear_drug_names_cache
from app.services.guide_service import _medication_writer, run_guide_generation, start_guide_generation
from app.services.guide_verify import VerifyError
from app.services.prescription_query import PrescriptionNotFoundError
from app.tests.prescription import test_confirmed_prescription as seed

# 가짜 LLM 응답 (Case 01 두 약 중 첫 약 d1만 공공데이터와 일치)
LLM_TEXT = json.dumps(
    {"drugs": [{"drug_no": "d1", "cautions": ["어지러울 수 있어요."], "side_effects": [], "see_doctor_if": []}]}
)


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
            (run_guide_generation, (guide_ids["medication"],)),
            (run_guide_generation, (guide_ids["lifestyle"],)),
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

    async def test_run_marks_lifestyle_failed_until_connected(self):
        async with in_transaction() as db:
            guide_ids = await start_guide_generation(db, self.prescription.id, BackgroundTasks())

        await run_guide_generation(guide_ids["lifestyle"])

        guide = await Guide.get(id=guide_ids["lifestyle"])
        assert guide.status == GuideStatus.FAILED
        assert guide.content is None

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
        """실패로 바꿀 때 updated_at도 현재 시각으로 바뀜."""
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
        # 30초(GUIDE_TIMEOUT) 안에 가이드 생성 미완료 시 failed 처리 (테스트에서는 0.1초 적용)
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
        # 상표명 사전 조회 `30초` 제한 안에서 `1회`만 실행 (try 밖 중복 호출 방지, #243 리뷰)
        mock = AsyncMock(return_value=frozenset())
        with patch("app.services.guide_service.load_drug_names", mock):
            await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
        mock.assert_awaited_once()
