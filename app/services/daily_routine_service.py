"""생활 일과 DB 읽기·쓰기 (REQ-USER-013, 명세 4-10). 계산은 daily_routine.py의 순수 함수가 합니다."""

from datetime import date, datetime

from tortoise.backends.base.client import BaseDBAsyncClient

from app.models.enums import DayType
from app.models.users import DailyRoutine
from app.services.daily_routine import Routine, Routines, routine_day


def _to_routine(row: DailyRoutine) -> Routine:
    return Routine(
        wake=row.wake_time,
        breakfast=row.breakfast_time,
        lunch=row.lunch_time,
        dinner=row.dinner_time,
        bedtime=row.sleep_time,
    )


async def load_routines(conn: BaseDBAsyncClient | None, user_id: int) -> Routines:
    """회원이 저장한 일과. 행이 없는 종류는 None(그날은 weekday → 기본 일과 순서로 고름)."""
    rows = {row.day_type: row for row in await DailyRoutine.filter(user_id=user_id).using_db(conn)}
    weekday = rows.get(DayType.WEEKDAY)
    weekend = rows.get(DayType.WEEKEND)
    return Routines(
        weekday=_to_routine(weekday) if weekday else None,
        weekend=_to_routine(weekend) if weekend else None,
    )


async def routine_today(conn: BaseDBAsyncClient | None, user_id: int, now: datetime) -> date:
    """회원의 일과 기준으로 지금이 어느 날(`log_date`)인지(명세 [내부] routine_today()).

    어제 일과의 경계(취침과 다음 기상 사이 가운데) 전이면 어제, 아니면 오늘. 일과가 없으면 경계 03:00.
    사용량 상한(KST 0시, `kst_day_start()`)에는 쓰지 않습니다(명세 4-10).
    """
    return routine_day(await load_routines(conn, user_id), now)
