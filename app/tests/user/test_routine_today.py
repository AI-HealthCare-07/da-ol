"""[내부] routine_today()·load_routines() (명세 4-10): 저장된 일과로 지금이 어느 날인지."""

from datetime import date, datetime, time

from tortoise.contrib.test import TestCase

from app.core import config
from app.models.enums import DayType
from app.models.users import DailyRoutine, User
from app.services.daily_routine import Routine, Routines
from app.services.daily_routine_service import load_routines, routine_today

WEDNESDAY = date(2026, 12, 16)
TUESDAY = date(2026, 12, 15)


def kst(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=config.TIMEZONE)


class TestRoutineToday(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4101", nickname="하루a1b2", is_profile_completed=True)

    async def test_without_routines_default_boundary_is_used(self) -> None:
        assert await load_routines(None, self.user.id) == Routines()
        assert await routine_today(None, self.user.id, kst(WEDNESDAY, 2, 59)) == TUESDAY
        assert await routine_today(None, self.user.id, kst(WEDNESDAY, 3, 0)) == WEDNESDAY

    async def test_saved_routines_are_loaded(self) -> None:
        await DailyRoutine.create(
            user=self.user,
            day_type=DayType.WEEKDAY,
            wake_time=time(6, 30),
            breakfast_time=None,
            lunch_time=time(12, 0),
            dinner_time=time(19, 0),
            sleep_time=time(0, 30),
        )

        routines = await load_routines(None, self.user.id)

        assert routines == Routines(
            weekday=Routine(
                wake=time(6, 30), breakfast=None, lunch=time(12, 0), dinner=time(19, 0), bedtime=time(0, 30)
            )
        )
        assert routines.weekend is None

    async def test_saved_routine_boundary_decides_today(self) -> None:
        # 취침 00:30·기상 06:30 → 경계 03:30
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(6, 30), sleep_time=time(0, 30)
        )

        assert await routine_today(None, self.user.id, kst(WEDNESDAY, 3, 15)) == TUESDAY
        assert await routine_today(None, self.user.id, kst(WEDNESDAY, 3, 30)) == WEDNESDAY

    async def test_other_members_routine_is_not_used(self) -> None:
        other = await User.create(kakao_id="4102", nickname="남의a1b2", is_profile_completed=True)
        await DailyRoutine.create(user=other, day_type=DayType.WEEKDAY, wake_time=time(9, 0), sleep_time=time(2, 0))

        assert await load_routines(None, self.user.id) == Routines()
