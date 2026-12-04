"""가이드 생성 시작·실행(app/services/guide_service.py) 테스트. 테스트 DB를 씁니다."""

import json
from datetime import date, datetime

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.llm.client import LlmCallFailed
from app.models.drugs import Drug
from app.models.enums import DrugDataSource, GuideStatus, GuideType, PrescriptionSource
from app.models.guides import Guide
from app.models.prescriptions import Prescription
from app.models.users import User
from app.services.guide_service import run_guide_generation, start_guide_generation
from app.tests.prescription import test_confirmed_prescription as seed

# 가짜 LLM 응답 (Case 01 두 약 중 첫 약 d1만 공공데이터와 일치)
LLM_TEXT = json.dumps(
    {"drugs": [{"drug_no": "d1", "cautions": ["어지러울 수 있어요."], "side_effects": [], "see_doctor_if": []}]}
)


class FakeWriter:
    """MedicationWriter 대신 씁니다. 받은 약 목록을 drugs에 남기고, 준비한 응답(또는 예외)을 돌려줍니다."""

    def __init__(self, result: str | Exception):
        self.result = result
        self.drugs: list = []

    async def write(self, drugs, *, user_id):
        self.drugs = drugs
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
