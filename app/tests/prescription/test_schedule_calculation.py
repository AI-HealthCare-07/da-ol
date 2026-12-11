"""시간표 계산 정확도 테스트 (REQ-NFR-015, REQ-MED-009, 명세 4장 시간표 계산 규칙).

DB를 쓰지 않는 순수 함수만 봅니다: `fill_default_meals()` → `calculate_schedule()` → `build_intake_logs()`,
그리고 복용 조건 문구를 읽는 `RuleInstructionParser`부터 시각까지 이어지는 흐름.
REQ-NFR-015 분류: 일반 일과 / 하루 두 끼 / 교대 근무 / 간격 조건 / 여러 약 동시 복용.
회원 일과는 2차(REQ-MED-011)라 저장 경로는 없지만, `calculate_schedule(doses, routine)`이 일과를 받으므로 여기서 미리 확인합니다.
"""

from datetime import date, datetime, time

import pytest

from app.core import config
from app.dtos.prescription import DoseIn
from app.services.instruction_parser import RuleInstructionParser
from app.services.prescription_service import (
    DEFAULT_ROUTINE,
    Routine,
    build_intake_logs,
    calculate_schedule,
    end_date_of,
    fill_default_meals,
)

START = date(2026, 11, 20)


def dose(no: int, timing: str | None, meal: str | None = None, offset: int | None = None) -> DoseIn:
    return DoseIn(dose_no=no, timing=timing, meal=meal, offset_min=offset)


def times_of(doses: list[DoseIn], times_per_day: int | None, routine: Routine = DEFAULT_ROUTINE) -> list[time | None]:
    """확정 단계와 같은 순서: 끼니 채우기 → 시각 계산."""
    return [s.calculated_time for s in calculate_schedule(fill_default_meals(doses, times_per_day), routine)]


def parse_to_doses(text: str, times_per_day: int | None) -> tuple[bool, list[DoseIn]]:
    """복용 조건 문구 → (확인 필요 여부, 회차). OCR 확정 때 넘어오는 값과 같은 모양."""
    dosage = RuleInstructionParser().parse(text, times_per_day, START)
    doses = [
        dose(d.dose_no, d.timing.value if d.timing else None, d.meal.value if d.meal else None, d.offset_min)
        for d in dosage.doses
    ]
    return dosage.needs_confirm, doses


def kst(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=config.TIMEZONE)


# ---- 1. 일반 일과(기본 일과: 아침 08:00 / 점심 12:30 / 저녁 18:30 / 취침 23:00) -------------
@pytest.mark.parametrize(
    ("timing", "meal", "offset", "expected"),
    [
        ("after_meal", "breakfast", 30, time(8, 30)),
        ("after_meal", "lunch", 30, time(13, 0)),
        ("after_meal", "dinner", 30, time(19, 0)),
        ("before_meal", "breakfast", 30, time(7, 30)),
        ("before_meal", "lunch", 30, time(12, 0)),
        ("before_meal", "dinner", 30, time(18, 0)),
        ("after_meal", "breakfast", 0, time(8, 0)),  # 식후 즉시
        ("after_meal", "lunch", 10, time(12, 40)),
        ("before_meal", "dinner", 60, time(17, 30)),
        ("after_meal", "dinner", 120, time(20, 30)),  # offset 최댓값(MAX_OFFSET_MIN)
        ("before_meal", "breakfast", None, time(8, 0)),  # 분이 비면 끼니 시각 그대로
    ],
    ids=[
        "아침식후30",
        "점심식후30",
        "저녁식후30",
        "아침식전30",
        "점심식전30",
        "저녁식전30",
        "아침식후즉시",
        "점심식후10",
        "저녁식전60",
        "저녁식후120",
        "아침식전_분없음",
    ],
)
def test_default_routine_single_dose(timing, meal, offset, expected):
    [slot] = calculate_schedule([dose(1, timing, meal, offset)])
    assert (slot.calculated_time, slot.reason) == (expected, None)


def test_bedtime_ignores_meal_and_offset():
    """취침 전은 몇 분 전인지 임의로 정하지 않고 취침 시각 그대로."""
    slots = calculate_schedule([dose(1, "bedtime"), dose(2, "bedtime", None, 30)])
    assert [s.calculated_time for s in slots] == [time(23, 0), time(23, 0)]


