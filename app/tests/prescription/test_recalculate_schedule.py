"""recalculate_schedule() DB 테스트 (명세 4장 [내부] recalculate_schedule()).

처방은 create_prescription()으로 실제와 같이 만들고, PATCH /dose-conditions가 하는 조건 저장은 직접 흉내 냅니다.
"""

from datetime import date, datetime, time
from typing import Any

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.dtos.dose_condition import DoseConditionUpdateRequest
from app.models.enums import DayType, DoseConditionType, IntakeStatus, MealType, QuestionReason, ScheduleStatus
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, PrescriptionItem
from app.models.users import DailyRoutine, User
from app.models.visit_questions import VisitQuestion
from app.services.dose_condition_service import update_dose_condition
from app.services.prescription_service import PrescriptionValidationError, create_prescription, recalculate_schedule

KST = config.TIMEZONE
REGISTERED = datetime(2026, 11, 20, 7, 0, tzinfo=KST)  # 11/20 아침 등록
NOW = datetime(2026, 11, 21, 10, 0, tzinfo=KST)  # 다음 날 10:00에 조건 변경
START = date(2026, 11, 20)


def line(name: str, doses: list[dict[str, Any]], *, total_days: int = 3, as_needed: bool = False) -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": name,
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": len(doses) or 3,
        "total_days": total_days,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": as_needed,
            "doses": doses,
            "cycle": {"type": "daily", "start_date": START.isoformat()},
        },
    }


