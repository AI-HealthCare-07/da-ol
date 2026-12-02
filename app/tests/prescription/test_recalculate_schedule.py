"""recalculate_schedule() DB 테스트 (명세 4장 [내부] recalculate_schedule()).

처방은 create_prescription()으로 실제와 같이 만들고, PATCH /dose-conditions가 하는 조건 저장은 직접 흉내 냅니다.
"""

from datetime import date, datetime, time
from typing import Any

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.models.enums import DoseConditionType, IntakeStatus, MealType, ScheduleStatus
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, PrescriptionItem
from app.models.users import User
from app.services.prescription_service import create_prescription, recalculate_schedule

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
