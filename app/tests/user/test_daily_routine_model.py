"""daily_routines 테이블 (ERD, 명세 4-10): 회원·day_type마다 한 행, 끼니는 NULL = '먹지 않음'."""

from datetime import time

import pytest
from tortoise.contrib.test import TestCase
from tortoise.exceptions import IntegrityError

from app.models.enums import DayType
from app.models.users import DailyRoutine, User


class TestDailyRoutineModel(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4001", nickname="일과a1b2")

    async def test_skipped_meal_is_saved_as_null(self) -> None:
        # 아침을 먹지 않는 평일 일과, 취침은 자정을 넘김(00:30)
        await DailyRoutine.create(
            user=self.user,
            day_type=DayType.WEEKDAY,
            wake_time=time(6, 30),
            breakfast_time=None,
            lunch_time=time(12, 0),
            dinner_time=time(19, 0),
            sleep_time=time(0, 30),
        )

        saved = await DailyRoutine.get(user=self.user, day_type=DayType.WEEKDAY)
        assert saved.breakfast_time is None
        assert saved.sleep_time == time(0, 30)
        assert saved.updated_at is not None

    async def test_one_row_per_user_and_day_type(self) -> None:
        row = {"wake_time": time(7, 0), "sleep_time": time(23, 0)}
        await DailyRoutine.create(user=self.user, day_type=DayType.WEEKDAY, **row)
        await DailyRoutine.create(user=self.user, day_type=DayType.WEEKEND, **row)

        with pytest.raises(IntegrityError):
            await DailyRoutine.create(user=self.user, day_type=DayType.WEEKDAY, **row)

    async def test_rows_are_deleted_with_user(self) -> None:
        # 탈퇴 30일 뒤 회원 행을 지우면 일과도 같이 지워짐
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), sleep_time=time(23, 0)
        )

        await self.user.delete()

        assert await DailyRoutine.filter(user_id=self.user.id).count() == 0