BEDTIME = {"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}
MEAL_UNKNOWN_1 = {"dose_no": 1, "meal": None, "timing": "after_meal", "offset_min": 30}
MEAL_UNKNOWN_2 = {"dose_no": 2, "meal": None, "timing": "after_meal", "offset_min": 30}
BREAKFAST_1 = {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}
DINNER_2 = {"dose_no": 2, "meal": "dinner", "timing": "after_meal", "offset_min": 30}


class RecalculateScheduleTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-recalc", nickname="재계산")

    async def create(self, drugs: list[dict[str, Any]]) -> list[PrescriptionItem]:
        async with in_transaction() as conn:
            created = await create_prescription(
                conn, self.user.id, {"drugs": drugs},
                source="ocr", background_tasks=BackgroundTasks(), now=REGISTERED,
            )  # fmt: skip
        return [await PrescriptionItem.get(id=i.prescription_item_id) for i in created.items]

    async def conditions(self, item: PrescriptionItem) -> list[DoseCondition]:
        return await DoseCondition.filter(prescription_item_id=item.id).order_by("slot_no")

    async def recalc(self, item: PrescriptionItem, now: datetime = NOW):
        async with in_transaction() as conn:
            return await recalculate_schedule(conn, item.id, now=now)

    async def logs(self, item: PrescriptionItem) -> list[tuple[date, time, IntakeStatus]]:
        rows = await IntakeLog.filter(prescription_item_id=item.id).order_by("log_date", "scheduled_time")
        return [(r.log_date, r.scheduled_time, r.status) for r in rows]

    # ---- 확인 필요 → 모두 고름 ---------------------------------------------------------
    async def test_all_confirmed_creates_logs_from_now(self):
        [item] = await self.create([line("두번약", [MEAL_UNKNOWN_1, MEAL_UNKNOWN_2])])
        assert await self.logs(item) == []  # 확인 필요라 복용 기록 없음
        first, second = await self.conditions(item)
        await DoseCondition.filter(id=first.id).update(meal=MealType.BREAKFAST, user_confirmed=True)
        await DoseCondition.filter(id=second.id).update(meal=MealType.DINNER, user_confirmed=True)

        result = await self.recalc(item)

        assert result.prescription_item_id == item.id
        assert result.schedule_status == "ok" and result.remaining_to_confirm == 0
        assert result.dose_times == {first.id: "08:30", second.id: "19:00"}
        schedules = await DoseSchedule.filter(dose_condition__prescription_item_id=item.id).order_by("id")
        assert [(s.calculated_time, s.status) for s in schedules] == [
            (time(8, 30), ScheduleStatus.OK),
            (time(19, 0), ScheduleStatus.OK),
        ]
        # 11/21 10:00 이후 ~ 종료일 11/22: 11/21 아침(08:30)은 지나서 빠짐
        p = IntakeStatus.PENDING
        assert await self.logs(item) == [
            (date(2026, 11, 21), time(19, 0), p),
            (date(2026, 11, 22), time(8, 30), p),
            (date(2026, 11, 22), time(19, 0), p),
        ]
        log = await IntakeLog.filter(prescription_item_id=item.id).first()
        assert log is not None and log.user_id == self.user.id and log.dose_text == "1정"  # type: ignore[attr-defined]

    async def test_partly_confirmed_makes_no_logs(self):
        [item] = await self.create([line("두번약", [MEAL_UNKNOWN_1, MEAL_UNKNOWN_2])])
        first, second = await self.conditions(item)
        await DoseCondition.filter(id=first.id).update(meal=MealType.BREAKFAST, user_confirmed=True)

        result = await self.recalc(item)

        assert result.schedule_status == "needs_check" and result.remaining_to_confirm == 1
        assert result.dose_times == {first.id: "08:30", second.id: None}
        assert await self.logs(item) == []

    async def test_remaining_counts_whole_prescription(self):
        """6장 응답의 remaining_to_confirm은 같은 처방 전체에서 남은 확인 필요 회차 수."""
        item, other = await self.create(
            [line("두번약", [MEAL_UNKNOWN_1, MEAL_UNKNOWN_2]), line("다른약", [MEAL_UNKNOWN_1, MEAL_UNKNOWN_2])]
        )
        first, second = await self.conditions(item)
        await DoseCondition.filter(id__in=[first.id, second.id]).update(meal=MealType.LUNCH)
        await DoseCondition.filter(id=second.id).update(meal=MealType.DINNER)

        result = await self.recalc(item)

        assert result.schedule_status == "ok" and result.remaining_to_confirm == 2  # 다른약 2회차

    # ---- 이미 확인된 조건을 다시 고침 -----------------------------------------------------
    async def test_change_time_replaces_future_pending_only(self):
        [item] = await self.create([line("취침약", [BEDTIME])])
        await IntakeLog.filter(prescription_item_id=item.id, log_date=START).update(status=IntakeStatus.TAKEN)
        [condition] = await self.conditions(item)
        await DoseCondition.filter(id=condition.id).update(
            condition_type=DoseConditionType.AFTER_MEAL, meal=MealType.DINNER, offset_minutes=30
        )

        result = await self.recalc(item)

        assert result.dose_times == {condition.id: "19:00"}
        assert await self.logs(item) == [
            (date(2026, 11, 20), time(23, 0), IntakeStatus.TAKEN),  # 지난 기록은 그대로
            (date(2026, 11, 21), time(19, 0), IntakeStatus.PENDING),  # 오늘 23:00 → 19:00
            (date(2026, 11, 22), time(19, 0), IntakeStatus.PENDING),
        ]

    async def test_today_keeps_old_time_when_that_dose_already_passed(self):
        """오늘 08:30 회차가 이미 지났으면 오늘은 옛 기록을 두고, 내일부터 새 시각(설계 12/1)."""
        [item] = await self.create([line("아침약", [{**MEAL_UNKNOWN_1, "meal": "breakfast"}])])
        [condition] = await self.conditions(item)
        await DoseCondition.filter(id=condition.id).update(
            offset_minutes=None, condition_type=DoseConditionType.BEDTIME
        )

        await self.recalc(item)

        assert await self.logs(item) == [
            (date(2026, 11, 20), time(8, 30), IntakeStatus.PENDING),
            (date(2026, 11, 21), time(8, 30), IntakeStatus.PENDING),  # 10:00 기준 이미 지난 회차라 그대로
            (date(2026, 11, 22), time(23, 0), IntakeStatus.PENDING),
        ]

    async def test_future_taken_is_kept_and_not_duplicated(self):
        """오늘 23:00 회차를 미리 먹었으면(taken) 지우지도, 새 시각으로 또 만들지도 않음."""
        [item] = await self.create([line("취침약", [BEDTIME])])
        await IntakeLog.filter(prescription_item_id=item.id, log_date=date(2026, 11, 21)).update(
            status=IntakeStatus.TAKEN
        )
        [condition] = await self.conditions(item)
        await DoseCondition.filter(id=condition.id).update(
            condition_type=DoseConditionType.AFTER_MEAL, meal=MealType.DINNER, offset_minutes=30
        )

        await self.recalc(item)

        logs = await self.logs(item)
        assert [entry for entry in logs if entry[0] == date(2026, 11, 21)] == [
            (date(2026, 11, 21), time(23, 0), IntakeStatus.TAKEN)
        ]

    async def test_log_at_exactly_now_is_included(self):
        """경계는 create_prescription()과 같이 지금 시각과 같은 회차도 포함(≥ now)."""
        [item] = await self.create([line("취침약", [BEDTIME])])
        [condition] = await self.conditions(item)
        await DoseCondition.filter(id=condition.id).update(
            condition_type=DoseConditionType.AFTER_MEAL, meal=MealType.BREAKFAST, offset_minutes=30
        )

        await self.recalc(item, now=datetime(2026, 11, 21, 8, 30, tzinfo=KST))

        assert (date(2026, 11, 21), time(8, 30), IntakeStatus.PENDING) in await self.logs(item)

    async def test_needs_check_again_removes_future_pending(self):
        """확인된 조건을 다시 '모름'으로 돌리면 앞으로의 기록은 지우고 새로 만들지 않음."""
        [item] = await self.create([line("취침약", [BEDTIME])])
        [condition] = await self.conditions(item)
        await DoseCondition.filter(id=condition.id).update(condition_type=None)

        result = await self.recalc(item)

        assert result.schedule_status == "needs_check" and result.dose_times == {condition.id: None}
        assert await self.logs(item) == [(date(2026, 11, 20), time(23, 0), IntakeStatus.PENDING)]

    async def test_moved_pending_today_goes_to_new_time_even_if_passed(self):
        """오늘 아직 안 먹은 회차를 이미 지난 시각으로 옮겨도 오늘 칸을 새 시각으로 만듦(#151 채민님 질문).

        13:30에 '오늘 점심에 먹었고 저녁엔 안 먹음, 앞으로 점심'으로 바꾼 경우: 오늘 19:00 칸은 지우고
        오늘 13:00 칸을 만들어 체크할 수 있게 함. 오늘 회차 수도 그대로.
        """
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        _, second = await self.conditions(item)
        await DoseCondition.filter(id=second.id).update(meal=MealType.LUNCH)  # 저녁(19:00) → 점심(13:00)

        await self.recalc(item, now=datetime(2026, 11, 21, 13, 30, tzinfo=KST))

        p = IntakeStatus.PENDING
        assert [entry for entry in await self.logs(item) if entry[0] >= date(2026, 11, 21)] == [
            (date(2026, 11, 21), time(8, 30), p),  # 이미 지난 아침은 그대로
            (date(2026, 11, 21), time(13, 0), p),  # 19:00 → 13:00 (지났어도 오늘 칸 유지)
            (date(2026, 11, 22), time(8, 30), p),
            (date(2026, 11, 22), time(13, 0), p),
        ]

    # ---- 같은 시각 회차 (#151 설아님 리뷰) ---------------------------------------------------
    async def test_same_time_twice_is_422_and_changes_nothing(self):
        """같은 약의 두 회차가 같은 시각이 되면 intake_logs unique와 부딪히므로 422로 막고 아무것도 바꾸지 않음."""
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        before_logs = await self.logs(item)
        _, second = await self.conditions(item)
        await DoseCondition.filter(id=second.id).update(meal=MealType.BREAKFAST)  # 저녁 → 아침 (둘 다 08:30)

        with self.assertRaises(PrescriptionValidationError) as caught:
            await self.recalc(item)

        assert caught.exception.fields == {"timing": "같은 복용 조건이 두 번 있어요"}
        schedules = await DoseSchedule.filter(dose_condition__prescription_item_id=item.id).order_by("id")
        assert [s.calculated_time for s in schedules] == [time(8, 30), time(19, 0)]  # 시간표 그대로
        assert await self.logs(item) == before_logs  # 복용 기록 그대로

    async def test_different_conditions_same_time_by_routine_says_routine_overlap(self):
        """조건은 다른데 회원 일과로 계산하면 시각이 겹치면 '같은 조건'이 아니라 일과 때문이라고 알려 줌(#304 설아 리뷰 7)."""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=time(9, 0),
            lunch_time=time(11, 0), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        first = {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 60}  # 10:00
        [item] = await self.create([line("두번약", [first, DINNER_2])])
        _, second = await self.conditions(item)
        await DoseCondition.filter(id=second.id).update(  # 저녁 식후 30 → 점심 식전 60 (10:00)
            meal=MealType.LUNCH, condition_type=DoseConditionType.BEFORE_MEAL, offset_minutes=60
        )

        with self.assertRaises(PrescriptionValidationError) as caught:
            await self.recalc(item)

        assert caught.exception.fields == {"timing": "생활 일과로 계산하면 다른 회차와 복용 시각이 겹쳐요"}

    async def test_new_time_same_as_other_dose_adjusted_time_is_422_and_changes_nothing(self):
        """다른 회차를 직접 바꾼 시각과 새 계산 시각이 같으면 422(쓰는 시각 = adjusted ?? calculated, #304 재경 리뷰 1)."""
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        first, second = await self.conditions(item)
        await DoseSchedule.filter(dose_condition_id=first.id).update(adjusted_time=time(13, 0))
        before_logs = await self.logs(item)
        await DoseCondition.filter(id=second.id).update(meal=MealType.LUNCH)  # 저녁 → 점심 식후 30 (13:00)

        with self.assertRaises(PrescriptionValidationError) as caught:
            await self.recalc(item)

        assert caught.exception.fields == {"timing": "직접 바꾼 복용 시각이 다른 회차와 겹쳐요"}
        schedules = await DoseSchedule.filter(dose_condition__prescription_item_id=item.id).order_by("id")
        assert [(s.calculated_time, s.adjusted_time) for s in schedules] == [
            (time(8, 30), time(13, 0)),
            (time(19, 0), None),
        ]  # 시간표 그대로
        assert await self.logs(item) == before_logs  # 복용 기록 그대로

    async def test_copied_weekday_adjustment_same_as_weekend_time_is_422_and_changes_nothing(self):
        """새 주말 행이 이어받는 평일 조정 시각이 다른 회차의 주말 계산 시각과 같으면 422(#304 재경 리뷰 1)."""
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        first, _ = await self.conditions(item)
        await DoseSchedule.filter(dose_condition_id=first.id).update(
            adjusted_time=time(20, 0)
        )  # 평일은 19:00과 안 겹침
        await self.save_routine(DayType.WEEKEND, time(10, 0), time(19, 30))  # 주말 저녁 식후 30 = 20:00

        with self.assertRaises(PrescriptionValidationError) as caught:
            await self.recalc(item)

        assert caught.exception.fields == {"timing": "직접 바꾼 복용 시각이 다른 회차와 겹쳐요"}
        assert not await DoseSchedule.filter(
            dose_condition__prescription_item_id=item.id, day_type=DayType.WEEKEND
        ).exists()  # 주말 행을 만들지 않음

    async def test_skips_time_taken_by_other_dose_same_day(self):
        """다른 회차가 같은 날·같은 시각 기록을 이미 갖고 있으면 만들지 않음(설아님 재현 순서)."""
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        first, second = await self.conditions(item)
        now = datetime(2026, 11, 21, 7, 0, tzinfo=KST)  # 등록 다음 날 07:00
        await IntakeLog.filter(
            prescription_item_id=item.id, log_date=date(2026, 11, 21), scheduled_time=time(19, 0)
        ).update(status=IntakeStatus.TAKEN)  # 저녁 회차를 미리 먹음
        await DoseCondition.filter(id=second.id).update(meal=MealType.LUNCH)  # 저녁 → 점심
        await self.recalc(item, now=now)
        await DoseCondition.filter(id=first.id).update(meal=MealType.DINNER)  # 아침 → 저녁

        result = await self.recalc(item, now=now)  # 고치기 전: 오늘 19:00이 겹쳐 IntegrityError(500)

        assert result.schedule_status == "ok"
        today = [entry for entry in await self.logs(item) if entry[0] == date(2026, 11, 21)]
        # 아침이던 회차의 오늘 08:30은 남음(새 시각 19:00이 오늘 먹은 칸과 같아 옮길 수 없음, #310 설아 리뷰 1)
        assert today == [
            (date(2026, 11, 21), time(8, 30), IntakeStatus.PENDING),
            (date(2026, 11, 21), time(19, 0), IntakeStatus.TAKEN),
        ]

    # ---- 그 밖 ------------------------------------------------------------------------
    async def test_other_items_are_untouched(self):
        item, other = await self.create([line("취침약", [BEDTIME]), line("다른약", [BEDTIME])])
        before = await self.logs(other)
        [condition] = await self.conditions(item)
        await DoseCondition.filter(id=condition.id).update(
            condition_type=DoseConditionType.AFTER_MEAL, meal=MealType.DINNER, offset_minutes=30
        )

        await self.recalc(item)

        assert await self.logs(other) == before

    async def test_as_needed_is_noop(self):
        [item] = await self.create([line("필요시약", [], as_needed=True)])

        result = await self.recalc(item)

        assert result.schedule_status == "ok" and result.dose_times == {} and result.remaining_to_confirm == 0
        assert await self.logs(item) == []
        assert not await DoseSchedule.filter(dose_condition__prescription_item_id=item.id).exists()

    async def test_creates_missing_schedule_row(self):
        [item] = await self.create([line("취침약", [BEDTIME])])
        [condition] = await self.conditions(item)
        await DoseSchedule.filter(dose_condition_id=condition.id).delete()

        result = await self.recalc(item)

        assert result.dose_times == {condition.id: "23:00"}
        assert await DoseSchedule.filter(dose_condition_id=condition.id, status=ScheduleStatus.OK).count() == 1

    # ---- 회원 일과 (명세 4-10, 2차) -----------------------------------------------------
    async def save_routine(self, day_type: DayType, breakfast: time, dinner: time) -> None:
        await DailyRoutine.create(
            user=self.user, day_type=day_type, wake_time=time(6, 0), breakfast_time=breakfast,
            lunch_time=time(12, 30), dinner_time=dinner, sleep_time=time(23, 0),
        )  # fmt: skip

    async def schedules(self, item: PrescriptionItem) -> list[tuple[DayType, time | None, time | None]]:
        rows = await DoseSchedule.filter(dose_condition__prescription_item_id=item.id).order_by(
            "day_type", "dose_condition_id"
        )
        return [(r.day_type, r.calculated_time, r.adjusted_time) for r in rows]

    async def test_member_weekday_routine_is_used(self):
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        await self.save_routine(DayType.WEEKDAY, time(7, 0), time(18, 0))

        result = await self.recalc(item)

        assert list(result.dose_times.values()) == ["07:30", "18:30"]
        assert await self.schedules(item) == [
            (DayType.WEEKDAY, time(7, 30), None),
            (DayType.WEEKDAY, time(18, 30), None),
        ]

    async def test_weekend_routine_makes_weekend_rows_and_weekend_logs(self):
        # 11/21은 토요일. 평일은 기본 일과, 주말은 아침 10:00·저녁 20:00
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        await self.save_routine(DayType.WEEKEND, time(10, 0), time(20, 0))

        result = await self.recalc(item)

        assert list(result.dose_times.values()) == ["08:30", "19:00"]  # 응답은 평일 시각
        assert await self.schedules(item) == [
            (DayType.WEEKDAY, time(8, 30), None),
            (DayType.WEEKDAY, time(19, 0), None),
            (DayType.WEEKEND, time(10, 30), None),
            (DayType.WEEKEND, time(20, 30), None),
        ]
        later = [(d, t) for d, t, _ in await self.logs(item) if d >= date(2026, 11, 21)]
        assert later == [
            (
                date(2026, 11, 21),
                time(8, 30),
            ),  # 10:00 전에 지난 평일 시각 칸은 그대로(같은 회차·같은 날은 다시 안 만듦)
            (date(2026, 11, 21), time(20, 30)),
            (date(2026, 11, 22), time(10, 30)),
            (date(2026, 11, 22), time(20, 30)),
        ]

    async def test_logs_use_adjusted_time(self):
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        first, _ = await self.conditions(item)
        await DoseSchedule.filter(dose_condition_id=first.id).update(adjusted_time=time(8, 0))

        await self.recalc(item)

        assert (date(2026, 11, 22), time(8, 0), IntakeStatus.PENDING) in await self.logs(item)
        assert (date(2026, 11, 22), time(8, 30), IntakeStatus.PENDING) not in await self.logs(item)

    async def test_new_weekend_row_copies_weekday_adjustment(self):
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        first, _ = await self.conditions(item)
        await DoseSchedule.filter(dose_condition_id=first.id).update(
            adjusted_time=time(8, 0), adjust_warning="too_close"
        )
        await self.save_routine(DayType.WEEKEND, time(10, 0), time(20, 0))

        await self.recalc(item)

        weekend = await DoseSchedule.get(dose_condition_id=first.id, day_type=DayType.WEEKEND)
        assert (weekend.calculated_time, weekend.adjusted_time, weekend.adjust_warning) == (
            time(10, 30),
            time(8, 0),
            "too_close",
        )
        assert (date(2026, 11, 22), time(8, 0), IntakeStatus.PENDING) in await self.logs(item)

    async def test_weekend_rows_removed_without_weekend_routine(self):
        [item] = await self.create([line("두번약", [BREAKFAST_1, DINNER_2])])
        first, _ = await self.conditions(item)
        await DoseSchedule.create(dose_condition_id=first.id, day_type=DayType.WEEKEND, calculated_time=time(10, 30))

        await self.recalc(item)

        assert (
            await DoseSchedule.filter(dose_condition__prescription_item_id=item.id, day_type=DayType.WEEKEND).count()
            == 0
        )

    async def test_picking_a_skipped_meal_makes_other_dose_logs_and_question(self):
        # 회원이 아침을 먹지 않음. 끼니를 모르던 두 회차를 아침·저녁으로 고르면 아침 회차만 기록 없음
        [item] = await self.create([line("두번약", [MEAL_UNKNOWN_1, MEAL_UNKNOWN_2])])
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=None,
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        first, second = await self.conditions(item)
        await DoseCondition.filter(id=first.id).update(meal=MealType.BREAKFAST, user_confirmed=True)
        await DoseCondition.filter(id=second.id).update(meal=MealType.DINNER, user_confirmed=True)

        result = await self.recalc(item)

        assert result.dose_times == {first.id: None, second.id: "19:00"}
        assert result.schedule_status == "needs_check"  # 기록은 생겨도 아침 회차는 확인 필요
        assert [(d, t) for d, t, _ in await self.logs(item)] == [
            (date(2026, 11, 21), time(19, 0)),
            (date(2026, 11, 22), time(19, 0)),
        ]
        assert await VisitQuestion.filter(
            user_id=self.user.id, reason=QuestionReason.ROUTINE_CONFLICT, prescription_item_id=item.id
        ).exists()


class RoutineConflictOnConditionChangeTest(TestCase):
    """PATCH /dose-conditions 뒤 routine_conflict 질문: 방금 바꾼 회차가 새로 meal_skipped가 됐을 때만 더함(#304 설아 리뷰 6)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-conflict", nickname="질문", is_profile_completed=True)

    async def routine(self, day_type: DayType, breakfast: time | None) -> None:
        await DailyRoutine.create(
            user=self.user, day_type=day_type, wake_time=time(7, 0), breakfast_time=breakfast,
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip

    async def create(self, doses: list[dict[str, Any]]) -> list[DoseCondition]:
        async with in_transaction() as conn:
            created = await create_prescription(
                conn, self.user.id, {"drugs": [line("두번약", doses)]},
                source="ocr", background_tasks=BackgroundTasks(), now=REGISTERED,
            )  # fmt: skip
        item_id = created.items[0].prescription_item_id
        self.item_id = item_id
        return await DoseCondition.filter(prescription_item_id=item_id).order_by("slot_no")

    def questions(self):
        return VisitQuestion.filter(
            user_id=self.user.id, reason=QuestionReason.ROUTINE_CONFLICT, prescription_item_id=self.item_id
        )

    async def change(self, condition: DoseCondition, **body: Any) -> None:
        await update_dose_condition(condition.id, self.user.id, DoseConditionUpdateRequest(**body), now=NOW)

    async def test_deleted_question_is_not_re_added_by_other_dose_change(self):
        # 아침을 먹지 않는 회원. 아침 회차 때문에 생긴 질문을 지운 뒤 저녁 회차 분만 바꿈
        await self.routine(DayType.WEEKDAY, None)
        _, dinner = await self.create([BREAKFAST_1, DINNER_2])
        assert await self.questions().exists()
        await self.questions().delete()

        await self.change(dinner, offset_min=60)

        assert not await self.questions().exists()

    async def test_still_skipped_dose_change_does_not_re_add(self):
        # 이미 meal_skipped였던 아침 회차의 분만 바꿔도 새로 생긴 게 아님
        await self.routine(DayType.WEEKDAY, None)
        breakfast, _ = await self.create([BREAKFAST_1, DINNER_2])
        await self.questions().delete()

        await self.change(breakfast, offset_min=60)

        assert not await self.questions().exists()

    async def test_newly_skipped_dose_adds_question(self):
        await self.routine(DayType.WEEKDAY, None)
        first, _ = await self.create([MEAL_UNKNOWN_1, DINNER_2])
        assert not await self.questions().exists()

        await self.change(first, meal="breakfast")

        assert await self.questions().exists()

    async def test_newly_skipped_on_weekend_routine_only_adds_question(self):
        # 평일엔 아침을 먹고 주말엔 안 먹음. 점심 회차를 아침으로 바꾸면 주말에 새로 meal_skipped
        await self.routine(DayType.WEEKDAY, time(8, 0))
        await self.routine(DayType.WEEKEND, None)
        lunch = {"dose_no": 1, "meal": "lunch", "timing": "after_meal", "offset_min": 30}
        first, _ = await self.create([lunch, DINNER_2])
        assert not await self.questions().exists()

        await self.change(first, meal="breakfast")

        assert await self.questions().exists()
