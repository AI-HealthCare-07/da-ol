"""확정 처방 조회 공용 함수 (명세 5장). 담당: 설아

- get_confirmed_prescription(): 가이드 생성·조회(유정)·검증(채민)이 같이 쓰는 처방 조회
- format_condition_label/summary(): 복용 조건 표시 문구. 4장 홈·복용 기록(민정)과 같이 씀 (규칙은 명세 5-0)
"""

from typing import NamedTuple

from app.models.enums import DoseConditionType, MealType

NEEDS_CHECK_LABEL = "복용 조건 확인 필요"
MEAL_UNKNOWN_SUFFIX = " · 끼니 확인 필요"

MEAL_KO: dict[MealType, str] = {
    MealType.BREAKFAST: "아침",
    MealType.LUNCH: "점심",
    MealType.DINNER: "저녁",
}

TIMING_KO: dict[DoseConditionType, str] = {
    DoseConditionType.AFTER_MEAL: "식후",
    DoseConditionType.BEFORE_MEAL: "식전",
    DoseConditionType.BEDTIME: "취침 전",
    DoseConditionType.AS_NEEDED: "필요시",
    DoseConditionType.BETWEEN_MEALS: "식간",
    DoseConditionType.EMPTY_STOMACH: "공복",
}

# 끼니(아침·점심·저녁)가 있어야 완성되는 조건
MEAL_CONDITIONS = {DoseConditionType.BEFORE_MEAL, DoseConditionType.AFTER_MEAL}


class ConditionParts(NamedTuple):
    """회차 하나의 복용 조건 (dose_conditions 한 행에서 문구에 필요한 값만)."""

    condition_type: DoseConditionType | None
    meal: MealType | None
    offset_minutes: int | None
    interval_hours: int | None = None


def _timing_text(
    condition_type: DoseConditionType | None, offset_minutes: int | None, interval_hours: int | None
) -> str | None:
    """끼니를 뺀 조건 문구. 예: '식후 30분', '취침 전', '8시간마다'. 알 수 없으면 None."""
    if condition_type is None:
        return None
    if condition_type == DoseConditionType.INTERVAL_HOURS:
        return f"{interval_hours}시간마다" if interval_hours is not None else None
    if condition_type not in MEAL_CONDITIONS:
        return TIMING_KO[condition_type]

    # 여기부터는 식전·식후만 남음
    parts = [TIMING_KO[condition_type]]
    if offset_minutes is not None:
        parts.append(f"{offset_minutes}분")
    return " ".join(parts)


def format_condition_label(
    condition_type: DoseConditionType | None,
    meal: MealType | None,
    offset_minutes: int | None,
    interval_hours: int | None = None,
) -> str:
    """회차 하나의 복용 조건 문구. 예: '아침 식후 30분', '취침 전', '복용 조건 확인 필요'"""
    text = _timing_text(condition_type, offset_minutes, interval_hours)
    if text is None:
        return NEEDS_CHECK_LABEL
    if condition_type not in MEAL_CONDITIONS:
        return text
    if meal is None:
        return text + MEAL_UNKNOWN_SUFFIX
    return f"{MEAL_KO[meal]} {text}"


def format_condition_summary(times_per_day: int | None, conditions: list[ConditionParts]) -> str:
    """약 한 줄 문구. 예: '1일 3회 식후 30분', '1일 2회 · 아침 식후 30분, 취침 전', '필요시 (하루 최대 3회)'

    - 회차 조건이 모두 같으면(끼니는 빼고 비교) 묶고, 다르면 회차 문구를 쉼표로 잇습니다.
    - conditions는 회차(slot_no) 순서대로 넘겨 주세요.
    """
    if not conditions or any(
        _timing_text(c.condition_type, c.offset_minutes, c.interval_hours) is None for c in conditions
    ):
        return NEEDS_CHECK_LABEL

    if any(c.condition_type == DoseConditionType.AS_NEEDED for c in conditions):
        return f"필요시 (하루 최대 {times_per_day}회)" if times_per_day else "필요시"

    # 회차 수는 실제로 저장된 회차 기준 (times_per_day와 같아야 정상)
    n = len(conditions)
    keys = {(c.condition_type, c.offset_minutes, c.interval_hours) for c in conditions}
    if len(keys) == 1:
        first = conditions[0]
        text = f"1일 {n}회 {_timing_text(first.condition_type, first.offset_minutes, first.interval_hours)}"
        if first.condition_type in MEAL_CONDITIONS and any(c.meal is None for c in conditions):
            text += MEAL_UNKNOWN_SUFFIX
        return text

    labels = ", ".join(format_condition_label(*c) for c in conditions)
    return f"1일 {n}회 · {labels}"
