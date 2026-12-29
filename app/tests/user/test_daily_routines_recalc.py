"""PUT /users/me/daily-routines의 다시 계산 (명세 4장 처리 순서 3~5·7, REQ-MED-011).

시각을 고정하려고 서비스 함수를 바로 부릅니다. 12/16(수) 시작 7일 약 → 12/19(토)·12/20(일)이 기간 안.
남긴 직접 조정은 새 끼니 시각으로 경고를 다시 판정합니다(처리 순서 4·7, PATCH /dose-schedules와 같은 기준).
"""

from datetime import date, datetime, time
from typing import Any

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.dtos.daily_routine import DailyRoutinesPutRequest
from app.dtos.dose_condition import DoseConditionUpdateRequest
from app.models.enums import DayType, IntakeStatus, QuestionReason
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule
from app.models.users import DailyRoutine, User
from app.models.visit_questions import VisitQuestion
from app.services.daily_routine_service import DailyRoutineValidationError
from app.services.dose_condition_service import update_dose_condition
from app.services.prescription_service import create_prescription
from app.services.routine_schedule import save_daily_routines
from app.services.visit_question_service import add_auto_question

KST = config.TIMEZONE
WED, THU, SAT = date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 19)
NOW = datetime(2026, 12, 16, 10, 0, tzinfo=KST)

DEFAULT = {
    "wake_time": "07:00",
    "breakfast_time": "08:00",
    "lunch_time": "12:30",
    "dinner_time": "18:30",
    "sleep_time": "23:00",
}
EARLY_BREAKFAST = {**DEFAULT, "wake_time": "06:00", "breakfast_time": "07:00"}
LATE_WEEKEND = {**DEFAULT, "wake_time": "09:00", "breakfast_time": "10:00"}
BREAKFAST_1 = {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}
DINNER_2 = {"dose_no": 2, "meal": "dinner", "timing": "after_meal", "offset_min": 30}
LUNCH_BEFORE_2 = {"dose_no": 2, "meal": "lunch", "timing": "before_meal", "offset_min": 30}
MEAL_UNKNOWN_1 = {"dose_no": 1, "meal": None, "timing": "after_meal", "offset_min": 30}
BREAKFAST_2 = {"dose_no": 2, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}
NO_BREAKFAST = {**DEFAULT, "breakfast_time": None}


def line(doses: list[dict[str, Any]], name: str = "아침저녁약") -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": name,
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": len(doses),
        "total_days": 7,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": False,
            "doses": doses,
            "cycle": {"type": "daily", "start_date": WED.isoformat()},
        },
    }