def test_three_times_after_meal_without_meals_fills_breakfast_lunch_dinner():
    """명세 4장 예시: '1일 3회 식후 30분' → 08:30 / 13:00 / 19:00."""
    doses = [dose(i, "after_meal", None, 30) for i in (1, 2, 3)]
    assert times_of(doses, 3) == [time(8, 30), time(13, 0), time(19, 0)]


def test_four_times_with_bedtime_fills_meals_and_keeps_bedtime():
    doses = [dose(i, "before_meal", None, 30) for i in (1, 2, 3)] + [dose(4, "bedtime")]
    assert times_of(doses, 4) == [time(7, 30), time(12, 0), time(18, 0), time(23, 0)]


def test_fill_meals_follows_dose_no_even_if_input_is_unsorted():
    doses = [dose(3, "after_meal", None, 30), dose(1, "after_meal", None, 30), dose(2, "after_meal", None, 30)]
    slots = calculate_schedule(fill_default_meals(doses, 3))
    assert [(s.dose_no, s.calculated_time) for s in slots] == [(1, time(8, 30)), (2, time(13, 0)), (3, time(19, 0))]


def test_result_is_sorted_by_dose_no():
    slots = calculate_schedule([dose(2, "bedtime"), dose(1, "after_meal", "breakfast", 30)])
    assert [s.dose_no for s in slots] == [1, 2]


def test_mixed_before_and_after_meals_in_one_drug():
    doses = [dose(1, "before_meal", "breakfast", 30), dose(2, "after_meal", "lunch", 30), dose(3, "bedtime")]
    assert times_of(doses, 3) == [time(7, 30), time(13, 0), time(23, 0)]


def test_same_input_always_same_result():
    doses = [dose(1, "after_meal", "breakfast", 30), dose(2, None), dose(3, "bedtime")]
    assert calculate_schedule(doses) == calculate_schedule(list(doses))


def test_calculate_does_not_change_input():
    doses = [dose(1, "after_meal", None, 30)]
    calculate_schedule(doses)
    assert doses == [dose(1, "after_meal", None, 30)]


# ---- 2. 확인 필요(needs_check) -----------------------------------------------------------
def test_one_time_after_meal_without_meal_needs_check():
    """1일 1·2회에 끼니가 없으면 임의로 정하지 않음(11/20 결정)."""
    slots = calculate_schedule(fill_default_meals([dose(1, "after_meal", None, 30)], 1))
    assert [(s.calculated_time, s.reason) for s in slots] == [(None, "meal_unknown")]


def test_two_times_after_meal_without_meals_needs_check():
    doses = [dose(1, "after_meal", None, 30), dose(2, "after_meal", None, 30)]
    assert times_of(doses, 2) == [None, None]


def test_three_times_with_one_bedtime_is_not_filled():
    """식사 조건이 3개가 아니면(식후 2 + 취침 1) 끼니를 채우지 않음."""
    doses = [dose(1, "after_meal", None, 30), dose(2, "after_meal", None, 30), dose(3, "bedtime")]
    slots = calculate_schedule(fill_default_meals(doses, 3))
    assert [(s.calculated_time, s.reason) for s in slots] == [
        (None, "meal_unknown"),
        (None, "meal_unknown"),
        (time(23, 0), None),
    ]


def test_four_times_with_four_meal_doses_is_not_filled():
    doses = [dose(i, "after_meal", None, 30) for i in (1, 2, 3, 4)]
    assert times_of(doses, 4) == [None, None, None, None]


def test_timing_unknown_has_no_time_and_others_still_calculated():
    slots = calculate_schedule([dose(1, None), dose(2, "after_meal", "dinner", 30)])
    assert [(s.calculated_time, s.reason) for s in slots] == [(None, "timing_unknown"), (time(19, 0), None)]


def test_timing_unknown_wins_over_given_meal():
    [slot] = calculate_schedule([dose(1, None, "breakfast", 30)])
    assert (slot.calculated_time, slot.reason) == (None, "timing_unknown")


def test_as_needed_drug_has_no_slots():
    assert calculate_schedule([]) == []


# ---- 3. 하루 두 끼 식사 -----------------------------------------------------------------
TWO_MEALS = Routine(wake=time(9, 0), breakfast=time(10, 0), lunch=time(14, 0), dinner=time(19, 0), bedtime=time(1, 0))


