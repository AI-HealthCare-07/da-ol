"""복약 통계 GET /stats/me (명세 7-D, REQ-MED-021) 테스트.

일주일(어제까지 7일, 요일·시간대) / 한 달(순응도·꽃 수·그달 안 최장 연속) / 1년(잔디·월별 순응도). 필요시 약 제외.
"""

from datetime import date, datetime, time
from typing import Any

import pytest
from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.dtos.garden import AdherenceWindow
from app.dtos.stat import TimeSlotStat
from app.main import app
from app.models.enums import DoseConditionType, IntakeStatus, MealType
from app.models.garden import DailyFlower, FlowerType
from app.models.intake import IntakeLog
from app.models.prescriptions import PrescriptionItem
from app.models.users import User
from app.services.garden_service import adherence_window, get_garden
from app.services.prescription_service import create_prescription
from app.services.stat_service import get_stats, longest_run, most_missed_slot, sum_window, time_slot
from app.tests.prescription.test_daily_intakes import as_needed_line, bedtime_line, drug_line

KST = config.TIMEZONE
# 화단 테스트와 같은 기준: 11/24 아침 등록 → 11/24 ~ 12/13 매일 기록, 12/11(금) 10:00 조회
REGISTERED = datetime(2026, 11, 24, 7, 0, tzinfo=KST)
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=KST)
START = {"start": date(2026, 11, 24), "total_days": 20}


# ---- 시간대 나누기 (DB 없음) ----
def test_time_slot_bedtime_condition():
    """취침 전 조건이면 복용 시각과 상관없이 취침 전"""
    assert time_slot(DoseConditionType.BEDTIME, None, time(22, 0)) == "bedtime"
    assert time_slot(DoseConditionType.BEDTIME, None, time(9, 0)) == "bedtime"


@pytest.mark.parametrize(
    ("meal", "expected"),
    [(MealType.BREAKFAST, "morning"), (MealType.LUNCH, "lunch"), (MealType.DINNER, "dinner")],
)
def test_time_slot_meal(meal: MealType, expected: str):
    """끼니가 있으면 복용 시각과 상관없이 그 끼니 (식후 30분이 경계를 넘어도)"""
    assert time_slot(DoseConditionType.AFTER_MEAL, meal, time(23, 0)) == expected


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        (time(3, 59), "bedtime"),
        (time(4, 0), "morning"),
        (time(10, 59), "morning"),
        (time(11, 0), "lunch"),
        (time(15, 59), "lunch"),
        (time(16, 0), "dinner"),
        (time(20, 59), "dinner"),
        (time(21, 0), "bedtime"),
    ],
)
def test_time_slot_by_scheduled_time(at: time, expected: str):
    """식간·n시간 간격·조건 없음은 복용 시각으로: 04~11 아침, 11~16 점심, 16~21 저녁, 나머지 취침 전"""
    assert time_slot(DoseConditionType.INTERVAL_HOURS, None, at) == expected
    assert time_slot(None, None, at) == expected  # dose_condition이 NULL(SET_NULL)이거나 조건 확인 필요


def test_time_slot_unknown():
    """조건도 시각도 없으면 시간대를 정할 수 없음"""
    assert time_slot(None, None, None) is None
    assert time_slot(DoseConditionType.EMPTY_STOMACH, None, None) is None


# ---- 놓치기 쉬운 시간대 (DB 없음) ----
def slots(**counts: tuple[int, int]) -> list[TimeSlotStat]:
    """slots(lunch=(5, 7)) → 시간대 4개, 넘기지 않은 시간대는 예정 0건. (복용, 예정) 순서."""
    return [
        TimeSlotStat(slot=slot, adherence=adherence_window(*counts.get(slot, (0, 0))))
        for slot in ("morning", "lunch", "dinner", "bedtime")
    ]


def test_most_missed_slot_needs_two_misses():
    """한 번 놓친 것으로 '자주'라고 하지 않음"""
    assert most_missed_slot(slots(morning=(7, 7), lunch=(6, 7))) is None
    assert most_missed_slot(slots(morning=(7, 7), lunch=(5, 7))) == "lunch"


