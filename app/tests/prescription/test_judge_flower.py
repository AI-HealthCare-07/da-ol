"""judge_flower() DB 테스트 (명세 4장 [내부] judge_flower())."""

from datetime import date, datetime
from typing import Any

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.dtos.intake import FlowerJudged
from app.models.enums import IntakeStatus
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.models.users import User
from app.services.intake_service import judge_flower
from app.services.prescription_service import create_prescription

KST = config.TIMEZONE
REGISTERED = datetime(2026, 11, 20, 7, 0, tzinfo=KST)
TODAY = date(2026, 11, 20)

MORNING = {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}
DINNER = {"dose_no": 2, "meal": "dinner", "timing": "after_meal", "offset_min": 30}


def drug_line(name: str, doses: list[dict[str, Any]], *, as_needed: bool = False) -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": name,
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": len(doses) or 1,
        "total_days": 1,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": as_needed,
            "doses": doses,
            "cycle": {"type": "daily", "start_date": TODAY.isoformat()},
        },
    }


class JudgeFlowerTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-judge-flower", nickname="정원사")

    async def create_drugs(self, drugs: list[dict[str, Any]]) -> None:
        async with in_transaction() as conn:
            await create_prescription(
                conn,
                self.user.id,
                {"drugs": drugs},
                source="ocr",
                background_tasks=BackgroundTasks(),
                now=REGISTERED,
            )

    async def judge(self, target_date: date = TODAY) -> FlowerJudged:
        async with in_transaction() as conn:
            return await judge_flower(conn, self.user.id, target_date, today=TODAY)

    async def test_no_logs_keeps_no_flower(self) -> None:
        """대상 기록(is_as_needed=False)이 0건인 날은 꽃이 피지 않고 기존 행이 있으면 삭제한다."""
        await DailyFlower.create(user_id=self.user.id, log_date=TODAY)

        result = await self.judge(TODAY)

        assert result == FlowerJudged(bloomed=False, just_bloomed=False)
        assert not await DailyFlower.filter(user_id=self.user.id, log_date=TODAY).exists()

    async def test_as_needed_only_does_not_bloom(self) -> None:
        """필요시 약만 있는 날은 대상 기록이 0건이므로 꽃이 피지 않는다."""
        await self.create_drugs([drug_line("필요시약", [], as_needed=True)])

        result = await self.judge(TODAY)

        assert result == FlowerJudged(bloomed=False, just_bloomed=False)
        assert not await DailyFlower.filter(user_id=self.user.id, log_date=TODAY).exists()

    async def test_partial_taken_does_not_bloom(self) -> None:
        """일부 회차만 복용(taken)하고 pending이 남아 있으면 꽃이 피지 않는다."""
        await self.create_drugs([drug_line("다올정", [MORNING, DINNER])])
        first_log = await IntakeLog.filter(user_id=self.user.id, log_date=TODAY).order_by("scheduled_time").first()
        assert first_log is not None
        await IntakeLog.filter(id=first_log.id).update(status=IntakeStatus.TAKEN)

        result = await self.judge(TODAY)

        assert result == FlowerJudged(bloomed=False, just_bloomed=False)
        assert not await DailyFlower.filter(user_id=self.user.id, log_date=TODAY).exists()

    async def test_all_taken_blooms_once_and_rejudge_is_not_just_bloomed(self) -> None:
        """모든 회차를 복용하면 꽃이 새로 피고(just_bloomed=True), 다시 호출하면 just_bloomed=False를 반환한다."""
        await self.create_drugs([drug_line("다올정", [MORNING, DINNER])])
        await IntakeLog.filter(user_id=self.user.id, log_date=TODAY).update(status=IntakeStatus.TAKEN)

        first = await self.judge(TODAY)
        assert first == FlowerJudged(bloomed=True, just_bloomed=True)
        assert await DailyFlower.filter(user_id=self.user.id, log_date=TODAY).count() == 1

        second = await self.judge(TODAY)
        assert second == FlowerJudged(bloomed=True, just_bloomed=False)
        assert await DailyFlower.filter(user_id=self.user.id, log_date=TODAY).count() == 1

    async def test_uncheck_or_new_pending_removes_existing_flower(self) -> None:
        """꽃이 핀 뒤 체크 취소나 새 약 추가로 pending이 생기면 daily_flowers 행을 삭제한다."""
        await self.create_drugs([drug_line("다올정", [MORNING])])
        await IntakeLog.filter(user_id=self.user.id, log_date=TODAY).update(status=IntakeStatus.TAKEN)
        assert (await self.judge(TODAY)).bloomed is True

        # 체크 취소(pending 복귀)
        await IntakeLog.filter(user_id=self.user.id, log_date=TODAY).update(status=IntakeStatus.PENDING)

        after = await self.judge(TODAY)
        assert after == FlowerJudged(bloomed=False, just_bloomed=False)
        assert not await DailyFlower.filter(user_id=self.user.id, log_date=TODAY).exists()
