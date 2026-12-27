"""내 화단 GET /gardens/me (명세 7-A, REQ-MED-006·018·020) 테스트.

날짜 칸: 꽃(flower) / 빈 흙(soil) / 빈 칸(empty). 순응도: 어제까지 7일·30일, 필요시 약 제외.
연속 기록(streak)·최장 연속 기록(longest_streak): 예정 없는 날·쉼표 건너뛰기, 취소·중간 날짜 변경 시 재계산.
화단 앨범(MED-020): month로 가입한 달 ~ 이번 달을 고름.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

import pytest
from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.dtos.garden import AdherenceWindow
from app.main import app
from app.models.enums import DayType, IntakeStatus
from app.models.garden import DailyFlower, FlowerType, GardenProfile
from app.models.intake import IntakeLog
from app.models.users import DailyRoutine, User
from app.services import intake_service
from app.services.garden_service import (
    GardenMonthOutOfRangeError,
    adherence_window,
    calculate_longest_streak,
    calculate_streak,
    day_state,
    get_garden,
    month_days,
)
from app.services.prescription_edit_service import delete_prescription
from app.services.prescription_service import create_prescription
from app.tests.prescription.test_daily_intakes import as_needed_line, bedtime_line

KST = config.TIMEZONE


# ---- 날짜 칸·순응도 계산 (DB 없음) ----
def test_month_days():
    assert len(month_days(date(2027, 2, 10))) == 28
    assert len(month_days(date(2028, 2, 10))) == 29  # 윤년
    days = month_days(date(2026, 12, 11))
    assert (days[0], days[-1], len(days)) == (date(2026, 12, 1), date(2026, 12, 31), 31)


def test_day_state():
    today = date(2026, 12, 11)
    past = date(2026, 12, 10)
    assert day_state(past, today, bloomed=True, has_scheduled=True) == "flower"
    assert day_state(past, today, bloomed=False, has_scheduled=True) == "soil"
    assert day_state(past, today, bloomed=False, has_scheduled=False) == "empty"  # 기록 없음·필요시 약만
    assert day_state(today, today, bloomed=True, has_scheduled=True) == "flower"
    assert day_state(today, today, bloomed=False, has_scheduled=True) == "empty"  # 오늘은 아직 안 끝남
    assert day_state(date(2026, 12, 12), today, bloomed=False, has_scheduled=True) == "empty"


def test_adherence_window():
    assert adherence_window(12, 14) == AdherenceWindow(percent=86, taken_count=12, scheduled_count=14)
    assert adherence_window(1, 8).percent == 13  # 12.5 → 13 (0.5 올림)
    assert adherence_window(0, 3).percent == 0
    assert adherence_window(0, 0) == AdherenceWindow(percent=None, taken_count=0, scheduled_count=0)


def test_adherence_window_not_100_when_missed():
    """한 번이라도 놓쳤으면 반올림으로 100%가 되지 않음 (99.5% 이상이어도 99)"""
    assert adherence_window(209, 210).percent == 99
    assert adherence_window(210, 210).percent == 100


def test_calculate_streak():
    today = date(2026, 12, 11)
    assert calculate_streak(today, {}) == 0
    assert calculate_streak(today, {today: (1, 1)}) == 1  # 오늘만 다 먹음
    assert calculate_streak(today, {date(2026, 12, 9): (1, 1), date(2026, 12, 10): (1, 1), today: (0, 1)}) == 2
    assert calculate_streak(today, {date(2026, 12, 9): (1, 1), date(2026, 12, 10): (1, 1), today: (1, 1)}) == 3
    assert calculate_streak(today, {date(2026, 12, 9): (1, 1), date(2026, 12, 10): (0, 1), today: (0, 1)}) == 0
    assert calculate_streak(today, {date(2026, 12, 9): (1, 1), date(2026, 12, 10): (0, 1), today: (1, 1)}) == 1
    assert calculate_streak(today, {date(2026, 12, 9): (2, 2), date(2026, 12, 10): (1, 2)}) == 0
    # 예정 없는 날(건너뜀, 일수 미포함)
    assert calculate_streak(today, {date(2026, 12, 8): (1, 1), date(2026, 12, 10): (1, 1), today: (0, 1)}) == 2
    assert (
        calculate_streak(
            today,
            {date(2026, 12, 8): (1, 1), date(2026, 12, 9): (0, 0), date(2026, 12, 10): (1, 1)},
        )
        == 2
    )
    # 쉼표 날(is_rest_day=True): 놓쳐도 끊기지 않고, 다 먹어도 1일로 세지 않음
    rest = {date(2026, 12, 10)}
    assert (
        calculate_streak(
            today,
            {date(2026, 12, 8): (1, 1), date(2026, 12, 9): (1, 1), date(2026, 12, 10): (0, 1)},
            rest_days=rest,
        )
        == 2
    )
    assert calculate_streak(today, {date(2026, 12, 9): (1, 1), date(2026, 12, 10): (1, 1)}, rest_days=rest) == 1
    assert calculate_streak(today, {date(2026, 12, 10): (1, 1), today: (1, 1)}, rest_days={today}) == 1


def test_calculate_longest_streak():
    today = date(2026, 12, 11)
    assert calculate_longest_streak(today, {}) == 0
    assert calculate_longest_streak(today, {today: (1, 1)}) == 1
    # 예전 연속(3일)이 현재 연속(1일)보다 길면 최장 기록(3일) 반환
    assert (
        calculate_longest_streak(
            today,
            {
                date(2026, 12, 4): (1, 1),
                date(2026, 12, 5): (1, 1),
                date(2026, 12, 6): (1, 1),
                date(2026, 12, 7): (0, 1),
                date(2026, 12, 10): (1, 1),
                today: (0, 1),
            },
        )
        == 3
    )
    # 부분 복용(1/2)은 연속을 끊음
    assert (
        calculate_longest_streak(
            today,
            {date(2026, 12, 8): (2, 2), date(2026, 12, 9): (1, 2), date(2026, 12, 10): (1, 1)},
        )
        == 1
    )
    # 예정 없는 날(누락·total==0)과 쉼표 날은 끊지 않고 일수에도 미포함
    assert (
        calculate_longest_streak(
            today,
            {
                date(2026, 12, 7): (1, 1),
                date(2026, 12, 8): (0, 0),
                date(2026, 12, 10): (0, 1),
                today: (1, 1),
            },
            rest_days={date(2026, 12, 10)},
        )
        == 2
    )
    assert calculate_longest_streak(today, {date(2026, 12, 10): (1, 1)}, rest_days={date(2026, 12, 10)}) == 0
    # 미래 날짜는 무시
    assert (
        calculate_longest_streak(
            today,
            {today: (1, 1), date(2026, 12, 12): (1, 1), date(2026, 12, 13): (1, 1)},
        )
        == 1
    )


# ---- get_garden() (DB) ----
# 취침 전 하루 1회 약을 11/24 아침에 등록 → 11/24 ~ 12/13 하루 한 건씩 기록
REGISTERED = datetime(2026, 11, 24, 7, 0, tzinfo=KST)
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=KST)


class GardenTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-garden", nickname="화단테스터", is_profile_completed=True)
        self.other = await User.create(kakao_id="kakao-garden-other", nickname="다른회원", is_profile_completed=True)
        await self.join(self.user, REGISTERED)

    async def join(self, user: User, at: datetime) -> None:
        """가입 시각을 박음 (create()는 auto_now_add로 지금 시각을 씀)."""
        await User.filter(id=user.id).update(created_at=at)
        await user.refresh_from_db()

    async def create(self, drugs: list[dict[str, Any]], *, user: User | None = None) -> None:
        async with in_transaction() as conn:
            await create_prescription(
                conn, (user or self.user).id, {"drugs": drugs},
                source="ocr", background_tasks=BackgroundTasks(), now=REGISTERED,
            )  # fmt: skip

    async def create_daily(self, *, user: User | None = None) -> None:
        await self.create([bedtime_line("다올캡슐", start=date(2026, 11, 24), total_days=20)], user=user)

    async def take(self, first: date, last: date, *, user: User | None = None) -> None:
        await IntakeLog.filter(user_id=(user or self.user).id, log_date__gte=first, log_date__lte=last).update(
            status=IntakeStatus.TAKEN
        )

    async def garden(self, now: datetime = NOW, month: str | None = None):
        async with in_transaction() as conn:
            return await get_garden(conn, self.user.id, month=month, joined_at=self.user.created_at, now=now)

    def states(self, result) -> dict[date, str]:
        return {d.date: d.state for d in result.days}

    async def test_days_and_states(self):
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 12, 9))  # 12/10은 pending
        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 12, 9))
        result = await self.garden()
        assert (result.month, result.today, len(result.days)) == ("2026-12", date(2026, 12, 11), 31)
        states = self.states(result)
        assert states[date(2026, 12, 9)] == "flower"
        assert states[date(2026, 12, 10)] == "soil"
        assert states[date(2026, 12, 11)] == "empty"  # 오늘
        assert states[date(2026, 12, 12)] == "empty"  # 미래

    async def test_adherence_7_and_30(self):
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 12, 9))
        await self.take(date(2026, 12, 11), date(2026, 12, 11))  # 오늘 기록은 세지 않음
        result = await self.garden()
        assert result.adherence.last_7_days == AdherenceWindow(percent=86, taken_count=6, scheduled_count=7)
        # 11/11 ~ 12/10 중 기록은 11/24 ~ 12/10 17건, 12/10만 안 먹음
        assert result.adherence.last_30_days == AdherenceWindow(percent=94, taken_count=16, scheduled_count=17)

    async def test_adherence_crosses_month(self):
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 11, 30))
        result = await self.garden(datetime(2026, 12, 1, 10, 0, tzinfo=KST))
        assert set(self.states(result).values()) == {"empty"}
        assert result.adherence.last_7_days == AdherenceWindow(percent=100, taken_count=7, scheduled_count=7)

    async def test_today_follows_default_routine_boundary(self):
        """일과가 없으면 03:00 전은 어제가 오늘(routine_today(), 명세 4-10). 순응도 기간도 하루 앞당겨짐"""
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 12, 9))  # 12/10은 pending
        result = await self.garden(datetime(2026, 12, 11, 1, 30, tzinfo=KST))
        assert result.today == date(2026, 12, 10)
        assert self.states(result)[date(2026, 12, 10)] == "empty"  # 아직 안 끝난 오늘
        assert result.adherence.last_7_days == AdherenceWindow(percent=100, taken_count=7, scheduled_count=7)

    async def test_today_follows_saved_routine_boundary(self):
        """01:00에 자고 09:00에 일어나는 회원은 경계가 05:00이라 04:00은 아직 어제"""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(9, 0), breakfast_time=time(10, 0),
            lunch_time=time(13, 0), dinner_time=time(19, 0), sleep_time=time(1, 0),
        )  # fmt: skip
        result = await self.garden(datetime(2026, 12, 11, 4, 0, tzinfo=KST))
        assert result.today == date(2026, 12, 10)

    async def test_month_follows_routine_today(self):
        """1/1 01:30은 아직 12/31이라 이번 달은 12월"""
        result = await self.garden(datetime(2027, 1, 1, 1, 30, tzinfo=KST))
        assert (result.month, result.today, result.next_month) == ("2026-12", date(2026, 12, 31), None)

    async def test_as_needed_only_day_is_empty(self):
        await self.create([as_needed_line("다올시럽", start=date(2026, 11, 24), total_days=20)])
        result = await self.garden()
        assert set(self.states(result).values()) == {"empty"}
        assert result.adherence.last_7_days.percent is None
        assert result.adherence.last_30_days.percent is None

    async def test_past_pending_counts_as_not_taken_and_is_not_changed(self):
        await self.create_daily()
        result = await self.garden()
        assert result.adherence.last_7_days.taken_count == 0
        log = await IntakeLog.get(user_id=self.user.id, log_date=date(2026, 12, 10))
        assert log.status == IntakeStatus.PENDING

    async def test_other_user_excluded(self):
        await self.create_daily()
        await self.create_daily(user=self.other)
        await self.take(date(2026, 11, 24), date(2026, 12, 10), user=self.other)
        await DailyFlower.create(user_id=self.other.id, log_date=date(2026, 12, 10))
        result = await self.garden()
        assert self.states(result)[date(2026, 12, 10)] == "soil"
        assert result.adherence.last_7_days.taken_count == 0
        assert result.adherence.last_7_days.scheduled_count == 7

    # ---- 연속 기록 (MED-018) ----
    async def test_streak_today_pending_and_taken(self):
        await self.create_daily()
        await self.take(date(2026, 12, 8), date(2026, 12, 10))  # 12/7 pending, 12/11 pending
        assert (await self.garden()).streak == 3

        await self.take(date(2026, 12, 11), date(2026, 12, 11))
        assert (await self.garden()).streak == 4

    async def test_streak_breaks_on_missed_yesterday(self):
        await self.create_daily()
        await self.take(date(2026, 12, 1), date(2026, 12, 9))  # 12/10 pending
        assert (await self.garden()).streak == 0

        await self.take(date(2026, 12, 11), date(2026, 12, 11))
        assert (await self.garden()).streak == 1

    async def test_streak_crosses_month_and_ignores_viewed_month(self):
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 11, 30))
        at = datetime(2026, 12, 1, 10, 0, tzinfo=KST)
        assert (await self.garden(now=at)).streak == 7
        assert (await self.garden(now=at, month="2026-11")).streak == 7

    async def test_streak_skips_rest_day_and_unscheduled_day(self):
        await self.create_daily()
        await self.take(date(2026, 12, 8), date(2026, 12, 9))  # 12/7·12/10 pending
        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 12, 10), is_rest_day=True)
        assert (await self.garden()).streak == 2

        await IntakeLog.filter(user_id=self.user.id, log_date=date(2026, 12, 9)).delete()  # 예정 없는 날
        assert (await self.garden()).streak == 1

    async def test_streak_as_needed_only_is_zero(self):
        await self.create([as_needed_line("다올시럽", start=date(2026, 11, 24), total_days=20)])
        assert (await self.garden()).streak == 0

    async def test_streak_follows_default_routine_boundary(self):
        """일과가 없으면 01:30은 아직 12/10이라 12/10이 미완료여도 11/24~12/9(16일) 연속 유지"""
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 12, 9))  # 12/10 pending
        at = datetime(2026, 12, 11, 1, 30, tzinfo=KST)
        assert (await self.garden(now=at)).streak == 16

        await self.take(date(2026, 12, 10), date(2026, 12, 10))
        assert (await self.garden(now=at)).streak == 17

    async def test_streak_follows_saved_routine_boundary(self):
        """01:00 취침·09:00 기상 회원은 경계가 05:00이라 04:00은 아직 12/10"""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(9, 0), breakfast_time=time(10, 0),
            lunch_time=time(13, 0), dinner_time=time(19, 0), sleep_time=time(1, 0),
        )  # fmt: skip
        await self.create_daily()
        await self.take(date(2026, 12, 8), date(2026, 12, 9))  # 12/7·12/10 pending
        assert (await self.garden(now=datetime(2026, 12, 11, 4, 0, tzinfo=KST))).streak == 2

    async def test_streak_year_boundary_follows_routine_today(self):
        """1/1 01:30은 아직 12/31이라 연말 연속 기록이 끊기지 않음"""
        async with in_transaction() as conn:
            await create_prescription(
                conn,
                self.user.id,
                {"drugs": [bedtime_line("다올캡슐", start=date(2026, 12, 29), total_days=4)]},
                source="ocr",
                background_tasks=BackgroundTasks(),
                now=datetime(2026, 12, 29, 7, 0, tzinfo=KST),
            )
        await self.take(date(2026, 12, 29), date(2026, 12, 30))  # 12/31 pending
        assert (await self.garden(now=datetime(2027, 1, 1, 1, 30, tzinfo=KST))).streak == 2

    async def test_streak_other_user_excluded(self):
        await self.create_daily()
        await self.create_daily(user=self.other)
        await self.take(date(2026, 11, 24), date(2026, 12, 10), user=self.other)
        assert (await self.garden()).streak == 0

    async def test_streak_ignores_as_needed_log_on_scheduled_day(self):
        """예정 약을 다 먹은 날에 필요시 약 기록이 섞여도 끊기지 않음"""
        await self.create_daily()
        await self.take(date(2026, 12, 8), date(2026, 12, 10))
        log = await IntakeLog.filter(user_id=self.user.id, log_date=date(2026, 12, 9)).get()
        await IntakeLog.create(
            user_id=self.user.id, prescription_item_id=log.prescription_item_id, log_date=date(2026, 12, 9),
            dose_text=log.dose_text, is_as_needed=True, status=IntakeStatus.PENDING,
        )  # fmt: skip
        assert (await self.garden()).streak == 3

    async def test_streak_ignores_other_user_rest_day(self):
        await self.create_daily()
        await self.take(date(2026, 12, 8), date(2026, 12, 9))  # 12/10 pending
        await DailyFlower.create(user_id=self.other.id, log_date=date(2026, 12, 10), is_rest_day=True)
        assert (await self.garden()).streak == 0

    async def test_streak_longer_than_30_days(self):
        await self.create([bedtime_line("다올캡슐", start=date(2026, 11, 24), total_days=60)])
        await self.take(date(2026, 11, 24), date(2027, 1, 9))
        assert (await self.garden(now=datetime(2027, 1, 10, 10, 0, tzinfo=KST))).streak == 47

    # ---- 화단 앨범 (MED-020) ----
    async def test_current_month_prev_next(self):
        """month 생략: 이번 달, 가입한 11월로 넘길 수 있고 다음 달은 없음"""
        result = await self.garden()
        assert (result.month, result.prev_month, result.next_month) == ("2026-12", "2026-11", None)

    async def test_current_month_given_equals_omitted(self):
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 12, 9))
        assert await self.garden(month="2026-12") == await self.garden()

    async def test_joined_this_month_has_no_prev(self):
        await self.join(self.user, datetime(2026, 12, 1, 0, 0, tzinfo=KST))
        result = await self.garden()
        assert (result.prev_month, result.next_month) == (None, None)

    async def test_past_month_days(self):
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 11, 28))  # 11/29·30은 pending
        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 11, 25))
        result = await self.garden(month="2026-11")
        assert (result.month, result.today, len(result.days)) == ("2026-11", date(2026, 12, 11), 30)
        assert (result.prev_month, result.next_month) == (None, "2026-12")  # 가입한 달
        states = self.states(result)
        assert states[date(2026, 11, 25)] == "flower"
        assert states[date(2026, 11, 26)] == "soil"  # 먹었지만 꽃 행 없음
        assert states[date(2026, 11, 30)] == "soil"  # 지난날 pending
        assert states[date(2026, 11, 23)] == "empty"  # 등록 전, 예정 없음

    async def test_past_month_adherence_same_as_current(self):
        await self.create_daily()
        await self.take(date(2026, 11, 24), date(2026, 12, 9))
        assert (await self.garden(month="2026-11")).adherence == (await self.garden()).adherence

    async def test_far_past_month_has_prev_and_next(self):
        await self.join(self.user, datetime(2026, 5, 3, 9, 0, tzinfo=KST))
        result = await self.garden(month="2026-08")
        assert (result.prev_month, result.next_month, len(result.days)) == ("2026-07", "2026-09", 31)
        assert set(self.states(result).values()) == {"empty"}

    async def test_joined_month_uses_kst(self):
        """UTC 11/30 16:00 = KST 12/1 01:00 가입 → 가입한 달은 12월"""
        await self.join(self.user, datetime(2026, 11, 30, 16, 0, tzinfo=UTC))
        assert (await self.garden()).prev_month is None
        with pytest.raises(GardenMonthOutOfRangeError):
            await self.garden(month="2026-11")

    async def test_month_out_of_range_or_bad(self):
        for month in ["2026-10", "2027-01", "2026-13", "2026-00", "202611", "2026-1", "abcd-ef"]:
            with pytest.raises(GardenMonthOutOfRangeError):
                await self.garden(month=month)

    async def test_past_month_other_user_excluded(self):
        await self.create_daily()
        await self.create_daily(user=self.other)
        await self.take(date(2026, 11, 24), date(2026, 11, 30), user=self.other)
        await DailyFlower.create(user_id=self.other.id, log_date=date(2026, 11, 25))
        states = self.states(await self.garden(month="2026-11"))
        assert states[date(2026, 11, 25)] == "soil"

    # ---- API ----
    async def get(self, user: User | None = None, params: dict[str, str] | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get("/api/v1/gardens/me", params=params, headers={"Authorization": f"Bearer {token}"})

    async def test_api_shape(self):
        response = await self.get()

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert set(body) == {
            "month",
            "today",
            "prev_month",
            "next_month",
            "streak",
            "point_balance",
            "days",
            "adherence",
        }
        assert set(body["adherence"]) == {"last_7_days", "last_30_days"}
        assert set(body["adherence"]["last_7_days"]) == {"percent", "taken_count", "scheduled_count"}
        assert set(body["days"][0]) == {"date", "state", "flower_code"}

    async def test_point_balance_and_flower_code(self):
        """화단 포인트(잔액)와 꽃 칸의 꽃 종류. 기본 꽃·꽃이 아닌 칸은 null (명세 7-A 2차, MED-022·023)."""
        tulip = await FlowerType.create(code="tulip", name="튤립", image_path="/flowers/tulip.svg", price_points=100)
        await self.create_daily()
        await self.take(date(2026, 12, 1), date(2026, 12, 2))
        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 12, 1), flower_type_id=tulip.id)
        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 12, 2))
        await GardenProfile.create(user_id=self.user.id, point_balance=-5)

        result = await self.garden()

        codes = {d.date: (d.state, d.flower_code) for d in result.days}
        assert codes[date(2026, 12, 1)] == ("flower", "tulip")
        assert codes[date(2026, 12, 2)] == ("flower", None)
        assert codes[date(2026, 12, 3)][1] is None
        assert result.point_balance == -5

    async def test_api_profile_required(self):
        newbie = await User.create(kakao_id="kakao-garden-new", nickname="새회원")
        response = await self.get(newbie)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "PROFILE_REQUIRED"

    async def test_api_month(self):
        await self.join(self.user, datetime(2026, 1, 5, 9, 0, tzinfo=KST))
        last = date.today().replace(day=1) - timedelta(days=1)
        response = await self.get(params={"month": last.strftime("%Y-%m")})

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["month"] == last.strftime("%Y-%m")

    async def test_api_month_out_of_range(self):
        for month in ["2020-01", "2026-13"]:
            response = await self.get(params={"month": month})

            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            body = response.json()
            assert body["code"] == "VALIDATION_ERROR"
            assert body["fields"] == {"month": "볼 수 없는 달이에요"}


class LongestStreakTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-longest", nickname="최장기록", is_profile_completed=True)
        self.other = await User.create(kakao_id="kakao-longest-other", nickname="다른회원", is_profile_completed=True)

    async def create_logs(self, start: date, total_days: int, *, user: User | None = None) -> int:
        reg_at = datetime.combine(start, time(7, 0), tzinfo=KST)
        async with in_transaction() as conn:
            created = await create_prescription(
                conn,
                (user or self.user).id,
                {"drugs": [bedtime_line("다올캡슐", start=start, total_days=total_days)]},
                source="ocr",
                background_tasks=BackgroundTasks(),
                now=reg_at,
            )
        return created.prescription_id

    async def set_intake(
        self,
        log_date: date,
        new_status: Literal["taken", "pending"],
        *,
        now: datetime = NOW,
        prescription_id: int | None = None,
    ) -> None:
        query = IntakeLog.filter(user_id=self.user.id, log_date=log_date)
        if prescription_id is not None:
            query = query.filter(prescription_item__prescription_id=prescription_id)
        log = await query.get()
        async with in_transaction() as conn:
            await intake_service.update_intake(conn, self.user.id, log.id, new_status, now=now)

    async def test_longest_streak_updates_and_recomputes_on_cancel(self):
        await self.create_logs(date(2026, 12, 8), 5)  # 12/8 ~ 12/12
        await self.set_intake(date(2026, 12, 8), "taken")
        await self.set_intake(date(2026, 12, 9), "taken")
        await self.set_intake(date(2026, 12, 10), "taken")
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 3

        # 중간 날짜 취소: 최장 기록도 3 → 1로 내려감
        await self.set_intake(date(2026, 12, 9), "pending")
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 1

        # 12/10~12/11 연속 2일 완료 → 최장 기록 1 → 2
        await self.set_intake(date(2026, 12, 11), "taken")
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 2

    async def test_longest_streak_zero_does_not_create_profile(self):
        await self.create_logs(date(2026, 12, 10), 2)
        assert not await GardenProfile.filter(user_id=self.user.id).exists()

    async def test_longest_streak_skips_rest_day_and_as_needed_and_other_user(self):
        await self.create_logs(date(2026, 12, 8), 4)
        await self.create_logs(date(2026, 12, 8), 4, user=self.other)
        await IntakeLog.filter(user_id=self.other.id).update(status=IntakeStatus.TAKEN)
        await DailyFlower.create(user_id=self.other.id, log_date=date(2026, 12, 9), is_rest_day=True)

        await self.set_intake(date(2026, 12, 8), "taken")
        await self.set_intake(date(2026, 12, 10), "taken")
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 1  # 타 회원 쉼표·기록 제외

        await DailyFlower.create(user_id=self.user.id, log_date=date(2026, 12, 9), is_rest_day=True)
        sample = await IntakeLog.get(user_id=self.user.id, log_date=date(2026, 12, 10))
        await IntakeLog.create(
            user_id=self.user.id,
            prescription_item_id=sample.prescription_item_id,
            log_date=date(2026, 12, 10),
            dose_text=sample.dose_text,
            is_as_needed=True,
            status=IntakeStatus.PENDING,
        )
        await self.set_intake(date(2026, 12, 11), "taken")
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 3

    async def test_longest_streak_recomputes_when_middle_day_gets_pending_without_flower(self):
        await self.create_logs(date(2026, 12, 8), 3)  # 12/8 ~ 12/10
        middle = await IntakeLog.get(user_id=self.user.id, log_date=date(2026, 12, 9))
        item_id, dose_text = middle.prescription_item_id, middle.dose_text
        await middle.delete()

        await self.set_intake(date(2026, 12, 8), "taken")
        await self.set_intake(date(2026, 12, 10), "taken")
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 2

        await IntakeLog.create(
            user_id=self.user.id,
            prescription_item_id=item_id,
            log_date=date(2026, 12, 9),
            dose_text=dose_text,
            is_as_needed=False,
            status=IntakeStatus.PENDING,
        )
        async with in_transaction() as conn:
            await intake_service.judge_flower(conn, self.user.id, date(2026, 12, 9), today=date(2026, 12, 11))
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 1

    async def test_longest_streak_preserves_point_balance(self):
        await GardenProfile.create(user_id=self.user.id, point_balance=50)
        await self.create_logs(date(2026, 12, 11), 1)
        await self.set_intake(date(2026, 12, 11), "taken")
        profile = await GardenProfile.get(user_id=self.user.id)
        assert (profile.point_balance, profile.longest_streak) == (55, 1)

    async def test_longest_streak_longer_than_30_days(self):
        await self.create_logs(date(2026, 11, 24), 35)  # 11/24 ~ 12/28
        await IntakeLog.filter(user_id=self.user.id, log_date__lte=date(2026, 12, 28)).update(status=IntakeStatus.TAKEN)
        async with in_transaction() as conn:
            await intake_service.judge_flower(conn, self.user.id, date(2026, 12, 28), today=date(2026, 12, 28))
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 35

    async def test_longest_streak_decreases_when_past_prescription_deleted(self):
        # 12/8~12/10 처방 A, 12/11 처방 B 모두 복용(4) → 12/11에 A 삭제 → 오늘 꽃은 유지돼도 최장은 1
        rx_a = await self.create_logs(date(2026, 12, 8), 3)
        rx_b = await self.create_logs(date(2026, 12, 11), 1)
        await self.set_intake(date(2026, 12, 8), "taken", prescription_id=rx_a)
        await self.set_intake(date(2026, 12, 9), "taken", prescription_id=rx_a)
        await self.set_intake(date(2026, 12, 10), "taken", prescription_id=rx_a)
        await self.set_intake(date(2026, 12, 11), "taken", prescription_id=rx_b)
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 4

        await delete_prescription(self.user.id, rx_a, now=NOW)
        assert await DailyFlower.filter(user_id=self.user.id, log_date=date(2026, 12, 11)).exists()
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 1

    async def test_longest_streak_increases_when_missed_prescription_deleted(self):
        # 12/8~12/11 처방 A 모두 복용, 12/9 처방 B 놓침(2) → B 삭제 → 오늘 꽃은 유지돼도 최장은 4
        rx_a = await self.create_logs(date(2026, 12, 8), 4)
        rx_b = await self.create_logs(date(2026, 12, 9), 1)
        for day in range(8, 12):
            await self.set_intake(date(2026, 12, day), "taken", prescription_id=rx_a)
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 2

        await delete_prescription(self.user.id, rx_b, now=NOW)
        assert await DailyFlower.filter(user_id=self.user.id, log_date=date(2026, 12, 11)).exists()
        assert (await GardenProfile.get(user_id=self.user.id)).longest_streak == 4
