import pytest

from app.models.enums import DoseConditionType as T
from app.models.enums import MealType as M
from app.services.prescription_query import ConditionParts as C
from app.services.prescription_query import format_condition_summary


@pytest.mark.parametrize(
    ("times_per_day", "conditions", "expected"),
    [
        (
            3,
            [C(T.AFTER_MEAL, M.BREAKFAST, 30), C(T.AFTER_MEAL, M.LUNCH, 30), C(T.AFTER_MEAL, M.DINNER, 30)],
            "1일 3회 식후 30분",
        ),
        (1, [C(T.BEDTIME, None, None)], "1일 1회 취침 전"),
        (1, [C(T.AFTER_MEAL, M.BREAKFAST, 30)], "1일 1회 아침 식후 30분"),
        (2, [C(T.AFTER_MEAL, M.BREAKFAST, 30), C(T.AFTER_MEAL, M.DINNER, 30)], "1일 2회 아침·저녁 식후 30분"),
        (2, [C(T.BEFORE_MEAL, M.BREAKFAST, 0), C(T.BEFORE_MEAL, M.DINNER, 0)], "1일 2회 아침·저녁 식전"),
        (2, [C(T.BEDTIME, None, None), C(T.BEDTIME, None, None)], "1일 2회 취침 전"),
        (2, [C(T.AFTER_MEAL, M.BREAKFAST, 30), C(T.BEDTIME, None, None)], "1일 2회 · 아침 식후 30분, 취침 전"),
        (
            2,
            [C(T.BEFORE_MEAL, M.BREAKFAST, 30), C(T.AFTER_MEAL, M.DINNER, 30)],
            "1일 2회 · 아침 식전 30분, 저녁 식후 30분",
        ),
        (3, [C(T.AS_NEEDED, None, None)], "필요시 (하루 최대 3회)"),
        (None, [C(T.AS_NEEDED, None, None)], "필요시"),
        (2, [C(None, None, None), C(None, None, None)], "복용 조건 확인 필요"),
        (2, [C(T.AFTER_MEAL, M.BREAKFAST, 30), C(None, None, None)], "복용 조건 확인 필요"),
        (2, [], "복용 조건 확인 필요"),
        (2, [C(T.AFTER_MEAL, None, 30), C(T.AFTER_MEAL, None, 30)], "1일 2회 식후 30분 · 끼니 확인 필요"),
        (2, [C(T.AFTER_MEAL, M.BREAKFAST, 30), C(T.AFTER_MEAL, None, 30)], "1일 2회 식후 30분 · 끼니 확인 필요"),
        (1, [C(T.INTERVAL_HOURS, None, None, 8)], "1일 1회 8시간마다"),
    ],
)
def test_format_condition_summary(times_per_day, conditions, expected):
    assert format_condition_summary(times_per_day, conditions) == expected
