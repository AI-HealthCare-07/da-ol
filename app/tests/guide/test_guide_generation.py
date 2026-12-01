"""가이드 생성 시작·실행(app/services/guide_service.py) 테스트. 테스트 DB를 씁니다."""

from datetime import datetime

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.models.enums import GuideStatus, GuideType, PrescriptionSource
from app.models.guides import Guide
from app.models.prescriptions import Prescription
from app.models.users import User
from app.services.guide_service import run_guide_generation, start_guide_generation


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

    async def test_run_marks_failed_until_llm_is_ready(self):
        async with in_transaction() as db:
            guide_ids = await start_guide_generation(db, self.prescription.id, BackgroundTasks())

        await run_guide_generation(guide_ids["medication"])

        guide = await Guide.get(id=guide_ids["medication"])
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
        await Guide.filter(id=guide_ids["medication"]).update(updated_at=old)

        await run_guide_generation(guide_ids["medication"])

        guide = await Guide.get(id=guide_ids["medication"])
        assert guide.updated_at > old
