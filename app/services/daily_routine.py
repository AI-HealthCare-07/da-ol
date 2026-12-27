"""생활 일과 계산 (REQ-USER-013, 명세 4-10). DB를 쓰지 않는 순수 함수만 둡니다."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.core import config
from app.models.enums import DayType, DoseConditionType

__all__ = [
    "DEFAULT_DAY",
    "DEFAULT_ROUTINE",
    "Routine",
    "Routines",
    "adjust_warning",
    "day_boundary",
    "dose_datetime",
    "minutes_from_boundary",
    "is_weekend",
    "RoutineDay",
    "routine_day",
    "routine_of_day",
    "routine_for",
    "validate_routine",
]


@dataclass(frozen=True)
class Routine:
    """하루 일과. 회원 일과가 없으면 기본 일과(DEFAULT_ROUTINE)를 씁니다(명세 4-10)."""

    wake: time = time(7, 0)
    breakfast: time | None = time(8, 0)  # None = 먹지 않음(2차)
    lunch: time | None = time(12, 30)
    dinner: time | None = time(18, 30)
    bedtime: time = time(23, 0)

    def meal_time(self, meal: str) -> time | None:
        return {"breakfast": self.breakfast, "lunch": self.lunch, "dinner": self.dinner}[meal]


DEFAULT_ROUTINE = Routine()


@dataclass(frozen=True)
class Routines:
    """회원이 저장한 일과(ERD daily_routines). 행이 없는 종류는 None."""

    weekday: Routine | None = None
    weekend: Routine | None = None

    @property
    def uses_default(self) -> bool:
        """저장한 일과가 하나도 없음(응답의 `uses_default_routine`)."""
        return self.weekday is None and self.weekend is None


@dataclass(frozen=True)
class RoutineDay:
    """그날 쓰는 일과와 시간표 행 종류."""

    day_type: DayType
    routine: Routine


def routine_of_day(routines: Routines, day: date) -> RoutineDay:
    """그날 일과(routine_for)와 읽을 시간표 행 종류. 주말이어도 주말 일과가 없으면 weekday 행(명세 4-10 '시간표 행')."""
    day_type = DayType.WEEKEND if is_weekend(day) and routines.weekend is not None else DayType.WEEKDAY
    return RoutineDay(day_type, routine_for(routines, day))


DEFAULT_DAY = RoutineDay(DayType.WEEKDAY, DEFAULT_ROUTINE)  # 일과를 모를 때(1차와 같은 결과)


DAY_MINUTES = 24 * 60
SATURDAY = 5  # date.weekday(): 월 0 ~ 일 6

# 검사 순서와 칸 이름(명세 PUT /users/me/daily-routines 순서 규칙)
_MEALS = (("breakfast", "breakfast_time", "아침"), ("lunch", "lunch_time", "점심"), ("dinner", "dinner_time", "저녁"))


def _minutes(at: time) -> int:
    return at.hour * 60 + at.minute


def is_weekend(day: date) -> bool:
    return day.weekday() >= SATURDAY


def routine_for(routines: Routines, day: date) -> Routine:
    """날짜에 쓸 일과: 토·일이면 weekend → 없으면 weekday → 없으면 기본 일과(명세 4-10 '일과 고르기')."""
    if is_weekend(day) and routines.weekend is not None:
        return routines.weekend
    return routines.weekday or DEFAULT_ROUTINE


def day_boundary(routine: Routine) -> time:
    """날짜 경계 = (취침 + 다음 기상) ÷ 2 (명세 4-10 '하루'). 기본 일과는 03:00.

    취침이 기상보다 이른 시계 시각이면(자정 넘김) 취침에 24시간을, 다음 기상에는 늘 24시간을 더합니다.
    """
    middle = _boundary_minutes(routine) % DAY_MINUTES
    return time(middle // 60, middle % 60)


def _boundary_minutes(routine: Routine) -> int:
    """경계를 그날 0시부터 잰 분. 자정 뒤면 1440 이상(기본 일과 27:00 = 1620)."""
    wake = _minutes(routine.wake)
    bedtime = _minutes(routine.bedtime)
    if bedtime < wake:
        bedtime += DAY_MINUTES
    return (bedtime + wake + DAY_MINUTES) // 2


def minutes_from_boundary(at: time, boundary: time) -> int:
    """경계부터 잰 분(0~1439). 같은 약 회차끼리 순서를 비교할 때 시계 시각 대신 씁니다(명세 4-10)."""
    return (_minutes(at) - _minutes(boundary)) % DAY_MINUTES


def adjust_warning(
    routine: Routine,
    timing: DoseConditionType | None,
    meal: str | None,
    adjusted: time,
    *,
    prev_at: time | None = None,
    next_at: time | None = None,
) -> str | None:
    """직접 조정한 시각의 경고(명세 4-10 `PATCH /dose-schedules`, 12/15 설아 제안·유정 동의).

    - `after_meal_moved_before`: 식후 약을 식사 시각보다 전으로
    - `before_meal_moved_after`: 식전 약을 식사 시각이나 그 뒤로
    - `order_changed`: 같은 약 앞 회차(`prev_at`)보다 이르거나 뒤 회차(`next_at`)보다 늦음
    시각은 모두 경계부터 잰 분으로 비교합니다. 먹지 않는 끼니는 끼니 경고를 보지 않고, 둘 다 해당하면 끼니 경고입니다.
    """
    boundary = day_boundary(routine)

    def at(t: time) -> int:
        return minutes_from_boundary(t, boundary)

    meal_at = routine.meal_time(meal) if meal else None
    if meal_at is not None:
        if timing == DoseConditionType.AFTER_MEAL and at(adjusted) < at(meal_at):
            return "after_meal_moved_before"
        if timing == DoseConditionType.BEFORE_MEAL and at(adjusted) >= at(meal_at):
            return "before_meal_moved_after"
    if (prev_at is not None and at(prev_at) > at(adjusted)) or (next_at is not None and at(next_at) < at(adjusted)):
        return "order_changed"
    return None


def validate_routine(routine: Routine, prefix: str) -> dict[str, str]:
    """기상에서부터 잰 시간으로 기상 ≤ 아침 < 점심 < 저녁 < 취침 < 다음 기상인지 봅니다. 먹지 않는 끼니는 건너뜁니다.

    돌려주는 값은 `{f"{prefix}.lunch_time": 사유}` 모양(명세 1-1 `fields`). 문제가 없으면 빈 dict.
    취침 뒤(밤 사이)에 놓인 끼니는 취침에 더 가까우면 취침 칸에, 다음 기상에 더 가까우면 그 끼니 칸에 표시합니다.
    """
    wake = _minutes(routine.wake)

    def since_wake(at: time) -> int:
        return (_minutes(at) - wake) % DAY_MINUTES

    errors: dict[str, str] = {}
    sleep = since_wake(routine.bedtime)
    if sleep == 0:
        errors[f"{prefix}.sleep_time"] = "취침은 다음 기상보다 일찍 입력해 주세요"

    previous: tuple[int, str] | None = None  # 순서가 맞았던 마지막 끼니 (기상부터 잰 분, 이름)
    for attr, field, label in _MEALS:
        at = getattr(routine, attr)
        if at is None:
            continue
        offset = since_wake(at)
        if sleep and offset >= sleep:
            if offset - sleep <= DAY_MINUTES - offset:
                errors[f"{prefix}.sleep_time"] = f"취침은 {label}보다 늦게 입력해 주세요"
            else:
                errors[f"{prefix}.{field}"] = f"{label}은 기상보다 늦게 입력해 주세요"
            continue
        if previous is not None and offset <= previous[0]:
            errors[f"{prefix}.{field}"] = f"{label}은 {previous[1]}보다 늦게 입력해 주세요"
            continue
        previous = (offset, label)
    return errors


def _day_start(routines: Routines, day: date) -> datetime:
    """`day` 하루가 시작되는 일시 = 전날 일과의 취침과 `day` 일과의 기상 사이 가운데(명세 4-10).

    평일↔주말이 바뀌는 날 전날 일과만 보면, 주말에 늦게 자는 회원은 월요일 아침 칸이 아직 일요일로 잡힘(#304 설아 리뷰).
    전날 취침이 다음 날 기상보다 늦으면 취침 시각까지 앞 날로 봅니다(앞 날 취침 회차가 시각 전에 missed가 되지 않게, #335 설아 리뷰).
    계산을 바꾸면 `frontend/src/shared/lib/date.ts`의 `nextDayStartMinutes()`도 같이 바꿀 것.
    """
    previous = day - timedelta(days=1)
    before = routine_for(routines, previous)
    bedtime = _minutes(before.bedtime)
    if bedtime < _minutes(before.wake):
        bedtime += DAY_MINUTES
    wake = _minutes(routine_for(routines, day).wake) + DAY_MINUTES
    boundary = bedtime if bedtime >= wake else (bedtime + wake) // 2
    return datetime.combine(previous, time(0, 0), tzinfo=config.TIMEZONE) + timedelta(minutes=boundary)


def routine_day(routines: Routines, now: datetime) -> date:
    """지금이 어느 날(`log_date`)인지. 오늘이 시작되는 시각(`_day_start`) 전이면 어제, 아니면 오늘(명세 [내부] routine_today()의 DB 없는 부분)."""
    now = now.astimezone(config.TIMEZONE)
    day = now.date() + timedelta(days=1)
    while _day_start(routines, day) > now:
        day -= timedelta(days=1)
    return day


def dose_datetime(routines: Routines, log_date: date, at: time) -> datetime:
    """기록의 실제 복용 일시. `log_date` 일과의 하루(그날 경계 24시간 전 ~ 그날 경계) 안에 오는 `at` 시각입니다.

    기본 일과에서는 '시각이 경계(03:00)보다 이르면 +1일'과 같습니다(명세 4-10). 시간표는 그날 일과로 계산하므로
    하루 경계(`_day_start`, 앞뒤 날 일과를 섞음)가 아니라 그날 일과만으로 구한 경계로 정합니다.
    평일↔주말이 바뀌는 날 다른 날 일과가 섞이면 회차가 하루 앞뒤로 밀림(#304 재경 리뷰 2, 설아 리뷰).
    """
    own = _boundary_minutes(routine_for(routines, log_date))
    start = datetime.combine(log_date, time(0, 0), tzinfo=config.TIMEZONE) + timedelta(minutes=own - DAY_MINUTES)
    candidate = datetime.combine(start.date(), at, tzinfo=config.TIMEZONE)
    if candidate < start:
        candidate += timedelta(days=1)
    return candidate
