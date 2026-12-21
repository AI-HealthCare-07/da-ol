"""챗봇의 오늘과 복용 시각(명세 7-6 프롬프트 복용 시각, 4-10 '시간표 행'·`routine_today()`, #304 리뷰 후속)을 확인합니다.

`chat_day()`·`load_current_drugs()`. 사용량 상한(KST 0시)은 `test_chat_quota.py`에서 확인합니다.
"""

from datetime import date, datetime, time

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.models.enums import DayType, ScheduleStatus
from app.models.prescriptions import DoseCondition, DoseSchedule
from app.models.users import DailyRoutine, User
from app.services.chat_service import chat_day, load_current_drugs
from app.services.prescription_service import create_prescription

KST = config.TIMEZONE
START = date(2026, 12, 14)  # 월요일
WEDNESDAY = date(2026, 12, 16)
SATURDAY = date(2026, 12, 19)
LINE = {
    "drug_id": None,
    "drug_name": "아침저녁약",
    "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
    "times_per_day": 2,
    "total_days": 7,
    "dosage": {
        "parsed_by": "rule",
        "as_needed": False,
        "doses": [
            {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
            {"dose_no": 2, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
        ],
        "cycle": {"type": "daily", "start_date": START.isoformat()},
    },
}


class ChatDoseTimeTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-chat-dose-time", nickname="챗봇시각")
        async with in_transaction() as conn:
            await create_prescription(
                conn, self.user.id, {"drugs": [LINE]},
                source="ocr", background_tasks=BackgroundTasks(), now=datetime(2026, 12, 14, 7, 0, tzinfo=KST),
            )  # fmt: skip
        self.breakfast = await DoseCondition.get(prescription_item__prescription__user_id=self.user.id, slot_no=1)

    async def dose_times(self, day_type: DayType) -> list[str]:
        (drug,) = await load_current_drugs(self.user.id, WEDNESDAY, day_type)
        return drug.dose_times

    async def test_weekday_row(self) -> None:
        assert await self.dose_times(DayType.WEEKDAY) == ["08:30", "19:00"]

    async def test_adjusted_time_first(self) -> None:
        await DoseSchedule.filter(dose_condition_id=self.breakfast.id).update(adjusted_time=time(8, 0))

        assert await self.dose_times(DayType.WEEKDAY) == ["08:00", "19:00"]

    async def test_weekend_row_on_weekend(self) -> None:
        # 주말 행이 없는 회차(저녁)는 weekday 행 (명세 4-10 '시간표 행')
        await DoseSchedule.create(
            dose_condition_id=self.breakfast.id, day_type=DayType.WEEKEND, calculated_time=time(10, 30)
        )

        assert await self.dose_times(DayType.WEEKEND) == ["10:30", "19:00"]
        assert await self.dose_times(DayType.WEEKDAY) == ["08:30", "19:00"]

    async def test_meal_skipped_dose_has_no_time(self) -> None:
        await DoseSchedule.create(
            dose_condition_id=self.breakfast.id, day_type=DayType.WEEKEND, status=ScheduleStatus.NEEDS_CHECK
        )

        assert await self.dose_times(DayType.WEEKEND) == ["19:00"]

    async def test_today_before_boundary_is_yesterday(self) -> None:
        # 기본 일과의 날짜 경계는 03:00 (명세 4-10)
        assert await chat_day(self.user.id, datetime(2026, 12, 17, 1, 0, tzinfo=KST)) == (WEDNESDAY, DayType.WEEKDAY)
        assert await chat_day(self.user.id, datetime(2026, 12, 17, 4, 0, tzinfo=KST)) == (
            date(2026, 12, 17),
            DayType.WEEKDAY,
        )

    async def test_weekend_row_type_needs_weekend_routine(self) -> None:
        noon = datetime(2026, 12, 19, 12, 0, tzinfo=KST)
        assert await chat_day(self.user.id, noon) == (SATURDAY, DayType.WEEKDAY)

        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKEND, wake_time=time(9, 0), breakfast_time=time(10, 0),
            lunch_time=time(13, 0), dinner_time=time(19, 0), sleep_time=time(23, 30),
        )  # fmt: skip

        assert await chat_day(self.user.id, noon) == (SATURDAY, DayType.WEEKEND)