def test_most_missed_slot_lowest_rate():
    """2회 이상 놓친 시간대 중 순응도가 가장 낮은 것 (놓친 횟수가 아니라 비율)"""
    assert most_missed_slot(slots(morning=(10, 14), lunch=(1, 3), dinner=(5, 7))) == "lunch"


def test_most_missed_slot_tie_goes_to_earlier():
    """같으면 아침 → 점심 → 저녁 → 취침 전 순서에서 앞선 것"""
    assert most_missed_slot(slots(dinner=(5, 7), bedtime=(5, 7), lunch=(7, 7))) == "dinner"


def test_most_missed_slot_none():
    """예정이 없거나 다 먹었으면 None"""
    assert most_missed_slot(slots()) is None
    assert most_missed_slot(slots(morning=(7, 7), dinner=(7, 7))) is None


# ---- 그달 안 최장 연속 (DB 없음) ----
def test_longest_run_no_flower():
    assert longest_run([]) == 0
    assert longest_run(["soil", "empty", "soil"]) == 0


def test_longest_run_breaks_only_on_soil():
    """빈 흙(예정 있었는데 꽃 없음)에서만 끊고, 빈 칸(예정 없음·오늘 미완·미래)은 건너뜀 (REQ-MED-018과 같은 기준)"""
    assert longest_run(["flower", "empty", "flower", "soil", "flower", "flower", "flower"]) == 3
    assert longest_run(["flower", "empty", "flower"]) == 2
    assert longest_run(["flower", "flower", "soil", "flower"]) == 2


# ---- 기간 합계 경계 (DB 없음, #274 리뷰) ----
def test_sum_window_bounds():
    """start·end 둘 다 포함, end가 start보다 앞이면(매월 1일·이번 달 이후 달) 예정 0건 → null"""
    counts = {date(2026, 11, 30): (1, 1), date(2026, 12, 1): (0, 1), date(2026, 12, 2): (1, 1)}
    assert sum_window(counts, date(2026, 12, 1), date(2026, 12, 2)) == AdherenceWindow(
        percent=50, taken_count=1, scheduled_count=2
    )
    assert sum_window(counts, date(2026, 11, 30), date(2026, 11, 30)).percent == 100  # 하루
    assert sum_window(counts, date(2026, 12, 1), date(2026, 11, 30)).percent is None  # end < start
    assert sum_window({}, date(2026, 12, 1), date(2026, 12, 31)).percent is None  # 기록 없음


