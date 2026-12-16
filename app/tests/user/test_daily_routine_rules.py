"""생활 일과 순수 계산 (명세 4-10): 날짜의 일과 고르기, 날짜 경계, 경계부터 잰 분, 일과 검사, 끼니 건너뛰기."""

from datetime import date, time

from app.dtos.prescription import DoseIn
from app.services.daily_routine import (
    DEFAULT_ROUTINE,
    Routine,
    Routines,
    day_boundary,
    minutes_from_boundary,
    routine_for,
    validate_routine,
)
from app.services.prescription_service import calculate_schedule

WEDNESDAY = date(2026, 12, 16)
SATURDAY = date(2026, 12, 19)
SUNDAY = date(2026, 12, 20)

WEEKDAY = Routine(wake=time(6, 30), breakfast=None, lunch=time(12, 0), dinner=time(19, 0), bedtime=time(0, 30))
WEEKEND = Routine(wake=time(8, 0), breakfast=time(9, 0), lunch=time(13, 0), dinner=time(19, 0), bedtime=time(23, 30))
PREFIX = "routines.weekday"


# --- 일과 고르기: 토·일이면 weekend → weekday → 기본 일과 ---


def test_weekend_routine_is_used_on_saturday_and_sunday() -> None:
    routines = Routines(weekday=WEEKDAY, weekend=WEEKEND)

    assert routine_for(routines, SATURDAY) == WEEKEND
    assert routine_for(routines, SUNDAY) == WEEKEND


def test_weekday_routine_is_used_on_weekdays_even_with_weekend_routine() -> None:
    assert routine_for(Routines(weekday=WEEKDAY, weekend=WEEKEND), WEDNESDAY) == WEEKDAY


def test_weekday_routine_is_used_on_weekend_without_weekend_routine() -> None:
    assert routine_for(Routines(weekday=WEEKDAY), SATURDAY) == WEEKDAY


def test_default_routine_without_any_routine() -> None:
    assert routine_for(Routines(), WEDNESDAY) == DEFAULT_ROUTINE
    assert routine_for(Routines(), SATURDAY) == DEFAULT_ROUTINE


# --- 날짜 경계 = (취침 + 다음 기상) ÷ 2 ---


def test_default_routine_boundary_is_three_am() -> None:
    assert day_boundary(DEFAULT_ROUTINE) == time(3, 0)


def test_boundary_when_bedtime_passes_midnight() -> None:
    # 취침 00:30(+24h)과 다음 기상 06:30(+24h)의 가운데
    assert day_boundary(WEEKDAY) == time(3, 30)


def test_boundary_for_night_shift_routine() -> None:
    # 기상 15:00, 취침 09:00(기상보다 이르니 +24h) → (33:00 + 39:00) ÷ 2 = 36:00 → 12:00
    night = Routine(wake=time(15, 0), breakfast=time(16, 0), lunch=time(21, 0), dinner=time(3, 0), bedtime=time(9, 0))

    assert day_boundary(night) == time(12, 0)


# --- 경계부터 잰 분: 같은 약 회차 비교 ---


def test_minutes_from_boundary() -> None:
    boundary = time(3, 0)

    assert minutes_from_boundary(time(3, 0), boundary) == 0
    assert minutes_from_boundary(time(8, 0), boundary) == 5 * 60
    assert minutes_from_boundary(time(0, 10), boundary) == 21 * 60 + 10


def test_after_midnight_dose_is_later_than_morning_dose() -> None:
    # 저녁 식후 00:10은 시계로는 아침보다 앞이지만 같은 날의 마지막 회차
    boundary = day_boundary(DEFAULT_ROUTINE)

    assert minutes_from_boundary(time(0, 10), boundary) > minutes_from_boundary(time(8, 0), boundary)


# --- 일과 검사: 기상 ≤ 아침 < 점심 < 저녁 < 취침 < 다음 기상 (기상부터 잰 시간) ---


def test_valid_routines_have_no_errors() -> None:
    assert validate_routine(DEFAULT_ROUTINE, PREFIX) == {}
    assert validate_routine(WEEKDAY, PREFIX) == {}  # 아침 건너뜀 + 자정 넘긴 취침
    assert validate_routine(WEEKEND, PREFIX) == {}


def test_breakfast_may_be_at_wake_time() -> None:
    assert validate_routine(Routine(wake=time(7, 0), breakfast=time(7, 0)), PREFIX) == {}


def test_all_meals_may_be_skipped() -> None:
    assert validate_routine(Routine(breakfast=None, lunch=None, dinner=None), PREFIX) == {}


def test_lunch_before_breakfast_is_reported_on_lunch() -> None:
    errors = validate_routine(Routine(breakfast=time(9, 0), lunch=time(8, 30)), PREFIX)

    assert errors == {"routines.weekday.lunch_time": "점심은 아침보다 늦게 입력해 주세요"}


def test_lunch_equal_to_breakfast_is_reported() -> None:
    errors = validate_routine(Routine(breakfast=time(9, 0), lunch=time(9, 0)), PREFIX)

    assert errors == {"routines.weekday.lunch_time": "점심은 아침보다 늦게 입력해 주세요"}


def test_skipped_meal_is_left_out_of_order_check() -> None:
    # 점심을 건너뛰면 저녁은 아침과 비교
    errors = validate_routine(Routine(breakfast=time(9, 0), lunch=None, dinner=time(8, 0)), PREFIX)

    assert errors == {"routines.weekday.dinner_time": "저녁은 아침보다 늦게 입력해 주세요"}


def test_bedtime_before_dinner_is_reported_on_bedtime() -> None:
    errors = validate_routine(Routine(dinner=time(19, 0), bedtime=time(18, 0)), PREFIX)

    assert errors == {"routines.weekday.sleep_time": "취침은 저녁보다 늦게 입력해 주세요"}


def test_breakfast_before_wake_is_reported_on_breakfast() -> None:
    errors = validate_routine(Routine(wake=time(6, 30), breakfast=time(6, 0)), PREFIX)

    assert errors == {"routines.weekday.breakfast_time": "아침은 기상보다 늦게 입력해 주세요"}


def test_bedtime_equal_to_wake_is_reported() -> None:
    errors = validate_routine(Routine(wake=time(7, 0), bedtime=time(7, 0)), PREFIX)

    assert errors == {"routines.weekday.sleep_time": "취침은 다음 기상보다 일찍 입력해 주세요"}


def test_error_keys_use_given_prefix() -> None:
    errors = validate_routine(Routine(breakfast=time(9, 0), lunch=time(8, 30)), "routines.weekend")

    assert list(errors) == ["routines.weekend.lunch_time"]


# --- 끼니를 건너뛴 일과로 계산하면 그 회차만 확인 필요 ---


def test_skipped_meal_dose_needs_check_and_other_doses_are_calculated() -> None:
    doses = [
        DoseIn(dose_no=1, timing="after_meal", meal="breakfast", offset_min=30),
        DoseIn(dose_no=2, timing="after_meal", meal="lunch", offset_min=30),
        DoseIn(dose_no=3, timing="after_meal", meal="dinner", offset_min=30),
    ]

    slots = calculate_schedule(doses, WEEKDAY)  # 아침을 먹지 않음

    assert [(s.calculated_time, s.reason) for s in slots] == [
        (None, "meal_skipped"),
        (time(12, 30), None),
        (time(19, 30), None),
    ]
