"""생활 일과 계산 (REQ-USER-013, 명세 4-10). DB를 쓰지 않는 순수 함수만 둡니다."""

from dataclasses import dataclass
from datetime import date, time

__all__ = [
    "DEFAULT_ROUTINE",
    "Routine",
    "Routines",
    "day_boundary",
    "minutes_from_boundary",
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


DAY_MINUTES = 24 * 60
SATURDAY = 5  # date.weekday(): 월 0 ~ 일 6

# 검사 순서와 칸 이름(명세 PUT /users/me/daily-routines 순서 규칙)
_MEALS = (("breakfast", "breakfast_time", "아침"), ("lunch", "lunch_time", "점심"), ("dinner", "dinner_time", "저녁"))


def _minutes(at: time) -> int:
    return at.hour * 60 + at.minute


def routine_for(routines: Routines, day: date) -> Routine:
    """날짜에 쓸 일과: 토·일이면 weekend → 없으면 weekday → 없으면 기본 일과(명세 4-10 '일과 고르기')."""
    if day.weekday() >= SATURDAY and routines.weekend is not None:
        return routines.weekend
    return routines.weekday or DEFAULT_ROUTINE


def day_boundary(routine: Routine) -> time:
    """날짜 경계 = (취침 + 다음 기상) ÷ 2 (명세 4-10 '하루'). 기본 일과는 03:00.

    취침이 기상보다 이른 시계 시각이면(자정 넘김) 취침에 24시간을, 다음 기상에는 늘 24시간을 더합니다.
    """
    wake = _minutes(routine.wake)
    bedtime = _minutes(routine.bedtime)
    if bedtime < wake:
        bedtime += DAY_MINUTES
    middle = ((bedtime + wake + DAY_MINUTES) // 2) % DAY_MINUTES
    return time(middle // 60, middle % 60)


def minutes_from_boundary(at: time, boundary: time) -> int:
    """경계부터 잰 분(0~1439). 같은 약 회차끼리 순서를 비교할 때 시계 시각 대신 씁니다(명세 4-10)."""
    return (_minutes(at) - _minutes(boundary)) % DAY_MINUTES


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