def test_two_meals_routine_twice_a_day_breakfast_dinner():
    doses = [dose(1, "after_meal", "breakfast", 30), dose(2, "after_meal", "dinner", 30)]
    assert times_of(doses, 2, TWO_MEALS) == [time(10, 30), time(19, 30)]


def test_two_meals_routine_bedtime_after_midnight():
    [slot] = calculate_schedule([dose(1, "bedtime")], TWO_MEALS)
    assert slot.calculated_time == time(1, 0)


def test_two_meals_routine_two_times_without_meals_still_needs_check():
    """일과가 두 끼여도 1일 2회 끼니를 임의로 아침·저녁으로 정하지 않음."""
    doses = [dose(1, "before_meal", None, 30), dose(2, "before_meal", None, 30)]
    assert times_of(doses, 2, TWO_MEALS) == [None, None]


# ---- 4. 교대 근무(밤 근무 일과) ----------------------------------------------------------
NIGHT_SHIFT = Routine(wake=time(15, 0), breakfast=time(16, 0), lunch=time(21, 0), dinner=time(3, 0), bedtime=time(9, 0))


def test_night_shift_three_times_after_meal():
    doses = [dose(i, "after_meal", None, 30) for i in (1, 2, 3)]
    assert times_of(doses, 3, NIGHT_SHIFT) == [time(16, 30), time(21, 30), time(3, 30)]


def test_night_shift_bedtime_in_morning():
    [slot] = calculate_schedule([dose(1, "bedtime")], NIGHT_SHIFT)
    assert slot.calculated_time == time(9, 0)


def test_after_meal_crossing_midnight_wraps_to_next_day_time():
    late = Routine(dinner=time(23, 40))
    [slot] = calculate_schedule([dose(1, "after_meal", "dinner", 30)], late)
    assert slot.calculated_time == time(0, 10)


def test_before_meal_crossing_midnight_wraps_to_previous_day_time():
    early = Routine(dinner=time(0, 10))
    [slot] = calculate_schedule([dose(1, "before_meal", "dinner", 30)], early)
    assert slot.calculated_time == time(23, 40)


# ---- 5. 간격 조건(1차 미계산 → 확인 요청) -------------------------------------------------
def test_interval_instruction_needs_confirm():
    needs_confirm, doses = parse_to_doses("8시간마다", 3)
    assert needs_confirm is True
    assert len(doses) == 3


def test_every_other_day_and_weekly_need_confirm():
    assert parse_to_doses("격일 아침 식후 30분", 1)[0] is True
    assert parse_to_doses("주 1회 아침 식후 30분", 1)[0] is True


# ---- 6. 문구 → 시각 (인식 사전부터 이어서) ------------------------------------------------
@pytest.mark.parametrize(
    ("text", "times_per_day", "expected"),
    [
        ("1일 3회 식후 30분", 3, [time(8, 30), time(13, 0), time(19, 0)]),
        ("아침·저녁 식후 30분", 2, [time(8, 30), time(19, 0)]),
        ("아침 식전", 1, [time(7, 30)]),  # 분이 없으면 사전이 30분으로 채움
        ("취침 전", 1, [time(23, 0)]),
        ("매 식후 30분, 취침 전", 4, [time(8, 30), time(13, 0), time(19, 0), time(23, 0)]),
        ("아침 식전 30분, 저녁 식후 30분", 2, [time(7, 30), time(19, 0)]),
        ("점심 식후 10분", 1, [time(12, 40)]),
    ],
    ids=["1일3회식후30", "아침저녁식후30", "아침식전_분없음", "취침전", "매식후_취침전", "식전식후섞임", "점심식후10"],
)
def test_instruction_text_to_times(text, times_per_day, expected):
    needs_confirm, doses = parse_to_doses(text, times_per_day)
    assert needs_confirm is False
    assert times_of(doses, times_per_day) == expected


def test_instruction_after_meal_immediately_without_meal_needs_check():
    """'식후 즉시'는 0분이지만 1일 1회 끼니가 없으므로 시각을 정하지 않음."""
    _, doses = parse_to_doses("식후 즉시", 1)
    assert doses[0].offset_min == 0
    assert times_of(doses, 1) == [None]


def test_instruction_as_needed_has_no_schedule():
    needs_confirm, doses = parse_to_doses("필요시 복용", None)
    assert needs_confirm is False
    assert calculate_schedule(doses) == []