# ---- get_stats() (DB) ----
class StatsTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-stats", nickname="통계테스터", is_profile_completed=True)
        self.other = await User.create(kakao_id="kakao-stats-other", nickname="다른회원", is_profile_completed=True)

    async def create(self, drugs: list[dict[str, Any]], *, user: User | None = None) -> None:
        async with in_transaction() as conn:
            await create_prescription(
                conn, (user or self.user).id, {"drugs": drugs},
                source="ocr", background_tasks=BackgroundTasks(), now=REGISTERED,
            )  # fmt: skip

    async def take(self, *days: date, user: User | None = None) -> None:
        await IntakeLog.filter(user_id=(user or self.user).id, log_date__in=list(days)).update(
            status=IntakeStatus.TAKEN
        )

    async def stats(self, period: str, now: datetime = NOW, *, user: User | None = None):
        async with in_transaction() as conn:
            return await get_stats(conn, (user or self.user).id, period, now=now)

    # ---- 일주일 ----
    async def test_week_days_and_total(self):
        await self.create([bedtime_line("다올캡슐", **START)])
        await self.take(*[date(2026, 12, d) for d in range(4, 10)], date(2026, 12, 11))  # 12/10 pending, 오늘은 셈 밖
        result = await self.stats("week")

        assert (result.period, result.today, result.month, result.year) == ("week", date(2026, 12, 11), None, None)
        week = result.week
        assert (week.start, week.end) == (date(2026, 12, 4), date(2026, 12, 10))
        assert week.adherence == AdherenceWindow(percent=86, taken_count=6, scheduled_count=7)
        assert [d.date for d in week.days] == [date(2026, 12, d) for d in range(4, 11)]
        assert [d.weekday for d in week.days] == ["fri", "sat", "sun", "mon", "tue", "wed", "thu"]
        assert week.days[-1].adherence == AdherenceWindow(percent=0, taken_count=0, scheduled_count=1)
        async with in_transaction() as conn:
            garden = await get_garden(conn, self.user.id, joined_at=self.user.created_at, now=NOW)
        assert week.adherence == garden.adherence.last_7_days  # 내 화단 '최근 7일'과 같은 숫자

    async def test_week_follows_routine_today(self):
        """일과가 없으면 01:30은 아직 12/10. 일주일도 하루 앞당겨지고 내 화단 '최근 7일'과 같음"""
        at = datetime(2026, 12, 11, 1, 30, tzinfo=KST)
        await self.create([bedtime_line("다올캡슐", **START)])
        await self.take(*[date(2026, 12, d) for d in range(3, 10)])  # 12/10은 pending(오늘)
        result = await self.stats("week", at)
        assert result.today == date(2026, 12, 10)
        assert (result.week.start, result.week.end) == (date(2026, 12, 3), date(2026, 12, 9))
        assert result.week.adherence == AdherenceWindow(percent=100, taken_count=7, scheduled_count=7)
        async with in_transaction() as conn:
            garden = await get_garden(conn, self.user.id, joined_at=self.user.created_at, now=at)
        assert result.week.adherence == garden.adherence.last_7_days

    async def test_year_follows_routine_today(self):
        """1/1 01:30은 아직 12/31이라 1년 탭은 2026년"""
        result = await self.stats("year", datetime(2027, 1, 1, 1, 30, tzinfo=KST))
        assert (result.today, result.year.year) == (date(2026, 12, 31), 2026)

    async def test_week_crosses_month(self):
        """12/3 조회 → 11/26 ~ 12/2. 지난달 날짜도 같은 일주일로 셈 (#274 리뷰)"""
        await self.create([bedtime_line("다올캡슐", **START)])
        await self.take(*[date(2026, 11, d) for d in range(26, 31)])  # 12/1·12/2는 pending
        week = (await self.stats("week", datetime(2026, 12, 3, 10, 0, tzinfo=KST))).week
        assert (week.start, week.end) == (date(2026, 11, 26), date(2026, 12, 2))
        assert week.adherence == AdherenceWindow(percent=71, taken_count=5, scheduled_count=7)
        assert [d.weekday for d in week.days] == ["thu", "fri", "sat", "sun", "mon", "tue", "wed"]

    async def test_week_time_slots(self):
        await self.create([drug_line("다올정", **START), as_needed_line("햇살정", **START)])
        await self.take(*[date(2026, 12, d) for d in range(4, 11)])
        lunch_missed = await IntakeLog.filter(
            user_id=self.user.id,
            log_date__in=[date(2026, 12, 8), date(2026, 12, 9)],
            dose_condition__meal=MealType.LUNCH,
        ).values_list("id", flat=True)
        await IntakeLog.filter(id__in=list(lunch_missed)).update(status=IntakeStatus.PENDING)
        as_needed = await PrescriptionItem.get(drug_name_raw="햇살정")
        await IntakeLog.create(
            user_id=self.user.id,
            prescription_item_id=as_needed.id,
            log_date=date(2026, 12, 9),
            scheduled_time=time(12, 0),
            dose_text="1정",
            is_as_needed=True,
            status=IntakeStatus.TAKEN,
        )  # fmt: skip  필요시 약 기록은 어느 셈에도 들어가지 않음

        week = (await self.stats("week")).week
        slots = {s.slot: s.adherence for s in week.time_slots}
        assert [s.slot for s in week.time_slots] == ["morning", "lunch", "dinner", "bedtime"]
        assert slots["lunch"] == AdherenceWindow(percent=71, taken_count=5, scheduled_count=7)
        assert slots["morning"] == slots["dinner"] == AdherenceWindow(percent=100, taken_count=7, scheduled_count=7)
        assert slots["bedtime"] == AdherenceWindow(percent=None, taken_count=0, scheduled_count=0)
        assert week.most_missed_slot == "lunch"
        assert week.adherence == AdherenceWindow(percent=90, taken_count=19, scheduled_count=21)
        assert week.days[5].adherence == AdherenceWindow(percent=67, taken_count=2, scheduled_count=3)  # 12/9

    # ---- 한 달 ----
    async def test_representative_flower(self):
        for period in ("month", "year"):
            assert getattr(await self.stats(period), period).representative_flower_code == "daisy"

        async def bloom(day: int, code: str, price: int):
            flower = await FlowerType.create(code=code, name=code, image_path="", price_points=price)
            await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 12, day), flower_type=flower)

        await bloom(1, "sunflower", 200)
        await bloom(2, "tulip", 100)
        assert (await self.stats("month")).month.representative_flower_code == "sunflower"
        await bloom(11, "poinsettia", 200)
        assert (await self.stats("month")).month.representative_flower_code == "poinsettia"
        for day in (1, 2):
            await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 11, day))
        assert (await self.stats("year")).year.representative_flower_code == "daisy"
        assert (await self.stats("month")).month.representative_flower_code == "poinsettia"

    async def test_month(self):
        await self.create([bedtime_line("다올캡슐", **START)])
        bloomed = [date(2026, 12, d) for d in (2, 3, 5, 6, 7)]  # 12/1·4·8·9·10은 예정 있고 꽃 없음 → 빈 흙
        await self.take(*bloomed, date(2026, 12, 11))
        for d in bloomed:
            await DailyFlower.create(user_id=self.user.id, log_date=d)

        result = await self.stats("month")
        assert (result.week, result.year) == (None, None)
        month = result.month
        assert month.month == "2026-12"
        assert month.adherence == AdherenceWindow(percent=50, taken_count=5, scheduled_count=10)  # 오늘 기록 제외
        assert (month.flower_count, month.longest_flower_run) == (5, 3)

        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 12, 11))  # 오늘 핀 꽃은 셈
        month = (await self.stats("month")).month
        assert (month.flower_count, month.longest_flower_run) == (6, 3)

    async def test_month_first_day(self):
        """1일엔 어제까지 기록이 이번 달에 없음 → 기록이 없어요. 지난달 꽃은 세지 않음"""
        await self.create([bedtime_line("다올캡슐", **START)])
        await self.take(date(2026, 11, 30))
        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 11, 30))
        month = (await self.stats("month", datetime(2026, 12, 1, 10, 0, tzinfo=KST))).month
        assert month.adherence.percent is None
        assert (month.flower_count, month.longest_flower_run) == (0, 0)

    # ---- 1년 ----
    async def test_year_days(self):
        await self.create([bedtime_line("다올캡슐", **START)])
        await self.take(date(2026, 12, 2))
        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 12, 2))

        result = await self.stats("year")
        assert (result.week, result.month) == (None, None)
        year = result.year
        assert year.year == 2026
        assert len(year.days) == 365
        assert (year.days[0].date, year.days[-1].date) == (date(2026, 1, 1), date(2026, 12, 31))
        state = {d.date: d.state for d in year.days}
        assert state[date(2026, 12, 2)] == "flower"
        assert state[date(2026, 11, 24)] == state[date(2026, 12, 10)] == "soil"
        assert state[date(2026, 11, 23)] == state[date(2026, 12, 11)] == state[date(2026, 12, 12)] == "empty"

        leap = (await self.stats("year", datetime(2028, 3, 1, 10, 0, tzinfo=KST))).year
        assert (leap.year, len(leap.days)) == (2028, 366)

    async def test_year_months(self):
        await self.create([bedtime_line("다올캡슐", **START)])
        await self.take(*[date(2026, 11, d) for d in range(24, 31)], *[date(2026, 12, d) for d in range(1, 6)])

        months = (await self.stats("year")).year.months
        assert [m.month for m in months] == [f"2026-{m:02d}" for m in range(1, 13)]
        assert months[10].adherence == AdherenceWindow(percent=100, taken_count=7, scheduled_count=7)
        assert months[11].adherence == AdherenceWindow(percent=50, taken_count=5, scheduled_count=10)  # 12/1 ~ 어제
        assert all(m.adherence.percent is None for m in months[:10])

    async def test_year_months_future_is_null(self):
        """이번 달 이후는 미리 만들어진 기록이 있어도 null, 이번 달은 어제까지만"""
        await self.create([bedtime_line("다올캡슐", **START)])
        await self.take(date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 26))
        months = (await self.stats("year", datetime(2026, 11, 26, 10, 0, tzinfo=KST))).year.months
        assert months[10].adherence == AdherenceWindow(percent=100, taken_count=2, scheduled_count=2)
        assert months[11].adherence.percent is None

        new_year = (await self.stats("year", datetime(2027, 1, 1, 10, 0, tzinfo=KST))).year
        assert (new_year.year, len(new_year.days)) == (2027, 365)
        assert all(m.adherence.percent is None for m in new_year.months)

    # ---- 예외 회원 ----
    async def test_no_schedule_user(self):
        """가입 직후(기록 없음)·필요시 약만: 세 기간 모두 오류 없이 null·0"""
        await self.create([as_needed_line("햇살정", **START)])
        week = (await self.stats("week")).week
        assert week.adherence.percent is None
        assert all(s.adherence.percent is None for s in week.time_slots)
        assert week.most_missed_slot is None
        month = (await self.stats("month")).month
        assert (month.adherence.percent, month.flower_count, month.longest_flower_run) == (None, 0, 0)
        year = (await self.stats("year")).year
        assert {d.state for d in year.days} == {"empty"}

    async def test_other_user_excluded(self):
        await self.create([bedtime_line("다올캡슐", **START)])
        await self.create([bedtime_line("다올캡슐", **START)], user=self.other)
        await self.take(*[date(2026, 12, d) for d in range(1, 11)], user=self.other)
        await DailyFlower.create(user_id=self.other.id, log_date=date(2026, 12, 9))
        assert (await self.stats("week")).week.adherence.taken_count == 0
        month = (await self.stats("month")).month
        assert (month.adherence.scheduled_count, month.flower_count) == (10, 0)

    # ---- API ----
    async def get(self, query: str, user: User | None = None, *, token: bool = True):
        headers = {"Authorization": f"Bearer {AccessToken.for_user(user or self.user)}"} if token else {}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(f"/api/v1/stats/me{query}", headers=headers)

    async def test_api_shape(self):
        await self.create([bedtime_line("다올캡슐", **START)])
        keys = {
            "week": {"start", "end", "adherence", "days", "time_slots", "most_missed_slot"},
            "month": {"month", "adherence", "flower_count", "longest_flower_run", "representative_flower_code"},
            "year": {"year", "days", "months", "representative_flower_code"},
        }
        for period, fields in keys.items():
            response = await self.get(f"?period={period}")
            assert response.status_code == status.HTTP_200_OK
            body = response.json()
            assert set(body) == {"period", "today", "week", "month", "year"}
            assert body["period"] == period
            assert set(body[period]) == fields
            assert [body[p] for p in keys if p != period] == [None, None]

    async def test_api_invalid_period(self):
        for query in ("", "?period=day"):
            response = await self.get(query)
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            body = response.json()
            assert body["code"] == "VALIDATION_ERROR"
            assert set(body["fields"]) == {"period"}

    async def test_api_profile_required(self):
        newbie = await User.create(kakao_id="kakao-stats-new", nickname="새회원")
        response = await self.get("?period=week", newbie)
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "PROFILE_REQUIRED"

    async def test_api_requires_login(self):
        response = await self.get("?period=week", token=False)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
