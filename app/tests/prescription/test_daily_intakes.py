"""get_daily_intakes() DB 테스트 (명세 4장 GET /intakes?date=).

처방은 create_prescription()으로 실제와 같이 만들고, 복용 기록 상태만 직접 바꿉니다.
"""

from datetime import date, datetime, time, timedelta
from typing import Any

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.models.drugs import Drug
from app.models.enums import DayType, DrugDataSource, IntakeStatus, ScheduleStatus
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseSchedule, PrescriptionItem
from app.models.users import DailyRoutine, User
from app.services.intake_service import (
    IntakeDateOutOfRangeError,
    IntakeFutureDateError,
    get_daily_intakes,
    get_day_summary,
    update_intake,
)
from app.services.prescription_query import get_confirmed_prescription
from app.services.prescription_service import create_prescription

KST = config.TIMEZONE
TODAY = date(2026, 11, 20)
NOW = datetime(2026, 11, 20, 10, 0, tzinfo=KST)  # 오늘 10:00 조회
REGISTERED = datetime(2026, 11, 14, 7, 0, tzinfo=KST)  # 6일 전 아침에 등록 → 그날부터 모든 회차 기록


def drug_line(name: str, *, start: date = date(2026, 11, 14), total_days: int = 10, **kw: Any) -> dict[str, Any]:
    line: dict[str, Any] = {
        "drug_id": None,
        "drug_name": name,
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": 3,
        "total_days": total_days,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": False,
            "doses": [
                {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
                {"dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30},
                {"dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
            ],
            "cycle": {"type": "daily", "start_date": start.isoformat()},
        },
    }
    line.update(kw)
    return line


def bedtime_line(name: str, **kw: Any) -> dict[str, Any]:
    line = drug_line(name, times_per_day=1, **kw)
    line["dose_per_time"]["text"] = "1캡슐"
    line["dosage"]["doses"] = [{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}]
    return line


def as_needed_line(name: str, **kw: Any) -> dict[str, Any]:
    line = drug_line(name, **kw)
    line["dosage"].update(as_needed=True, doses=[])
    return line


def meal_unknown_line(name: str, **kw: Any) -> dict[str, Any]:
    """1일 2회 식후 30분인데 끼니를 모름 → 회차 둘 다 meal_unknown."""
    line = drug_line(name, times_per_day=2, **kw)
    line["dosage"]["doses"] = [
        {"dose_no": 1, "meal": None, "timing": "after_meal", "offset_min": 30},
        {"dose_no": 2, "meal": None, "timing": "after_meal", "offset_min": 30},
    ]
    return line


def mixed_unknown_line(name: str, **kw: Any) -> dict[str, Any]:
    """회차 1은 끼니만 모르고 회차 2는 복용법 자체를 모름 → 약은 timing_unknown."""
    line = drug_line(name, times_per_day=2, **kw)
    line["dosage"]["doses"] = [
        {"dose_no": 1, "meal": None, "timing": "after_meal", "offset_min": 30},
        {"dose_no": 2, "meal": None, "timing": None, "offset_min": None},
    ]
    return line


class DailyIntakesTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-intake", nickname="복용테스터")
        self.other = await User.create(kakao_id="kakao-intake-other", nickname="다른회원")
        self.drug = await Drug.create(
            item_seq="400000001", item_name="다올정 10밀리그램", item_name_norm="다올정10밀리그램", is_oral=True,
            data_fetched_at=date(2026, 11, 1), data_source=DrugDataSource.EASY_DRUG,
        )  # fmt: skip

    async def create(self, drugs: list[dict[str, Any]], *, user: User | None = None, now: datetime = REGISTERED):
        async with in_transaction() as conn:
            return await create_prescription(
                conn, (user or self.user).id, {"drugs": drugs},
                source="ocr", background_tasks=BackgroundTasks(), now=now,
            )  # fmt: skip

    async def get(self, log_date: date | None, *, now: datetime = NOW, user: User | None = None):
        async with in_transaction() as conn:
            return await get_daily_intakes(conn, (user or self.user).id, log_date, now=now)

    async def set_status(self, log_date: date, at: time, status: IntakeStatus, taken_at: datetime | None = None):
        await IntakeLog.filter(user_id=self.user.id, log_date=log_date, scheduled_time=at).update(
            status=status, taken_at=taken_at
        )

    async def schedule_ids(self, prescription_id: int) -> list[int]:
        return await DoseSchedule.filter(
            dose_condition__prescription_item__prescription_id=prescription_id
        ).values_list("id", flat=True)  # type: ignore[return-value]

    # ---- slots ----------------------------------------------------------------------
    async def test_slots_grouped_by_scheduled_time_in_order(self):
        await self.create([drug_line("다올정 10mg", drug_id=self.drug.id), bedtime_line("새싹캡슐")])
        taken_at = datetime(2026, 11, 20, 8, 41, 5, tzinfo=KST)
        await self.set_status(TODAY, time(8, 30), IntakeStatus.TAKEN, taken_at)

        result = await self.get(TODAY)

        assert result.log_date == TODAY
        assert [s.scheduled_time for s in result.slots] == ["08:30", "13:00", "19:00", "23:00"]
        first = result.slots[0].items[0]
        assert first.drug_name == "다올정 10밀리그램"  # drug_id가 있으면 drugs.item_name
        assert first.dose_text == "1정" and first.condition_label == "아침 식후 30분"
        assert first.status == "taken" and first.taken_at == taken_at
        assert first.taken_at is not None and first.taken_at.utcoffset() == timedelta(hours=9)  # KST로 내려줌
        log = await IntakeLog.get(id=first.intake_id)
        assert first.prescription_item_id == log.prescription_item_id  # type: ignore[attr-defined]
        bedtime = result.slots[3].items[0]
        assert bedtime.drug_name == "새싹캡슐" and bedtime.dose_text == "1캡슐"
        assert bedtime.condition_label == "취침 전" and bedtime.status == "pending" and bedtime.taken_at is None

    async def test_same_time_drugs_share_one_slot(self):
        await self.create([drug_line("다올정"), drug_line("햇빛정")])

        result = await self.get(TODAY)

        assert [len(s.items) for s in result.slots] == [2, 2, 2]
        assert [i.drug_name for i in result.slots[0].items] == ["다올정", "햇빛정"]

    async def test_other_users_logs_are_not_included(self):
        await self.create([drug_line("다른회원약")], user=self.other)

        result = await self.get(TODAY)

        assert result.slots == [] and result.day_summary.total_count == 0

    # ---- 지난 pending → missed ----------------------------------------------------------
    async def test_past_pending_becomes_missed_but_today_stays_pending(self):
        await self.create([drug_line("다올정")])
        yesterday = TODAY - timedelta(days=1)
        await self.set_status(yesterday, time(8, 30), IntakeStatus.TAKEN, datetime(2026, 11, 19, 8, 40, tzinfo=KST))

        past = await self.get(yesterday)
        today = await self.get(TODAY)

        assert [s.items[0].status for s in past.slots] == ["taken", "missed", "missed"]
        assert [s.items[0].status for s in today.slots] == ["pending", "pending", "pending"]
        # 조회한 날만이 아니라 오늘 이전 기록 전체가 바뀜(요일 미니 약통 개수도 맞게)
        older = await IntakeLog.filter(user_id=self.user.id, log_date=TODAY - timedelta(days=5)).values_list(
            "status", flat=True
        )
        assert set(older) == {IntakeStatus.MISSED}

    async def test_other_users_pending_is_not_touched(self):
        await self.create([drug_line("다른회원약")], user=self.other)

        await self.get(TODAY)

        statuses = await IntakeLog.filter(user_id=self.other.id).values_list("status", flat=True)
        assert set(statuses) == {IntakeStatus.PENDING}

    # ---- 날짜 범위 ----------------------------------------------------------------------
    async def test_view_range_is_today_minus_6_to_today(self):
        await self.get(TODAY - timedelta(days=6))
        with self.assertRaises(IntakeDateOutOfRangeError):
            await self.get(TODAY - timedelta(days=7))
        with self.assertRaises(IntakeDateOutOfRangeError):
            await self.get(TODAY + timedelta(days=1))

    async def test_is_editable_from_today_minus_3(self):
        assert (await self.get(TODAY)).is_editable is True
        assert (await self.get(TODAY - timedelta(days=3))).is_editable is True
        assert (await self.get(TODAY - timedelta(days=4))).is_editable is False

    async def test_today_follows_kst(self):
        # UTC로는 11/19 23:30이지만 KST로는 11/20 08:30 → 오늘은 11/20, 11/20 조회가 범위 안
        result = await self.get(TODAY, now=datetime.fromisoformat("2026-11-19T23:30:00+00:00"))
        assert result.log_date == TODAY and result.is_editable is True

    async def test_uses_default_routine_until_routine_is_saved(self):
        """명세 4-10 '기존 API에 더하는 칸': 일과 행이 없으면 true, 저장하면 false(홈도 같은 값)."""
        assert (await self.get(TODAY)).uses_default_routine is True

        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=time(8, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip

        assert (await self.get(TODAY)).uses_default_routine is False

    # ---- day_summary · flower ----------------------------------------------------------
    async def test_day_summary_counts_taken_without_as_needed(self):
        await self.create([drug_line("다올정"), as_needed_line("햇살정")])
        await self.set_status(TODAY, time(8, 30), IntakeStatus.TAKEN, NOW)

        result = await self.get(TODAY)

        assert result.day_summary.log_date == TODAY
        assert (result.day_summary.done_count, result.day_summary.total_count) == (1, 3)

    async def test_get_day_summary_skips_as_needed_logs(self):
        """PATCH /intakes·GET /home week도 쓰는 공용 함수. 필요시 체크 기록(2차)은 세지 않음."""
        await self.create([drug_line("다올정"), as_needed_line("햇살정")])
        await self.set_status(TODAY, time(8, 30), IntakeStatus.TAKEN, NOW)
        as_needed = await PrescriptionItem.get(drug_name_raw="햇살정")
        await IntakeLog.create(
            user_id=self.user.id, prescription_item_id=as_needed.id, log_date=TODAY, scheduled_time=None,
            dose_text="1정", is_as_needed=True, status=IntakeStatus.TAKEN, taken_at=NOW,
        )  # fmt: skip

        async with in_transaction() as conn:
            summary = await get_day_summary(conn, self.user.id, TODAY)
            other = await get_day_summary(conn, self.other.id, TODAY)

        assert (summary.log_date, summary.done_count, summary.total_count) == (TODAY, 1, 3)
        assert (other.done_count, other.total_count) == (0, 0)

    async def test_flower_reads_daily_flowers_row(self):
        assert (await self.get(TODAY)).flower.bloomed is False
        await DailyFlower.create(user_id=self.user.id, log_date=TODAY)
        assert (await self.get(TODAY)).flower.bloomed is True
        assert (await self.get(TODAY - timedelta(days=1))).flower.bloomed is False

    # ---- as_needed_items ---------------------------------------------------------------
    async def test_as_needed_items_listed_without_slots(self):
        await self.create([as_needed_line("햇살정")])

        result = await self.get(TODAY)

        assert result.slots == []
        [item] = result.as_needed_items
        assert item.drug_name == "햇살정" and item.dose_text == "1정"
        assert item.condition_summary == "필요시 (하루 최대 3회)"

    async def test_as_needed_items_only_within_period(self):
        await self.create([as_needed_line("끝난약", total_days=3)])  # 11/14~11/16

        assert (await self.get(date(2026, 11, 16))).as_needed_items != []
        assert (await self.get(TODAY)).as_needed_items == []

    async def test_as_needed_items_keeps_365_day_drug_on_last_day(self):
        """쿼리에서 끝난 약을 먼저 걸러도(earliest_ongoing_start) 365일째인 약은 남음."""
        await self.create([as_needed_line("긴약", total_days=365)])
        item = await PrescriptionItem.get(prescription__user_id=self.user.id)
        await PrescriptionItem.filter(id=item.id).update(start_date=TODAY - timedelta(days=364))

        assert [i.drug_name for i in (await self.get(TODAY)).as_needed_items] == ["긴약"]

    # ---- schedule_check_items ----------------------------------------------------------
    async def test_meal_unknown_item_with_conditions(self):
        created = await self.create([meal_unknown_line("물방울정")])

        result = await self.get(TODAY)

        assert result.slots == []  # 확인 필요 약은 복용 기록이 없음
        [item] = result.schedule_check_items
        assert item.prescription_id == created.prescription_id
        assert item.drug_name == "물방울정" and item.dose_text == "1정"
        assert item.condition_summary == "1일 2회 식후 30분 · 끼니 확인 필요"
        assert item.schedule_status == "needs_check" and item.reason == "meal_unknown"
        assert item.conditions is not None
        assert [(c.dose_no, c.reason, c.timing, c.offset_min) for c in item.conditions] == [
            (1, "meal_unknown", "after_meal", 30),
            (2, "meal_unknown", "after_meal", 30),
        ]
        assert [c.condition_id for c in item.conditions] == [c.condition_id for c in created.conditions_to_confirm]

    async def test_timing_unknown_wins_and_has_no_conditions(self):
        await self.create([mixed_unknown_line("구름정")])

        [item] = (await self.get(TODAY)).schedule_check_items

        assert item.reason == "timing_unknown" and item.conditions is None
        assert item.condition_summary == "복용 조건 확인 필요"
        assert "conditions" not in item.model_dump(mode="json")  # 칸 자체를 내려주지 않음(명세 예시)

    async def test_known_condition_with_needs_check_schedule_is_timing_unknown(self):
        """조건(취침 전)은 아는데 시간표가 needs_check → 4장·5장 모두 timing_unknown(5-0, dose_reason 한 곳)."""
        created = await self.create([bedtime_line("새싹캡슐")])
        await DoseSchedule.filter(id__in=await self.schedule_ids(created.prescription_id)).update(
            status=ScheduleStatus.NEEDS_CHECK, calculated_time=None
        )

        [item] = (await self.get(TODAY)).schedule_check_items
        [dose] = (await get_confirmed_prescription(created.prescription_id))["drugs"][0]["doses"]

        assert item.reason == "timing_unknown" and item.conditions is None
        assert dose["schedule_status"] == "needs_check" and dose["reason"] == "timing_unknown"

    async def test_missing_schedule_row_is_timing_unknown(self):
        """시간표 행이 없으면 시각을 알 수 없으니 확인 필요(5-0). 홈에서 약이 사라지지 않고 확인 필요로 보임."""
        created = await self.create([bedtime_line("새싹캡슐")])
        await DoseSchedule.filter(id__in=await self.schedule_ids(created.prescription_id)).delete()

        [item] = (await self.get(TODAY)).schedule_check_items
        [dose] = (await get_confirmed_prescription(created.prescription_id))["drugs"][0]["doses"]

        assert item.drug_name == "새싹캡슐" and item.reason == "timing_unknown"
        assert dose["schedule_status"] == "needs_check" and dose["reason"] == "timing_unknown"

    async def test_as_needed_is_not_schedule_check_item(self):
        """필요시 약은 시간표가 없지만 확인 필요가 아님."""
        await self.create([as_needed_line("햇살정")])

        assert (await self.get(TODAY)).schedule_check_items == []

    async def test_schedule_check_items_only_today(self):
        await self.create([meal_unknown_line("물방울정")])

        assert (await self.get(TODAY - timedelta(days=1))).schedule_check_items == []

    async def test_schedule_check_items_only_active_drugs(self):
        await self.create([meal_unknown_line("끝난약", total_days=3)])  # 11/14~11/16, 오늘은 끝남
        await self.create([meal_unknown_line("내일부터", start=TODAY + timedelta(days=1))], now=NOW)

        names = [i.drug_name for i in (await self.get(TODAY)).schedule_check_items]

        assert names == ["내일부터"]  # 복용 중 = 시작일과 상관없이 종료일이 오늘 이후(5-0)

    async def test_schedule_check_items_keeps_365_day_drug_until_last_day(self):
        """쿼리에서 끝난 약을 먼저 걸러도(earliest_ongoing_start) 365일째인 약은 남고, 다음 날 빠짐."""
        await self.create([meal_unknown_line("긴약", total_days=365)])
        item = await PrescriptionItem.get(prescription__user_id=self.user.id)

        await PrescriptionItem.filter(id=item.id).update(start_date=TODAY - timedelta(days=364))
        assert [i.drug_name for i in (await self.get(TODAY)).schedule_check_items] == ["긴약"]

        await PrescriptionItem.filter(id=item.id).update(start_date=TODAY - timedelta(days=365))
        assert (await self.get(TODAY)).schedule_check_items == []

    async def test_meal_unknown_item_keeps_meal_conditions(self):
        """meal_unknown 회차 dump에는 conditions 칸이 들어감."""
        await self.create([meal_unknown_line("물방울정")])

        [item] = (await self.get(TODAY)).schedule_check_items

        assert "conditions" in item.model_dump(mode="json")

    async def test_meal_skipped_by_today_routine(self):
        """평일엔 점심을 안 먹고 주말엔 먹는 회원: 평일 홈은 meal_skipped 회차를 보여 주고, 주말 홈은 확인할 게 없음(4-10)."""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=time(8, 0),
            lunch_time=None, dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKEND, wake_time=time(8, 0), breakfast_time=time(9, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        created = await self.create([drug_line("점심없음정")])

        weekday = await self.get(TODAY)  # 11/20 금요일
        saturday = TODAY + timedelta(days=1)
        weekend = await self.get(saturday, now=datetime(2026, 11, 21, 10, 0, tzinfo=KST))
        friday_doses = (await get_confirmed_prescription(created.prescription_id, now=NOW))["drugs"][0]["doses"]
        saturday_now = datetime(2026, 11, 21, 10, 0, tzinfo=KST)
        saturday_doses = (await get_confirmed_prescription(created.prescription_id, now=saturday_now))["drugs"][0][
            "doses"
        ]

        [item] = weekday.schedule_check_items
        assert item.reason == "meal_skipped" and item.conditions is not None
        assert [(c.dose_no, c.reason, c.timing, c.offset_min) for c in item.conditions] == [
            (2, "meal_skipped", "after_meal", 30)
        ]
        assert weekday.slots  # 아침·저녁 회차 기록은 있음
        assert weekend.schedule_check_items == []
        # 가이드용 확정 처방 조회도 오늘 일과 기준: 주말엔 weekend 행 시각(12/16 회의 안건 2-4)
        assert [d["reason"] for d in friday_doses] == [None, "meal_skipped", None]
        assert [d["dose_time"] for d in saturday_doses] == ["09:30", "13:00", "19:00"]
        assert [d["reason"] for d in saturday_doses] == [None, None, None]

    # ---- 하루 경계 (명세 4-10: 기본 일과 03:00) ---------------------------------------
    async def test_before_boundary_yesterday_is_still_today(self):
        # 11/21 02:00은 아직 11/20 하루. 11/20 pending은 missed가 되지 않고, 날짜를 안 주면 11/20
        await self.create([drug_line("다올정")])
        night = datetime(2026, 11, 21, 2, 0, tzinfo=KST)

        result = await self.get(None, now=night)

        assert result.log_date == TODAY
        assert [s.items[0].status for s in result.slots] == ["pending", "pending", "pending"]
        with self.assertRaises(IntakeDateOutOfRangeError):  # 11/21은 아직 내일
            await self.get(TODAY + timedelta(days=1), now=night)

    async def test_at_boundary_yesterday_pending_becomes_missed(self):
        await self.create([drug_line("다올정")])

        result = await self.get(TODAY, now=datetime(2026, 11, 21, 3, 0, tzinfo=KST))

        assert [s.items[0].status for s in result.slots] == ["missed", "missed", "missed"]

    async def test_after_midnight_slot_is_listed_last(self):
        # 같은 하루의 00:10 회차는 시계로는 가장 이르지만 그날 마지막 칸
        await self.create([drug_line("다올정"), bedtime_line("새싹캡슐")])
        await IntakeLog.filter(user_id=self.user.id, scheduled_time=time(23, 0)).update(scheduled_time=time(0, 10))

        result = await self.get(TODAY)

        assert [s.scheduled_time for s in result.slots] == ["08:30", "13:00", "19:00", "00:10"]

    async def test_update_before_boundary_treats_yesterday_as_today(self):
        await self.create([drug_line("다올정")])
        night = datetime(2026, 11, 21, 2, 0, tzinfo=KST)
        log = await IntakeLog.get(user_id=self.user.id, log_date=TODAY, scheduled_time=time(19, 0))
        tomorrow = await IntakeLog.get(
            user_id=self.user.id, log_date=TODAY + timedelta(days=1), scheduled_time=time(8, 30)
        )

        async with in_transaction() as conn:
            await update_intake(conn, self.user.id, log.id, "taken", now=night)
            cancelled = await update_intake(conn, self.user.id, log.id, "pending", now=night)

        assert cancelled.status == "pending"  # 아직 그날이라 missed가 아니라 pending으로 돌아감
        with self.assertRaises(IntakeFutureDateError):
            async with in_transaction() as conn:
                await update_intake(conn, self.user.id, tomorrow.id, "taken", now=night)
