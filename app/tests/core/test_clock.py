"""테스트용 '오늘'(app/tests/clock.py). 서버와 따로 시각을 재므로 경계(03:00) 바로 앞에서는 경계를 지난 뒤 정합니다."""

from datetime import date, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from app.core import config
from app.tests import clock


class _FakeClock:
    """now()가 정해 둔 시각을 돌려주고, sleep()만큼 시각을 앞으로 옮깁니다."""

    def __init__(self, start: datetime) -> None:
        self.current = start
        self.slept = 0.0

    def now(self, tz=None) -> datetime:
        return self.current.astimezone(tz)

    def sleep(self, seconds: float) -> None:
        self.slept += seconds
        self.current += timedelta(seconds=seconds)


def _today_at(fake: _FakeClock) -> date:
    with patch.object(clock, "datetime") as dt, patch.object(clock.time, "sleep", fake.sleep):
        dt.now.side_effect = fake.now
        return clock.default_routine_today()


class TestDefaultRoutineToday(TestCase):
    def test_just_before_boundary_waits_and_returns_new_day(self) -> None:
        """02:59:59에 부르면 테스트 도중 서버의 오늘이 바뀌므로, 경계를 지난 뒤의 오늘(12/21)을 돌려준다."""
        fake = _FakeClock(datetime(2026, 12, 21, 2, 59, 59, tzinfo=config.TIMEZONE))

        assert _today_at(fake) == date(2026, 12, 21)
        assert fake.slept > 0

    def test_before_boundary_is_yesterday_without_waiting(self) -> None:
        fake = _FakeClock(datetime(2026, 12, 21, 1, 30, tzinfo=config.TIMEZONE))

        assert _today_at(fake) == date(2026, 12, 20)
        assert fake.slept == 0

    def test_after_boundary_is_today_without_waiting(self) -> None:
        fake = _FakeClock(datetime(2026, 12, 21, 3, 0, 0, tzinfo=config.TIMEZONE))

        assert _today_at(fake) == date(2026, 12, 21)
        assert fake.slept == 0
