"""GET /home?date= (명세 5장) 테스트.

처방은 test_daily_intakes.py와 같은 도우미로 create_prescription()을 불러 실제와 같이 만듭니다.
기본 일과 시각: 아침 식후 08:30 · 점심 식후 13:00 · 저녁 식후 19:00 · 취침 전 23:00.
"""

from datetime import date, datetime, time, timedelta
from typing import Any
from unittest.mock import patch

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.dtos.intake import IntakeItem, IntakeSlot
from app.main import app
from app.models.enums import DayType, GuideStatus, GuideType, IntakeStatus
from app.models.garden import DailyFlower, FlowerType, GardenProfile
from app.models.guides import Guide
from app.models.intake import IntakeLog
from app.models.prescriptions import PrescriptionItem
from app.models.users import DailyRoutine, User
from app.services.home_service import get_home, group_slots, slot_label, slot_status
from app.services.prescription_service import create_prescription
from app.tests.prescription.test_daily_intakes import (
    NOW,
    REGISTERED,
    TODAY,
    as_needed_line,
    bedtime_line,
    drug_line,
)

KST = config.TIMEZONE


# ---- 칸 이름·상태 (DB 없음) ----
def test_slot_label():
    assert slot_label(["breakfast:after_meal", "breakfast:after_meal"]) == "아침 식후"
    assert slot_label(["dinner:before_meal"]) == "저녁 식전"
    assert slot_label(["bedtime"]) == "취침 전"
    assert slot_label(["breakfast:after_meal", "bedtime"]) is None  # 섞이면 시각만
    assert slot_label(["dinner:after_meal", None]) is None  # 모르는 회차가 있으면
    assert slot_label([]) is None


def _item(intake_id: int) -> IntakeItem:
    return IntakeItem(
        intake_id=intake_id, prescription_id=1, prescription_item_id=intake_id, drug_name=f"약{intake_id}",
        dose_text="1정", condition_label="", status="pending", taken_at=None, schedule_id=None, is_adjusted=False,
    )  # fmt: skip


def _groups(slots: dict[str, list[int]], kinds: dict[int, str | None]) -> list[tuple[str, str, list[int]]]:
    result = group_slots(
        [IntakeSlot(scheduled_time=t, items=[_item(i) for i in ids]) for t, ids in slots.items()], kinds
    )
    return [(g.first, g.last, [i.intake_id for i in g.items]) for g in result]


def test_group_slots_merges_same_meal_timing_within_30_minutes():
    """시드 계정 아침처럼 07:30 식전 / 08:00 식후 / 08:30 식후 30분 → 식전 한 칸, 식후 한 칸 (REQ-MED-009)"""
    kinds = {1: "breakfast:before_meal", 2: "breakfast:after_meal", 3: "breakfast:after_meal", 4: "dinner:after_meal"}
    assert _groups({"07:30": [1], "08:00": [2], "08:30": [3], "19:00": [4]}, kinds) == [
        ("07:30", "07:30", [1]),  # 식전은 30분 안이어도 식후와 묶지 않음
        ("08:00", "08:30", [2, 3]),
        ("19:00", "19:00", [4]),
    ]


def test_group_slots_splits_over_30_minutes_and_unknown():
    kinds = {1: "breakfast:after_meal", 2: "breakfast:after_meal", 3: None, 4: None}
    assert _groups({"08:00": [1], "10:00": [2], "12:00": [3], "12:30": [4]}, kinds) == [
        ("08:00", "08:00", [1]),
        ("10:00", "10:00", [2]),  # 식후 2시간은 따로
        ("12:00", "12:00", [3]),  # 조건을 모르는 회차는 묶지 않음
        ("12:30", "12:30", [4]),
    ]


def test_group_slots_same_time_different_timing_stay_apart():
    kinds = {1: "breakfast:before_meal", 2: "breakfast:after_meal"}
    assert _groups({"08:00": [1, 2]}, kinds) == [("08:00", "08:00", [1]), ("08:00", "08:00", [2])]


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=KST)


