"""챗봇의 오늘과 복용 시각(명세 7-6 프롬프트 복용 시각, 4-10 '시간표 행'·`routine_today()`, #304 리뷰 후속)을 확인합니다.

`chat_day()`·`load_current_drugs()`·`build_user_content()`. 사용량 상한(KST 0시)은 `test_chat_quota.py`에서 확인합니다.
"""

from datetime import date, datetime, time

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.models.enums import DayType, DoseConditionType, ScheduleStatus
from app.models.prescriptions import DoseCondition, DoseSchedule
from app.models.users import DailyRoutine, User
from app.services.chat_service import CurrentDrug, build_user_content, chat_day, load_current_drugs
from app.services.daily_routine import DEFAULT_ROUTINE, RoutineDay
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
        (drug,) = await load_current_drugs(self.user.id, WEDNESDAY, RoutineDay(day_type, DEFAULT_ROUTINE))
        return drug.dose_times

    async def weekday_drug(self) -> CurrentDrug:
        (drug,) = await load_current_drugs(self.user.id, WEDNESDAY, RoutineDay(DayType.WEEKDAY, DEFAULT_ROUTINE))
        return drug

    async def make_unconfirmed(self, condition: DoseCondition, **unknown: None) -> None:
        """회차의 끼니나 복용법을 비우고 시간표를 확인 필요로 변경합니다."""
        await DoseCondition.filter(id=condition.id).update(**unknown)
        await DoseSchedule.filter(dose_condition_id=condition.id).update(
            status=ScheduleStatus.NEEDS_CHECK, calculated_time=None
        )

    async def day_of(self, now: datetime) -> tuple[date, DayType]:
        today, day = await chat_day(self.user.id, now)
        return today, day.day_type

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
        (drug,) = await load_current_drugs(self.user.id, WEDNESDAY, RoutineDay(DayType.WEEKEND, DEFAULT_ROUTINE))
        assert drug.meal_skipped == (
            "1회차 오늘 복용 시각 없음(그 끼니를 먹지 않는 날, 약사·의사에게 복용 시간 확인 필요)",
        )
        assert drug.unconfirmed_dose_nos == ()  # 같은 회차를 두 번 안내하지 않음
        content = build_user_content("질문", [drug], [], None)
        assert (
            "/ 오늘 복용 시각 19:00 / 1회차 오늘 복용 시각 없음(그 끼니를 먹지 않는 날, 약사·의사에게 복용 시간 확인 필요)"
            in content
        )

    async def test_meal_unknown_dose_no_in_prompt(self) -> None:
        # 시각을 아는 회차와 섞이면 몇 회차를 모르는지 번호로 안내 (#369 리뷰)
        await self.make_unconfirmed(self.breakfast, meal=None)

        drug = await self.weekday_drug()
        assert (drug.dose_times, drug.meal_skipped, drug.unconfirmed_dose_nos) == (["19:00"], (), (1,))
        assert "끼니 확인 필요 / 오늘 복용 시각 19:00 / 1회차 복용 시간 확인 필요" in build_user_content(
            "질문", [drug], [], None
        )

    async def test_all_doses_unconfirmed(self) -> None:
        dinner = await DoseCondition.get(prescription_item_id=self.breakfast.prescription_item_id, slot_no=2)
        for condition in (self.breakfast, dinner):
            await self.make_unconfirmed(condition, condition_type=None)

        drug = await self.weekday_drug()
        assert (drug.dose_times, drug.unconfirmed_dose_nos) == ([], (1, 2))
        assert "복용 조건 확인 필요 / 1·2회차 복용 시간 확인 필요" in build_user_content("질문", [drug], [], None)

    async def test_meal_skipped_and_unconfirmed_together(self) -> None:
        # 먹지 않는 끼니의 회차와 끼니를 모르는 회차는 서로 다른 안내로 구분
        dinner = await DoseCondition.get(prescription_item_id=self.breakfast.prescription_item_id, slot_no=2)
        await DoseSchedule.filter(dose_condition_id=self.breakfast.id).update(
            status=ScheduleStatus.NEEDS_CHECK, calculated_time=None
        )
        await self.make_unconfirmed(dinner, meal=None)

        drug = await self.weekday_drug()
        assert (drug.dose_times, drug.unconfirmed_dose_nos) == ([], (2,))
        assert "끼니 확인 필요 / 2회차 복용 시간 확인 필요 / 1회차 오늘 복용 시각 없음(" in build_user_content(
            "질문", [drug], [], None
        )

    async def test_no_unconfirmed_note(self) -> None:
        # 시각을 모두 아는 약과 필요시 약(시간표 없음)은 회차 안내 제외
        assert "확인 필요" not in build_user_content("질문", [await self.weekday_drug()], [], None)

        await DoseSchedule.all().delete()
        await DoseCondition.all().update(condition_type=DoseConditionType.AS_NEEDED, meal=None)
        drug = await self.weekday_drug()
        assert (drug.dose_times, drug.unconfirmed_dose_nos) == ([], ())
        assert "확인 필요" not in build_user_content("질문", [drug], [], None)

    async def test_today_before_boundary_is_yesterday(self) -> None:
        # 기본 일과의 날짜 경계는 03:00 (명세 4-10)
        assert await self.day_of(datetime(2026, 12, 17, 1, 0, tzinfo=KST)) == (WEDNESDAY, DayType.WEEKDAY)
        assert await self.day_of(datetime(2026, 12, 17, 4, 0, tzinfo=KST)) == (date(2026, 12, 17), DayType.WEEKDAY)

    async def test_weekend_row_type_needs_weekend_routine(self) -> None:
        noon = datetime(2026, 12, 19, 12, 0, tzinfo=KST)
        assert await self.day_of(noon) == (SATURDAY, DayType.WEEKDAY)

        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKEND, wake_time=time(9, 0), breakfast_time=time(10, 0),
            lunch_time=time(13, 0), dinner_time=time(19, 0), sleep_time=time(23, 30),
        )  # fmt: skip

        assert await self.day_of(noon) == (SATURDAY, DayType.WEEKEND)
