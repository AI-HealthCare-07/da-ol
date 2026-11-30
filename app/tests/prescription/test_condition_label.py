import pytest

from app.models.enums import DoseConditionType as T
from app.models.enums import MealType as M
from app.services.prescription_query import format_condition_label


@pytest.mark.parametrize(
    ("condition_type", "meal", "offset", "interval", "expected"),
    [
        (T.AFTER_MEAL, M.BREAKFAST, 30, None, "아침 식후 30분"),
        (T.BEFORE_MEAL, M.DINNER, 30, None, "저녁 식전 30분"),
        (T.AFTER_MEAL, M.LUNCH, None, None, "점심 식후"),
        (T.AFTER_MEAL, M.BREAKFAST, 0, None, "아침 식후"),
        (T.BEFORE_MEAL, None, 0, None, "식전 · 끼니 확인 필요"),
        (T.BEDTIME, None, None, None, "취침 전"),
        (None, None, None, None, "복용 조건 확인 필요"),
        (T.AFTER_MEAL, None, 30, None, "식후 30분 · 끼니 확인 필요"),
        (T.AFTER_MEAL, None, None, None, "식후 · 끼니 확인 필요"),
        (T.AS_NEEDED, None, None, None, "필요시"),
        (T.BETWEEN_MEALS, None, None, None, "식간"),
        (T.EMPTY_STOMACH, None, None, None, "공복"),
        (T.INTERVAL_HOURS, None, None, 8, "8시간마다"),
        (T.INTERVAL_HOURS, None, None, None, "복용 조건 확인 필요"),
    ],
)
def test_format_condition_label(condition_type, meal, offset, interval, expected):
    assert format_condition_label(condition_type, meal, offset, interval) == expected