class TestDailyRoutinesRecalc(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4401", nickname="재계산1", is_profile_completed=True)

    async def create(self, doses: list[dict[str, Any]] | None = None) -> None:
        async with in_transaction() as conn:
            await create_prescription(
                conn, self.user.id, {"drugs": [line(doses or [BREAKFAST_1, DINNER_2])]},
                source="ocr", background_tasks=BackgroundTasks(), now=datetime(2026, 12, 16, 7, 0, tzinfo=KST),
            )  # fmt: skip

    async def save(
        self, weekday: dict[str, Any], weekend: dict[str, Any] | None = None, *, use: list[int] | None = None,
        now: datetime = NOW,
    ):  # fmt: skip
        body = DailyRoutinesPutRequest.model_validate(
            {"routines": {"weekday": weekday, "weekend": weekend}, "use_calculated": use or []}
        )
        async with in_transaction() as conn:
            return await save_daily_routines(conn, self.user.id, body, now=now)

    async def row(self, slot: int, day_type: DayType = DayType.WEEKDAY) -> DoseSchedule | None:
        return await DoseSchedule.get_or_none(
            dose_condition__prescription_item__prescription__user_id=self.user.id,
            dose_condition__slot_no=slot,
            day_type=day_type,
        )

    async def times(self, day: date) -> list[tuple[time, IntakeStatus]]:
        logs = await IntakeLog.filter(user_id=self.user.id, log_date=day).order_by("scheduled_time")
        return [(log.scheduled_time, log.status) for log in logs]

    async def test_new_weekday_routine_recalculates_rows_and_future_logs(self) -> None:
        await self.create()

        saved = await self.save(EARLY_BREAKFAST)

        assert saved.changed_count == 1
        breakfast = await self.row(1)
        assert breakfast is not None and breakfast.calculated_time == time(7, 30)
        p = IntakeStatus.PENDING
        assert await self.times(WED) == [(time(8, 30), p), (time(19, 0), p)]  # 오늘 아침은 옛 시각이 지나서 그대로
        assert await self.times(THU) == [(time(7, 30), p), (time(19, 0), p)]

    async def test_today_moves_when_old_time_not_passed(self) -> None:
        await self.create()

        await self.save(EARLY_BREAKFAST, now=datetime(2026, 12, 16, 8, 0, tzinfo=KST))

        assert [at for at, _ in await self.times(WED)] == [time(7, 30), time(19, 0)]

    async def test_taken_log_is_kept(self) -> None:
        await self.create()
        await IntakeLog.filter(user_id=self.user.id, log_date=WED, scheduled_time=time(19, 0)).update(
            status=IntakeStatus.TAKEN, taken_at=NOW
        )

        await self.save({**DEFAULT, "dinner_time": "19:00"})

        assert await self.times(WED) == [(time(8, 30), IntakeStatus.PENDING), (time(19, 0), IntakeStatus.TAKEN)]
        assert [at for at, _ in await self.times(THU)] == [time(8, 30), time(19, 30)]

    async def test_adjusted_time_stays_unless_use_calculated(self) -> None:
        await self.create()
        dinner = await self.row(2)
        assert dinner is not None
        await DoseSchedule.filter(id=dinner.id).update(adjusted_time=time(20, 0), adjust_warning="order_changed")

        await self.save({**DEFAULT, "dinner_time": "19:00"})
        kept = await self.row(2)
        assert kept is not None and (kept.calculated_time, kept.adjusted_time) == (time(19, 30), time(20, 0))
        assert [at for at, _ in await self.times(THU)] == [time(8, 30), time(20, 0)]

        await self.save({**DEFAULT, "dinner_time": "19:00"}, use=[dinner.id])
        cleared = await self.row(2)
        assert cleared is not None and (cleared.adjusted_time, cleared.adjust_warning) == (None, None)
        assert [at for at, _ in await self.times(THU)] == [time(8, 30), time(19, 30)]

    async def test_weekend_routine_adds_weekend_rows_and_logs(self) -> None:
        await self.create()

        await self.save(DEFAULT, LATE_WEEKEND)

        weekend = await self.row(1, DayType.WEEKEND)
        assert weekend is not None and weekend.calculated_time == time(10, 30)
        assert [at for at, _ in await self.times(SAT)] == [time(10, 30), time(19, 0)]
        assert [at for at, _ in await self.times(THU)] == [time(8, 30), time(19, 0)]

    async def test_new_weekend_row_skips_copy_when_weekday_in_use_calculated(self) -> None:
        await self.create()
        breakfast = await self.row(1)
        assert breakfast is not None
        await DoseSchedule.filter(id=breakfast.id).update(adjusted_time=time(8, 0))

        await self.save(DEFAULT, LATE_WEEKEND, use=[breakfast.id])

        weekend = await self.row(1, DayType.WEEKEND)
        assert weekend is not None and weekend.adjusted_time is None
        weekday = await self.row(1)
        assert weekday is not None and weekday.adjusted_time is None  # 평일 행도 새 계산값

    async def test_removing_weekend_routine_deletes_weekend_rows(self) -> None:
        await self.create()
        await self.save(DEFAULT, LATE_WEEKEND)

        await self.save(DEFAULT, None)

        assert await self.row(1, DayType.WEEKEND) is None
        assert [at for at, _ in await self.times(SAT)] == [time(8, 30), time(19, 0)]

    async def test_same_time_doses_are_rejected_and_nothing_saved(self) -> None:
        # 아침 식후 30분과 점심 식전 30분이 둘 다 08:30이 됨
        await self.create([BREAKFAST_1, LUNCH_BEFORE_2])

        with self.assertRaises(DailyRoutineValidationError) as caught:
            await self.save({**DEFAULT, "lunch_time": "09:00"})

        assert caught.exception.fields == {"routines.weekday.lunch_time": "이 시각이면 아침저녁약 복용 시각이 겹쳐요"}
        assert await DailyRoutine.filter(user_id=self.user.id).count() == 0
        lunch = await self.row(2)
        assert lunch is not None and lunch.calculated_time == time(12, 0)

    # ---- 끼니 건너뛰기 (명세 4-10, 12/15 설아) ----------------------------------------
    async def conflict_questions(self) -> list[VisitQuestion]:
        return await VisitQuestion.filter(user_id=self.user.id, reason=QuestionReason.ROUTINE_CONFLICT)

    async def test_skipped_meal_dose_only_has_no_logs(self) -> None:
        await self.create()

        await self.save(NO_BREAKFAST)

        breakfast = await self.row(1)
        assert breakfast is not None and (breakfast.calculated_time, breakfast.status.value) == (None, "needs_check")
        assert [at for at, _ in await self.times(THU)] == [time(19, 0)]  # 저녁 기록은 생김
        [question] = await self.conflict_questions()
        assert question.resolved_at is None

    async def test_weekend_only_skip_removes_weekend_logs_only(self) -> None:
        await self.create()

        await self.save(DEFAULT, {**LATE_WEEKEND, "breakfast_time": None})

        assert [at for at, _ in await self.times(THU)] == [time(8, 30), time(19, 0)]
        assert [at for at, _ in await self.times(SAT)] == [time(19, 0)]

    async def test_meal_unknown_with_skipped_keeps_first_phase_rule(self) -> None:
        # 회차 1은 끼니를 모름(meal_unknown) → 그 약은 기록 없음(건너뛴 회차가 있어도)
        await self.create([MEAL_UNKNOWN_1, BREAKFAST_2])
        assert await self.times(THU) == []

        await self.save(NO_BREAKFAST)

        assert await self.times(THU) == []

    async def test_restoring_meal_brings_logs_back_and_resolves_question(self) -> None:
        await self.create()
        await self.save(NO_BREAKFAST)

        await self.save(DEFAULT)

        breakfast = await self.row(1)
        assert breakfast is not None and (breakfast.calculated_time, breakfast.status.value) == (time(8, 30), "ok")
        assert [at for at, _ in await self.times(THU)] == [time(8, 30), time(19, 0)]
        [question] = await self.conflict_questions()
        assert question.resolved_at is not None  # 지우지 않고 해결됨

    async def test_still_skipped_meal_does_not_bring_back_deleted_question(self) -> None:
        """명세 처리 순서 6 '새로 meal_skipped가 된 약'만 질문. 회원이 지운 질문(7-E DELETE)을 다시 만들지 않음."""
        await self.create()
        await self.save(NO_BREAKFAST)
        [question] = await self.conflict_questions()
        await question.delete()

        await self.save({**NO_BREAKFAST, "dinner_time": "19:00"})  # 아침은 여전히 먹지 않음

        assert await self.conflict_questions() == []

    async def test_newly_skipped_weekend_meal_adds_question(self) -> None:
        await self.create()
        await self.save(DEFAULT)

        await self.save(DEFAULT, {**LATE_WEEKEND, "breakfast_time": None})

        assert len(await self.conflict_questions()) == 1

    # ---- 남긴 조정값의 경고 다시 판정 (처리 순서 4·7) ----
    async def adjusted_questions(self) -> list[VisitQuestion]:
        return await VisitQuestion.filter(user_id=self.user.id, reason=QuestionReason.TIME_ADJUSTED)

    async def test_kept_adjustment_gets_new_warning_and_question(self) -> None:
        await self.create()
        breakfast = await self.row(1)
        assert breakfast is not None
        await DoseSchedule.filter(id=breakfast.id).update(adjusted_time=time(8, 15))  # 아침 08:00 뒤라 경고 없음

        await self.save({**DEFAULT, "breakfast_time": "08:30"})

        judged = await self.row(1)
        assert judged is not None and judged.adjust_warning == "after_meal_moved_before"
        [question] = await self.adjusted_questions()
        condition = await breakfast.dose_condition
        assert question.prescription_item_id == condition.prescription_item_id  # type: ignore[attr-defined]
        assert question.resolved_at is None

    async def test_warning_gone_resolves_question(self) -> None:
        await self.create()
        breakfast = await self.row(1)
        assert breakfast is not None
        await DoseSchedule.filter(id=breakfast.id).update(
            adjusted_time=time(7, 30), adjust_warning="after_meal_moved_before"
        )
        condition = await breakfast.dose_condition
        item = await condition.prescription_item
        await add_auto_question(
            None, user_id=self.user.id, reason=QuestionReason.TIME_ADJUSTED, prescription_id=item.prescription_id,  # type: ignore[attr-defined]
            prescription_item_id=item.id, drug_name="아침저녁약", context_detail="07:30",
        )  # fmt: skip

        await self.save(EARLY_BREAKFAST)  # 아침 07:00 → 07:30은 식후

        judged = await self.row(1)
        assert judged is not None and (judged.adjusted_time, judged.adjust_warning) == (time(7, 30), None)
        [question] = await self.adjusted_questions()
        assert question.resolved_at is not None

    async def test_new_weekend_row_is_judged_with_weekend_routine(self) -> None:
        await self.create()
        breakfast = await self.row(1)
        assert breakfast is not None
        await DoseSchedule.filter(id=breakfast.id).update(adjusted_time=time(8, 15))

        await self.save(DEFAULT, LATE_WEEKEND)  # 주말 아침 10:00 → 복사된 08:15는 식사 전

        weekday, weekend = await self.row(1), await self.row(1, DayType.WEEKEND)
        assert weekday is not None and weekday.adjust_warning is None
        assert weekend is not None and (weekend.adjusted_time, weekend.adjust_warning) == (
            time(8, 15), "after_meal_moved_before"
        )  # fmt: skip
        assert len(await self.adjusted_questions()) == 1

    async def test_unchanged_warning_does_not_add_question_again(self) -> None:
        """이미 경고가 있던 회차는 '새로 생긴' 경고가 아니라 질문을 다시 만들지 않음(회원이 지운 질문을 살리지 않게)."""
        await self.create()
        dinner = await self.row(2)
        assert dinner is not None
        await DoseSchedule.filter(id=dinner.id).update(
            adjusted_time=time(18, 0), adjust_warning="after_meal_moved_before"
        )

        await self.save({**DEFAULT, "lunch_time": "12:00"})

        judged = await self.row(2)
        assert judged is not None and judged.adjust_warning == "after_meal_moved_before"
        assert await self.adjusted_questions() == []


BEDTIME_2 = {"dose_no": 2, "meal": None, "timing": "bedtime", "offset_min": None}
SLEEP_0030 = {**DEFAULT, "sleep_time": "00:30"}
SLEEP_0130 = {**DEFAULT, "sleep_time": "01:30"}


class TestAfterMidnightBedtime(TestCase):
    """취침이 자정을 넘는 일과(명세 4-10 '하루'): 기록은 복용 일시(경계 기준)로 '지금 이후'를 고름(#304 설아 리뷰 1·2)."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4402", nickname="자정넘김", is_profile_completed=True)

    async def routine(self, sleep: time) -> None:
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=time(8, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=sleep,
        )  # fmt: skip

    async def create(self) -> None:
        async with in_transaction() as conn:
            await create_prescription(
                conn, self.user.id, {"drugs": [line([BREAKFAST_1, BEDTIME_2], name="아침취침약")]},
                source="ocr", background_tasks=BackgroundTasks(), now=datetime(2026, 12, 16, 7, 0, tzinfo=KST),
            )  # fmt: skip

    async def save(self, weekday: dict[str, Any], *, now: datetime):
        body = DailyRoutinesPutRequest.model_validate({"routines": {"weekday": weekday, "weekend": None}})
        async with in_transaction() as conn:
            return await save_daily_routines(conn, self.user.id, body, now=now)

    async def bedtime_logs(self, day: date) -> list[tuple[time, IntakeStatus]]:
        logs = await IntakeLog.filter(user_id=self.user.id, log_date=day, scheduled_time__lt=time(7, 0)).order_by(
            "scheduled_time"
        )
        return [(log.scheduled_time, log.status) for log in logs] + [
            (log.scheduled_time, log.status)
            for log in await IntakeLog.filter(user_id=self.user.id, log_date=day, scheduled_time__gte=time(20, 0))
        ]

    async def test_moving_bedtime_past_midnight_is_not_500(self) -> None:
        await self.create()  # 기본 일과: 취침 전 23:00

        await self.save(SLEEP_0030, now=NOW)  # 같은 날 10:00

        assert await self.bedtime_logs(WED) == [(time(0, 30), IntakeStatus.PENDING)]  # 12/16 밤 = 12/17 00:30, 하나만
        assert await self.bedtime_logs(THU) == [(time(0, 30), IntakeStatus.PENDING)]

    async def test_moving_bedtime_back_before_midnight_moves_today(self) -> None:
        await self.routine(time(0, 30))
        await self.create()

        await self.save(DEFAULT, now=NOW)  # 오늘 00:30 칸(12/17 새벽)은 아직 안 지남

        assert await self.bedtime_logs(WED) == [(time(23, 0), IntakeStatus.PENDING)]

    async def test_change_after_midnight_keeps_one_slot_for_yesterday(self) -> None:
        await self.routine(time(0, 30))
        await self.create()

        await self.save(SLEEP_0130, now=datetime(2026, 12, 17, 0, 10, tzinfo=KST))  # 아직 12/16의 하루

        assert await self.bedtime_logs(WED) == [(time(1, 30), IntakeStatus.PENDING)]

    async def test_taken_after_midnight_is_not_made_again(self) -> None:
        """00:30 약을 이미 먹고 00:40에 취침을 01:30으로 바꿔도 12/16에 칸을 또 만들지 않음(같은 약을 두 번 먹게 하지 않음)."""
        await self.routine(time(0, 30))
        await self.create()
        await IntakeLog.filter(user_id=self.user.id, log_date=WED, scheduled_time=time(0, 30)).update(
            status=IntakeStatus.TAKEN, taken_at=datetime(2026, 12, 17, 0, 30, tzinfo=KST)
        )

        await self.save(SLEEP_0130, now=datetime(2026, 12, 17, 0, 40, tzinfo=KST))

        assert await self.bedtime_logs(WED) == [(time(0, 30), IntakeStatus.TAKEN)]
        assert await self.bedtime_logs(THU) == [(time(1, 30), IntakeStatus.PENDING)]

    async def test_dose_condition_to_bedtime_with_after_midnight_sleep(self) -> None:
        """취침 00:30 회원이 PATCH /dose-conditions로 저녁 식후를 취침 전으로 바꿔도 500이 아님(recalculate_schedule 경로)."""
        await self.routine(time(0, 30))
        async with in_transaction() as conn:
            created = await create_prescription(
                conn, self.user.id, {"drugs": [line([BREAKFAST_1, DINNER_2], name="아침저녁약")]},
                source="ocr", background_tasks=BackgroundTasks(), now=datetime(2026, 12, 16, 7, 0, tzinfo=KST),
            )  # fmt: skip
        dinner = await DoseCondition.get(prescription_item_id=created.items[0].prescription_item_id, slot_no=2)

        await update_dose_condition(dinner.id, self.user.id, DoseConditionUpdateRequest(timing="bedtime"), now=NOW)

        assert await self.bedtime_logs(WED) == [(time(0, 30), IntakeStatus.PENDING)]
