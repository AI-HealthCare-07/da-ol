"""내 화단 GET /gardens/me (명세 7-A, REQ-MED-006) 테스트.

날짜 칸: 꽃(flower) / 빈 흙(soil) / 빈 칸(empty). 순응도: 어제까지 7일·30일, 필요시 약 제외.
"""

from datetime import date, datetime
from typing import Any

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.dtos.garden import AdherenceWindow
from app.main import app
from app.models.enums import IntakeStatus
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.models.users import User
from app.services.garden_service import adherence_window, day_state, get_garden, month_days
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


# ---- get_garden() (DB) ----
# 취침 전 하루 1회 약을 11/24 아침에 등록 → 11/24 ~ 12/13 하루 한 건씩 기록
REGISTERED = datetime(2026, 11, 24, 7, 0, tzinfo=KST)
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=KST)


class GardenTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-garden", nickname="화단테스터", is_profile_completed=True)
        self.other = await User.create(kakao_id="kakao-garden-other", nickname="다른회원", is_profile_completed=True)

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

    async def garden(self, now: datetime = NOW):
        async with in_transaction() as conn:
            return await get_garden(conn, self.user.id, now=now)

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

    # ---- API ----
    async def get(self, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get("/api/v1/gardens/me", headers={"Authorization": f"Bearer {token}"})

    async def test_api_shape(self):
        response = await self.get()

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert set(body) == {"month", "today", "days", "adherence"}
        assert set(body["adherence"]) == {"last_7_days", "last_30_days"}
        assert set(body["adherence"]["last_7_days"]) == {"percent", "taken_count", "scheduled_count"}
        assert set(body["days"][0]) == {"date", "state"}

    async def test_api_profile_required(self):
        newbie = await User.create(kakao_id="kakao-garden-new", nickname="새회원")
        response = await self.get(newbie)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "PROFILE_REQUIRED"
