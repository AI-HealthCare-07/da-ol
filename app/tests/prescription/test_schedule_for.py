"""시간표 행 고르기·회차 reason (명세 4-10 '시간표 행'·'끼니 건너뛰기', 12/15 설아님 답).

prescription_query의 schedule_for()·dose_schedule_status()·dose_reason()·drug_reason()·_build_dose().
인자를 넘기지 않으면 1차와 같은 결과(weekday 행, 기본 일과)여야 합니다.
"""

from datetime import date, datetime, time
from typing import Any

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.models.enums import DayType, ScheduleStatus
from app.models.prescriptions import DoseCondition, DoseSchedule
from app.models.users import User
from app.services.daily_routine import DEFAULT_ROUTINE, Routine, RoutineDay, Routines, routine_of_day
from app.services.prescription_query import (
    _build_dose,
    dose_reason,
    dose_schedule_status,
    drug_reason,
    schedule_for,
)
from app.services.prescription_service import create_prescription

KST = config.TIMEZONE
START = date(2026, 12, 14)  # 월요일
SATURDAY = date(2026, 12, 19)
NO_BREAKFAST = Routine(breakfast=None)
WEEKEND_DAY = RoutineDay(DayType.WEEKEND, Routine(breakfast=time(10, 0)))


def line(doses: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": "아침저녁약",
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": len(doses),
        "total_days": 7,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": False,
            "doses": doses,
            "cycle": {"type": "daily", "start_date": START.isoformat()},
        },
    }


BREAKFAST_1 = {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}
DINNER_2 = {"dose_no": 2, "meal": "dinner", "timing": "after_meal", "offset_min": 30}


def test_routine_of_day_picks_type_and_routine() -> None:
    weekend = Routine(breakfast=time(10, 0))

    assert routine_of_day(Routines(), SATURDAY) == RoutineDay(DayType.WEEKDAY, DEFAULT_ROUTINE)
    assert routine_of_day(Routines(weekend=weekend), SATURDAY) == RoutineDay(DayType.WEEKEND, weekend)
    assert routine_of_day(Routines(weekday=NO_BREAKFAST, weekend=weekend), START) == RoutineDay(
        DayType.WEEKDAY, NO_BREAKFAST
    )


def test_drug_reason_order_puts_meal_skipped_last() -> None:
    assert drug_reason(["meal_skipped", "meal_unknown"]) == "meal_unknown"
    assert drug_reason(["meal_skipped", "timing_unknown"]) == "timing_unknown"
    assert drug_reason(["meal_skipped", None]) == "meal_skipped"


class ScheduleForTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-schedule-for", nickname="행고르기")
        async with in_transaction() as conn:
            await create_prescription(
                conn, self.user.id, {"drugs": [line([BREAKFAST_1, DINNER_2])]},
                source="ocr", background_tasks=BackgroundTasks(), now=datetime(2026, 12, 14, 7, 0, tzinfo=KST),
            )  # fmt: skip
        self.breakfast, self.dinner = await DoseCondition.filter(
            prescription_item__prescription__user_id=self.user.id
        ).order_by("slot_no")

    async def reload(self, condition: DoseCondition) -> DoseCondition:
        return await DoseCondition.get(id=condition.id).prefetch_related("schedules")

    async def test_weekday_row_only_gives_first_phase_result(self) -> None:
        condition = await self.reload(self.breakfast)

        assert schedule_for(condition) is schedule_for(condition, DayType.WEEKDAY)
        assert schedule_for(condition, DayType.WEEKEND).day_type == DayType.WEEKDAY  # type: ignore[union-attr]
        assert dose_schedule_status(condition, DayType.WEEKEND) == ScheduleStatus.OK
        assert dose_reason(condition) is None
        assert _build_dose(condition)["dose_time"] == "08:30"

    async def test_weekend_row_is_used_on_weekend(self) -> None:
        await DoseSchedule.create(
            dose_condition_id=self.breakfast.id, day_type=DayType.WEEKEND, calculated_time=time(10, 30)
        )
        condition = await self.reload(self.breakfast)

        assert schedule_for(condition, DayType.WEEKEND).calculated_time == time(10, 30)  # type: ignore[union-attr]
        assert _build_dose(condition, WEEKEND_DAY)["dose_time"] == "10:30"
        assert _build_dose(condition)["dose_time"] == "08:30"

    async def test_dose_time_prefers_adjusted_time(self) -> None:
        await DoseSchedule.filter(dose_condition_id=self.breakfast.id).update(adjusted_time=time(8, 0))

        assert _build_dose(await self.reload(self.breakfast))["dose_time"] == "08:00"

    async def test_skipped_meal_is_meal_skipped(self) -> None:
        await DoseSchedule.filter(dose_condition_id=self.breakfast.id).update(
            calculated_time=None, status=ScheduleStatus.NEEDS_CHECK
        )
        condition = await self.reload(self.breakfast)
        skipped_day = RoutineDay(DayType.WEEKDAY, NO_BREAKFAST)

        assert dose_reason(condition, skipped_day) == "meal_skipped"
        assert dose_reason(condition) == "meal_skipped"  # 일과가 아니라 저장된 행으로 정함(#304 설아 리뷰 5)
        assert dose_reason(await self.reload(self.dinner), skipped_day) is None  # 저녁은 그대로
        built = _build_dose(condition, skipped_day)
        assert (built["dose_time"], built["schedule_status"], built["reason"]) == (None, "needs_check", "meal_skipped")

    async def test_reason_follows_saved_row_not_current_routine(self) -> None:
        """끝난 약은 일과를 바꿔도 시간표를 다시 계산하지 않음 → 사유는 저장된 행 기준(#304 설아 리뷰 5)."""
        skipped_day = RoutineDay(DayType.WEEKDAY, NO_BREAKFAST)

        ok_row = await self.reload(self.breakfast)  # 행은 ok(08:30)인데 지금 일과는 아침을 안 먹음
        assert dose_reason(ok_row, skipped_day) is None
        built = _build_dose(ok_row, skipped_day)
        assert (built["dose_time"], built["schedule_status"], built["reason"]) == ("08:30", "ok", None)

        await DoseSchedule.filter(dose_condition_id=self.breakfast.id).update(
            calculated_time=None, status=ScheduleStatus.NEEDS_CHECK
        )
        assert dose_reason(await self.reload(self.breakfast)) == "meal_skipped"  # 지금 일과는 아침을 먹어도

    async def test_missing_row_of_known_meal_condition_is_timing_unknown(self) -> None:
        await DoseSchedule.filter(dose_condition_id=self.breakfast.id).delete()

        assert dose_reason(await self.reload(self.breakfast)) == "timing_unknown"