def test_slot_status():
    now = _at(20, 10)
    assert slot_status(["taken", "taken"], _at(20, 8, 30), is_today=True, now=now) == "done"
    assert slot_status(["taken", "pending"], _at(20, 13), is_today=True, now=now) == "due"
    assert slot_status(["pending"], _at(20, 8, 30), is_today=True, now=now) == "late"  # 오늘 시각 지남
    assert slot_status(["pending"], _at(19, 23), is_today=False, now=now) == "late"  # 지난 날짜
    assert slot_status(["missed"], _at(19, 23), is_today=False, now=now) == "late"


def test_slot_status_compares_dose_datetime_after_midnight():
    """취침이 자정을 넘는 회원: 23:00에 본 01:00 칸은 아직 전(due). 글자 비교면 late가 됨(#304 설아 리뷰 4)"""
    assert slot_status(["pending"], _at(21, 1), is_today=True, now=_at(20, 23)) == "due"


def test_group_slots_keeps_dose_order_after_midnight():
    """get_daily_intakes()가 복용 일시 순으로 준 칸 순서를 그대로 둠. 01:00은 그날의 마지막 칸(#304 설아 리뷰 4)"""
    kinds: dict[int, str | None] = {1: None, 2: None}
    assert _groups({"23:00": [1], "01:00": [2]}, kinds) == [("23:00", "23:00", [1]), ("01:00", "01:00", [2])]


def test_group_slots_merges_within_30_minutes_across_midnight():
    kinds: dict[int, str | None] = {1: "dinner:after_meal", 2: "dinner:after_meal"}
    assert _groups({"23:50": [1], "00:10": [2]}, kinds) == [("23:50", "00:10", [1, 2])]


class HomeTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-home", nickname="홈테스터", is_profile_completed=True)

    async def create(self, drugs: list[dict[str, Any]], **kw: Any):
        async with in_transaction() as conn:
            return await create_prescription(
                conn, self.user.id, {"drugs": drugs, **kw},
                source="ocr", background_tasks=BackgroundTasks(), now=REGISTERED,
            )  # fmt: skip

    async def home(self, log_date: date | None = TODAY, *, now: datetime = NOW):
        async with in_transaction() as conn:
            return await get_home(conn, self.user.id, log_date, now=now)

    async def take(self, log_date: date, at: time):
        await IntakeLog.filter(user_id=self.user.id, log_date=log_date, scheduled_time=at).update(
            status=IntakeStatus.TAKEN, taken_at=datetime.combine(log_date, at, tzinfo=KST)
        )

    # ---- 오늘 ----
    async def test_today_slots_and_next_dose(self):
        await self.create([drug_line("다올정 10mg"), bedtime_line("새싹캡슐")])
        await self.take(TODAY, time(8, 30))

        result = await self.home()  # 11/20 10:00

        assert result.date == TODAY
        assert result.is_today is True
        assert [(s.scheduled_time, s.slot_label, s.slot_status) for s in result.slots] == [
            ("08:30", "아침 식후", "done"),
            ("13:00", "점심 식후", "due"),
            ("19:00", "저녁 식후", "due"),
            ("23:00", "취침 전", "due"),
        ]
        assert result.next_dose is not None
        assert (result.next_dose.scheduled_time, result.next_dose.slot_label) == ("13:00", "점심 식후")
        assert (result.day_summary.done_count, result.day_summary.total_count) == (1, 4)
        # 4장 IntakeSlot 칸은 그대로
        assert result.slots[0].items[0].drug_name == "다올정 10mg"

    async def test_late_slot_and_next_dose_skips_it(self):
        await self.create([drug_line("다올정 10mg")])

        result = await self.home(now=datetime(2026, 11, 20, 14, 0, tzinfo=KST))

        assert [s.slot_status for s in result.slots] == ["late", "late", "due"]  # 08:30·13:00 지남
        assert result.next_dose is not None and result.next_dose.scheduled_time == "19:00"

    async def test_bedtime_after_midnight_is_due_and_next_dose(self):
        """01:00에 자는 회원이 23:00에 홈을 보면 01:00 취침 전 칸이 다음 복용(#304 설아 리뷰 4)"""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(9, 0), breakfast_time=time(10, 0),
            lunch_time=time(13, 0), dinner_time=time(19, 0), sleep_time=time(1, 0),
        )  # fmt: skip
        await self.create([bedtime_line("새싹캡슐")])

        result = await self.home(now=datetime(2026, 11, 20, 23, 0, tzinfo=KST))

        [slot] = result.slots
        assert slot.slot_status == "due"
        assert result.next_dose is not None and result.next_dose.scheduled_time == slot.scheduled_time

    async def test_no_next_dose_when_all_done(self):
        await self.create([drug_line("다올정 10mg", times_per_day=1, dosage={
            "parsed_by": "rule", "as_needed": False,
            "doses": [{"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}],
            "cycle": {"type": "daily", "start_date": "2026-11-14"},
        })])  # fmt: skip
        await self.take(TODAY, time(8, 30))

        result = await self.home(now=datetime(2026, 11, 20, 7, 0, tzinfo=KST))

        assert result.slots[0].slot_status == "done"
        assert result.next_dose is None

    # ---- 하루 경계 (명세 4-10: 기본 일과 03:00, routine_today()) ----
    async def test_before_boundary_home_is_still_yesterday(self):
        """11/22(일) 02:00은 아직 11/21(토) 하루. 날짜를 안 주면 11/21, 오늘이고, 요일 약통도 11/21이 든 주."""
        await self.create([drug_line("다올정 10mg")])  # 11/14 ~ 11/23

        result = await self.home(None, now=datetime(2026, 11, 22, 2, 0, tzinfo=KST))

        assert result.date == date(2026, 11, 21)
        assert result.is_today is True
        assert result.week[0].date == date(2026, 11, 15)  # 11/22로 보면 11/22부터 시작하는 주가 됨

    async def test_before_boundary_yesterday_date_is_today(self):
        await self.create([drug_line("다올정 10mg")])

        result = await self.home(date(2026, 11, 21), now=datetime(2026, 11, 22, 2, 0, tzinfo=KST))

        assert result.is_today is True

    async def test_weekday_after_late_weekend_starts_between_bedtime_and_wake(self):
        """일 03:00에 자고 월 06:00에 일어나면 일→월 경계는 04:30. 월 06:40 홈은 월요일 아침 칸(#304 설아 리뷰)"""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(6, 0), breakfast_time=time(6, 30),
            lunch_time=time(12, 0), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKEND, wake_time=time(11, 0), breakfast_time=time(11, 30),
            lunch_time=time(13, 0), dinner_time=time(19, 0), sleep_time=time(3, 0),
        )  # fmt: skip
        await self.create([drug_line("다올정 10mg")])  # 11/14 ~ 11/23

        monday = date(2026, 11, 23)
        result = await self.home(None, now=datetime(2026, 11, 23, 6, 40, tzinfo=KST))

        assert result.date == monday  # 주말 경계(월 07:00)로 보면 아직 일요일
        assert result.slots[0].slot_label == "아침 식후"

    async def test_late_weekend_bedtime_dose_is_not_missed_before_its_time(self):
        """일 취침 06:00이 월 기상 05:30보다 늦으면 경계는 취침 06:00. 월 05:45에도 일요일 취침 회차(월 06:00)는 아직 복용 전(#335 설아 리뷰)"""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(5, 30), breakfast_time=time(6, 0),
            lunch_time=time(12, 0), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKEND, wake_time=time(12, 0), breakfast_time=None,
            lunch_time=time(13, 0), dinner_time=time(19, 0), sleep_time=time(6, 0),
        )  # fmt: skip
        await self.create([bedtime_line("새싹캡슐")])  # 11/14 ~ 11/23

        sunday = date(2026, 11, 22)
        result = await self.home(None, now=datetime(2026, 11, 23, 5, 45, tzinfo=KST))

        assert result.date == sunday  # 기상(05:30)을 경계로 보면 월요일이 되어 일요일 회차가 missed
        [slot] = result.slots
        assert (slot.scheduled_time, slot.slot_status) == ("06:00", "due")
        log = await IntakeLog.get(user_id=self.user.id, log_date=sunday)
        assert log.status == IntakeStatus.PENDING

    # ---- 지난 날짜 ----
    async def test_past_day(self):
        await self.create([drug_line("다올정 10mg")])
        yesterday = TODAY - timedelta(days=1)
        await self.take(yesterday, time(8, 30))

        result = await self.home(yesterday)

        assert result.is_today is False
        assert result.next_dose is None
        assert [s.slot_status for s in result.slots] == ["done", "late", "late"]
        assert result.schedule_check_items == []

    # ---- 요일 미니 약통 ----
    async def test_week(self):
        await self.create([drug_line("다올정 10mg"), as_needed_line("햇살정")])  # 11/14부터 하루 3칸, 필요시 약은 안 셈
        await self.take(TODAY, time(8, 30))
        await self.take(TODAY - timedelta(days=1), time(8, 30))
        await self.take(TODAY - timedelta(days=1), time(13, 0))
        await self.take(TODAY - timedelta(days=1), time(19, 0))
        await DailyFlower.create(user=self.user, log_date=TODAY - timedelta(days=1))

        result = await self.home(TODAY - timedelta(days=3))  # 선택한 날짜와 상관없이 오늘이 든 주

        # 11/20(금)이 든 주의 일~토
        assert [w.date for w in result.week] == [date(2026, 11, 15) + timedelta(days=i) for i in range(7)]
        assert [(w.done_count, w.total_count, w.bloomed) for w in result.week[-3:]] == [
            (3, 3, True),
            (1, 3, False),
            (0, 3, False),
        ]  # 목, 금(오늘), 토(오늘 이후: 미리 만든 기록 수만 셈)
        assert all(w.total_count == 3 for w in result.week)

    async def test_week_starts_on_sunday(self):
        await self.create([drug_line("다올정 10mg")])  # 11/14 ~ 11/23
        sunday = date(2026, 11, 22)

        result = await self.home(sunday, now=datetime(2026, 11, 22, 10, 0, tzinfo=KST))

        # 일요일이면 오늘 ~ 토요일
        assert [w.date for w in result.week] == [sunday + timedelta(days=i) for i in range(7)]
        assert [w.total_count for w in result.week] == [3, 3, 0, 0, 0, 0, 0]  # 처방 끝(11/23) 뒤는 0

    async def test_week_matches_day_summary(self):
        await self.create([drug_line("다올정 10mg")])
        await self.take(TODAY, time(8, 30))

        result = await self.home()

        today_week = next(w for w in result.week if w.date == TODAY)
        assert (today_week.done_count, today_week.total_count) == (
            result.day_summary.done_count,
            result.day_summary.total_count,
        )

    # ---- 빈 상태 ----
    async def test_empty_state(self):
        result = await self.home()

        assert result.has_active_prescription is False
        assert result.slots == []
        assert result.next_dose is None
        assert all(w.total_count == 0 for w in result.week)

    async def test_active_prescription(self):
        await self.create([drug_line("다올정 10mg")])  # 11/14 ~ 11/23

        assert (await self.home()).has_active_prescription is True
        ended = await self.home(now=datetime(2026, 11, 24, 10, 0, tzinfo=KST), log_date=date(2026, 11, 24))
        assert ended.has_active_prescription is False

    async def test_active_prescription_365_day_drug_until_last_day(self):
        """쿼리에서 끝난 약을 먼저 걸러도(earliest_ongoing_start) 365일째까지 복용 중."""
        await self.create([drug_line("긴약", total_days=365)])
        item = await PrescriptionItem.get(prescription__user_id=self.user.id)

        await PrescriptionItem.filter(id=item.id).update(start_date=TODAY - timedelta(days=364))
        assert (await self.home()).has_active_prescription is True

        await PrescriptionItem.filter(id=item.id).update(start_date=TODAY - timedelta(days=365))
        assert (await self.home()).has_active_prescription is False

    # ---- 가이드 안내 ----
    async def test_generating_guides(self):
        created = await self.create([drug_line("다올정 10mg")], hospital_name="다올내과의원")

        result = await self.home()

        # 처방 저장 때 복약·생활습관 가이드 두 행이 generating으로 생기지만 처방은 한 번만
        assert [(g.prescription_id, g.hospital_name) for g in result.generating_guides] == [
            (created.prescription_id, "다올내과의원")
        ]

    async def test_generating_guides_skips_completed_and_stuck(self):
        created = await self.create([drug_line("다올정 10mg")])
        await Guide.filter(prescription_id=created.prescription_id).update(status=GuideStatus.COMPLETED)
        assert (await self.home()).generating_guides == []

        # 만드는 중인데 5분 넘게 안 바뀜 → 7-1처럼 실패로 보고 안내에서 뺌
        await Guide.filter(prescription_id=created.prescription_id).update(
            status=GuideStatus.GENERATING, updated_at=NOW - timedelta(seconds=301)
        )
        assert (await self.home()).generating_guides == []

    async def test_generating_guides_keeps_prescription_if_one_guide_is_fresh(self):
        created = await self.create([drug_line("다올정 10mg")])
        # 복약 가이드만 31초 전으로 (생활습관 가이드는 방금 만든 그대로)
        await Guide.filter(prescription_id=created.prescription_id, guide_type=GuideType.MEDICATION).update(
            updated_at=NOW - timedelta(seconds=301)
        )

        result = await self.home()

        assert [g.prescription_id for g in result.generating_guides] == [created.prescription_id]

    # ---- API ----
    async def get(self, params: dict[str, str]):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get("/api/v1/home", params=params, headers={"Authorization": f"Bearer {token}"})

    async def test_api_shape(self):
        response = await self.get({})

        assert response.status_code == status.HTTP_200_OK
        assert set(response.json()) == {
            "date", "is_today", "is_editable", "uses_default_routine", "has_active_prescription", "week",
            "day_summary", "flower", "point_balance", "next_dose", "slots", "as_needed_items",
            "schedule_check_items", "generating_guides",
        }  # fmt: skip
        assert len(response.json()["week"]) == 7
        assert set(response.json()["flower"]) == {"bloomed", "flower_code"}

    async def test_point_balance_and_flower_code(self):
        """홈 헤더 포인트(잔액)와 그날 핀 꽃 종류 (명세 5장 2차, MED-022·023)."""
        tulip = await FlowerType.create(code="tulip", name="튤립", image_path="/flowers/tulip.svg", price_points=100)
        await self.create([drug_line("다올정 10mg")])

        empty = await self.home()
        assert (empty.point_balance, empty.flower.bloomed, empty.flower.flower_code) == (0, False, None)

        await GardenProfile.create(user_id=self.user.id, point_balance=35)
        await DailyFlower.create(user_id=self.user.id, log_date=TODAY, flower_type_id=tulip.id)
        result = await self.home()
        assert (result.point_balance, result.flower.bloomed, result.flower.flower_code) == (35, True, "tulip")

    async def test_api_without_date_before_boundary(self):
        """11/22(일) 02:00에 date 없이 부르면 422가 아니라 11/21(토) 홈(명세 4-10, 설아 디코 답 [1])."""
        await self.create([drug_line("다올정 10mg")])

        class AtTwoAm(datetime):
            @classmethod
            def now(cls, tz=None):  # type: ignore[override]
                return datetime(2026, 11, 22, 2, 0, tzinfo=KST).astimezone(tz)

        with patch("app.services.home_service.datetime", AtTwoAm):
            response = await self.get({})

        assert response.status_code == status.HTTP_200_OK
        assert (response.json()["date"], response.json()["is_today"]) == ("2026-11-21", True)

    async def test_api_out_of_range_is_422(self):
        response = await self.get({"date": "2000-01-01"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["fields"] == {"date": "오늘부터 6일 전까지만 볼 수 있어요"}
