"""생활 일과 DB 읽기·쓰기 (REQ-USER-013, 명세 4-10). 계산은 daily_routine.py의 순수 함수가 합니다."""

from datetime import date, datetime, time

from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.dtos.daily_routine import (
    DailyRoutinesResponse,
    RoutinesIn,
    RoutinesOut,
    RoutineTimesIn,
    RoutineTimesOut,
)
from app.models.enums import DayType
from app.models.users import DailyRoutine
from app.services.daily_routine import DEFAULT_ROUTINE, Routine, Routines, routine_day, validate_routine


def _to_routine(row: DailyRoutine | RoutineTimesIn) -> Routine:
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


async def uses_default_routine(conn: BaseDBAsyncClient | None, user_id: int) -> bool:
    """저장한 일과 행이 없으면 True(명세 4-10 '기존 API에 더하는 칸')."""
    return not await DailyRoutine.filter(user_id=user_id).using_db(conn).exists()


async def routine_today(conn: BaseDBAsyncClient | None, user_id: int, now: datetime) -> date:
    """회원의 일과 기준으로 지금이 어느 날(`log_date`)인지(명세 [내부] routine_today()).

    어제 일과의 경계(취침과 다음 기상 사이 가운데) 전이면 어제, 아니면 오늘. 일과가 없으면 경계 03:00.
    사용량 상한(KST 0시, `kst_day_start()`)에는 쓰지 않습니다(명세 4-10).
    """
    return routine_day(await load_routines(conn, user_id), now)


class DailyRoutineValidationError(Exception):
    """일과 순서 검사 실패. API가 VALIDATION_ERROR(422)로 바꿉니다. `fields`는 `routines.weekday.lunch_time` 모양."""

    def __init__(self, fields: dict[str, str]) -> None:
        super().__init__("daily routine validation failed")
        self.fields = fields


def validated_routines(routines_in: RoutinesIn) -> Routines:
    """요청 일과 → Routines. 순서가 틀리면 DailyRoutineValidationError(칸 이름은 `routines.weekday.lunch_time` 모양)."""
    weekday = _to_routine(routines_in.weekday)
    weekend = _to_routine(routines_in.weekend) if routines_in.weekend else None
    errors = validate_routine(weekday, "routines.weekday")
    if weekend:
        errors |= validate_routine(weekend, "routines.weekend")
    if errors:
        raise DailyRoutineValidationError(errors)
    return Routines(weekday=weekday, weekend=weekend)


def _hh_mm(value: time | None) -> str | None:
    return value.strftime("%H:%M") if value else None


def _to_times_out(routine: Routine) -> RoutineTimesOut:
    return RoutineTimesOut(
        wake_time=routine.wake.strftime("%H:%M"),
        breakfast_time=_hh_mm(routine.breakfast),
        lunch_time=_hh_mm(routine.lunch),
        dinner_time=_hh_mm(routine.dinner),
        sleep_time=routine.bedtime.strftime("%H:%M"),
    )


async def get_daily_routines(conn: BaseDBAsyncClient | None, user_id: int) -> DailyRoutinesResponse:
    """GET /users/me/daily-routines. 입력 전이면 weekday에 기본 일과, weekend·updated_at은 null."""
    rows = await DailyRoutine.filter(user_id=user_id).using_db(conn)
    routines = await load_routines(conn, user_id)
    return DailyRoutinesResponse(
        uses_default_routine=not rows,
        routines=RoutinesOut(
            weekday=_to_times_out(routines.weekday or DEFAULT_ROUTINE),
            weekend=_to_times_out(routines.weekend) if routines.weekend else None,
        ),
        updated_at=max(row.updated_at for row in rows).astimezone(config.TIMEZONE) if rows else None,
    )


async def save_routine_rows(conn: BaseDBAsyncClient, user_id: int, routines: Routines) -> None:
    """daily_routines를 보낸 내용으로 바꿉니다(weekend가 None이면 주말 행 삭제). 검사·잠금·다시 계산은 부른 쪽이 합니다."""
    await _upsert(conn, user_id, DayType.WEEKDAY, routines.weekday or DEFAULT_ROUTINE)
    if routines.weekend:
        await _upsert(conn, user_id, DayType.WEEKEND, routines.weekend)
    else:
        await DailyRoutine.filter(user_id=user_id, day_type=DayType.WEEKEND).using_db(conn).delete()


async def _upsert(conn: BaseDBAsyncClient, user_id: int, day_type: DayType, routine: Routine) -> None:
    await DailyRoutine.update_or_create(
        defaults={
            "wake_time": routine.wake,
            "breakfast_time": routine.breakfast,
            "lunch_time": routine.lunch,
            "dinner_time": routine.dinner,
            "sleep_time": routine.bedtime,
        },
        using_db=conn,
        user_id=user_id,
        day_type=day_type,
    )