# ---- 7. 여러 약 동시 복용 -----------------------------------------------------------------
def test_multiple_drugs_are_calculated_independently():
    """혈압약(아침 식후) + 당뇨약(1일 3회 식전) + 수면제(취침 전): 약마다 따로 계산해도 서로 영향이 없음."""
    bp = times_of([dose(1, "after_meal", "breakfast", 30)], 1)
    dm = times_of([dose(i, "before_meal", None, 30) for i in (1, 2, 3)], 3)
    sleep = times_of([dose(1, "bedtime")], 1)
    assert bp == [time(8, 30)]
    assert dm == [time(7, 30), time(12, 0), time(18, 0)]
    assert sleep == [time(23, 0)]


def test_multiple_drugs_same_condition_get_same_time():
    """다른 약의 같은 조건은 같은 시각(묶음 표시는 홈 화면 규칙이라 여기서는 그대로)."""
    a = times_of([dose(1, "after_meal", "breakfast", 30), dose(2, "after_meal", "dinner", 30)], 2)
    b = times_of([dose(1, "after_meal", "breakfast", 30), dose(2, "after_meal", "dinner", 30)], 2)
    assert a == b == [time(8, 30), time(19, 0)]


def test_multiple_drugs_one_needs_check_does_not_affect_other():
    ok = times_of([dose(1, "after_meal", "lunch", 30)], 1)
    unknown = times_of([dose(1, "after_meal", None, 30)], 1)
    assert (ok, unknown) == ([time(13, 0)], [None])


# ---- 8. 복용 기록 만들기(시작일~종료일 × 회차) -----------------------------------------------
def logs_for(slots: list[tuple[int, time]], total_days: int, now: datetime, **kw) -> list[tuple[date, time]]:
    logs = build_intake_logs(
        user_id=1, prescription_item_id=1, dose_text="1정", start_date=START,
        total_days=total_days, slots=slots, now_kst=now, **kw,
    )  # fmt: skip
    return [(log.log_date, log.scheduled_time) for log in logs]


THREE_SLOTS = [(1, time(8, 30)), (2, time(13, 0)), (3, time(19, 0))]


def test_spec_example_registered_at_18_makes_seven_logs():
    """명세 4장 예시: 11/20 18:00 등록, 1일 3회 식후 30분, 3일 → 11/20 19:00 1개 + 3 + 3 = 7개."""
    logs = logs_for(THREE_SLOTS, 3, kst(START, time(18, 0)))
    assert len(logs) == 7
    assert logs[0] == (START, time(19, 0))
    assert logs[-1] == (end_date_of(START, 3), time(19, 0))


def test_slot_at_exactly_now_is_included():
    logs = logs_for(THREE_SLOTS, 1, kst(START, time(13, 0)))
    assert logs == [(START, time(13, 0)), (START, time(19, 0))]


def test_registered_before_start_makes_all_logs():
    logs = logs_for(THREE_SLOTS, 30, kst(date(2026, 11, 19), time(23, 59)))
    assert len(logs) == 90
    assert logs[-1][0] == end_date_of(START, 30) == date(2026, 12, 19)


def test_registered_after_end_makes_no_logs():
    assert logs_for(THREE_SLOTS, 2, kst(date(2026, 11, 22), time(0, 0))) == []


def test_skip_and_skip_times_are_not_rebuilt():
    logs = logs_for(
        THREE_SLOTS, 2, kst(START, time(0, 0)),
        skip={(1, START)}, skip_times={(date(2026, 11, 21), time(19, 0))},
    )  # fmt: skip
    assert (START, time(8, 30)) not in logs
    assert (date(2026, 11, 21), time(19, 0)) not in logs
    assert len(logs) == 4


def test_logs_are_pending_with_dose_text():
    [log] = build_intake_logs(
        user_id=7, prescription_item_id=3, dose_text="0.5정", start_date=START, total_days=1,
        slots=[(11, time(23, 0))], now_kst=kst(START, time(0, 0)),
    )  # fmt: skip
    assert (log.user_id, log.prescription_item_id, log.dose_condition_id) == (7, 3, 11)
    assert (log.dose_text, log.status.value) == ("0.5정", "pending")


def test_end_date_crosses_month_and_year():
    assert end_date_of(date(2026, 12, 25), 14) == date(2027, 1, 7)
    assert end_date_of(date(2028, 2, 28), 2) == date(2028, 2, 29)  # 윤년
