"""생활 일과 순수 계산 (명세 4-10): 날짜의 일과 고르기, 날짜 경계, 경계부터 잰 분, 일과 검사, 끼니 건너뛰기, 조정 경고."""

from datetime import date, datetime, time

from app.core import config
from app.dtos.prescription import DoseIn
from app.models.enums import DoseConditionType
from app.services.daily_routine import (
    DEFAULT_ROUTINE,
    Routine,
    Routines,
    adjust_warning,
    day_boundary,
    dose_datetime,
    minutes_from_boundary,
    routine_day,
    routine_for,
    validate_routine,
)
from app.services.prescription_service import build_intake_logs, calculate_schedule

WEDNESDAY = date(2026, 12, 16)
SATURDAY = date(2026, 12, 19)
SUNDAY = date(2026, 12, 20)
TUESDAY = date(2026, 12, 15)
THURSDAY = date(2026, 12, 17)
FRIDAY = date(2026, 12, 18)

WEEKDAY = Routine(wake=time(6, 30), breakfast=None, lunch=time(12, 0), dinner=time(19, 0), bedtime=time(0, 30))
WEEKEND = Routine(wake=time(8, 0), breakfast=time(9, 0), lunch=time(13, 0), dinner=time(19, 0), bedtime=time(23, 30))
PREFIX = "routines.weekday"
EARLY = Routine(wake=time(3, 0), breakfast=time(4, 0), lunch=time(10, 0), dinner=time(16, 0), bedtime=time(20, 0))


def kst(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=config.TIMEZONE)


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


# --- 지금이 어느 날(log_date)인지: 어제 일과의 경계 전이면 어제 ---


def test_before_default_boundary_is_yesterday() -> None:
    assert routine_day(Routines(), kst(WEDNESDAY, 2, 59)) == TUESDAY
    assert routine_day(Routines(), kst(WEDNESDAY, 3, 0)) == WEDNESDAY
    assert routine_day(Routines(), kst(WEDNESDAY, 23, 59)) == WEDNESDAY


def test_boundary_of_member_routine_decides_the_day() -> None:
    routines = Routines(weekday=WEEKDAY)  # 경계 03:30

    assert routine_day(routines, kst(WEDNESDAY, 3, 15)) == TUESDAY
    assert routine_day(routines, kst(WEDNESDAY, 3, 30)) == WEDNESDAY


def test_boundary_comes_from_yesterdays_bedtime_and_todays_wake() -> None:
    # 금→토: 금요일(평일) 취침 00:30과 토요일(주말) 기상 08:00 가운데 04:15. 토→일: 토 취침 23:30과 일 기상 08:00 가운데 03:45
    routines = Routines(weekday=WEEKDAY, weekend=WEEKEND)

    assert routine_day(routines, kst(SATURDAY, 3, 40)) == FRIDAY
    assert routine_day(routines, kst(SATURDAY, 4, 20)) == SATURDAY
    assert routine_day(routines, kst(SUNDAY, 3, 40)) == SATURDAY


def test_boundary_before_midnight_starts_next_day_early() -> None:
    # 취침 20:00·기상 03:00 → 경계 23:30. 23:45는 벌써 다음 날
    assert day_boundary(EARLY) == time(23, 30)
    assert routine_day(Routines(weekday=EARLY), kst(WEDNESDAY, 23, 45)) == THURSDAY
    assert routine_day(Routines(weekday=EARLY), kst(WEDNESDAY, 23, 15)) == WEDNESDAY


# --- 기록의 실제 복용 일시: 시각이 그날 경계보다 이르면 +1일 ---


def test_dose_before_boundary_is_on_next_calendar_day() -> None:
    assert dose_datetime(Routines(), WEDNESDAY, time(0, 10)) == kst(THURSDAY, 0, 10)
    assert dose_datetime(Routines(), WEDNESDAY, time(8, 0)) == kst(WEDNESDAY, 8, 0)


def test_early_before_meal_dose_stays_on_same_day() -> None:
    # 기상 07:00·아침 07:20·식전 30분 → 06:50은 그날(경계 03:00 뒤) 회차 (#294 설아 리뷰)
    assert dose_datetime(Routines(), WEDNESDAY, time(6, 50)) == kst(WEDNESDAY, 6, 50)


# 주말 경계 07:00(기상 11:00·취침 03:00), 평일은 기본 일과(경계 03:00)
LATE_WEEKEND = Routine(wake=time(11, 0), breakfast=None, lunch=time(13, 0), dinner=time(19, 0), bedtime=time(3, 0))
MONDAY = date(2026, 12, 21)


EARLY_WEEKDAY = Routine(
    wake=time(6, 0), breakfast=time(6, 30), lunch=time(12, 0), dinner=time(18, 30), bedtime=time(23, 0)
)


def test_weekday_after_late_weekend_starts_between_bedtime_and_wake() -> None:
    """일→월 경계 = 일 취침 03:00과 월 기상 06:00 가운데 04:30. 월 06:40이면 월요일(주말 경계 07:00을 쓰면 아직 일요일, #304 설아 리뷰)."""
    routines = Routines(weekday=EARLY_WEEKDAY, weekend=LATE_WEEKEND)

    assert routine_day(routines, kst(MONDAY, 4, 29)) == SUNDAY
    assert routine_day(routines, kst(MONDAY, 4, 31)) == MONDAY
    assert routine_day(routines, kst(MONDAY, 6, 40)) == MONDAY
    # 금→토 경계 = 금 취침 23:00과 토 기상 11:00 가운데 05:00
    assert routine_day(routines, kst(SATURDAY, 4, 59)) == FRIDAY
    assert routine_day(routines, kst(SATURDAY, 5, 1)) == SATURDAY
    # 일요일 취침 03:00 회차는 월 03:00이고, 그때는 아직 일요일
    assert dose_datetime(routines, SUNDAY, time(3, 0)) == kst(MONDAY, 3, 0)
    assert routine_day(routines, kst(MONDAY, 3, 0)) == SUNDAY


def test_dose_datetime_uses_only_its_own_routine() -> None:
    """일→월 경계는 04:30(일 취침 03:00·월 기상 06:00)이지만, 월요일 회차를 04:00으로 조정하면 월요일 일과만으로 정해 월 04:00.

    앞뒤 날 일과를 섞어 경계(04:30)로 보면 화 04:00으로 하루 밀림(#335 설아 리뷰).
    """
    weekday = Routine(
        wake=time(6, 0), breakfast=time(6, 30), lunch=time(12, 0), dinner=time(18, 30), bedtime=time(23, 0)
    )
    weekend = Routine(
        wake=time(11, 0), breakfast=time(11, 30), lunch=time(13, 0), dinner=time(19, 0), bedtime=time(3, 0)
    )
    routines = Routines(weekday=weekday, weekend=weekend)

    assert routine_day(routines, kst(MONDAY, 4, 29)) == SUNDAY
    assert dose_datetime(routines, MONDAY, time(4, 0)) == kst(MONDAY, 4, 0)


def test_bedtime_later_than_next_wake_starts_day_at_bedtime() -> None:
    """일 취침 06:00이 월 기상 05:30보다 늦으면 월요일은 취침 06:00부터. 일 취침 회차(월 06:00)가 시각 전에 놓침이 되지 않게(#335 설아 리뷰)."""
    weekend = Routine(wake=time(12, 0), breakfast=None, lunch=time(13, 0), dinner=time(19, 0), bedtime=time(6, 0))
    weekday = Routine(
        wake=time(5, 30), breakfast=time(6, 0), lunch=time(12, 0), dinner=time(18, 30), bedtime=time(23, 0)
    )
    routines = Routines(weekday=weekday, weekend=weekend)

    assert routine_day(routines, kst(MONDAY, 5, 59)) == SUNDAY
    assert routine_day(routines, kst(MONDAY, 6, 0)) == MONDAY
    assert dose_datetime(routines, SUNDAY, time(6, 0)) == kst(MONDAY, 6, 0)


def test_first_weekend_day_uses_its_own_boundary() -> None:
    """토요일 취침 03:00 회차는 토요일 일과의 경계(일 07:00) 안 → 일 03:00. 금요일 경계(03:00)를 쓰면 토 03:00(#304 재경 리뷰 2)."""
    routines = Routines(weekend=LATE_WEEKEND)
    assert dose_datetime(routines, SATURDAY, time(3, 0)) == kst(SUNDAY, 3, 0)
    assert dose_datetime(routines, SATURDAY, time(13, 0)) == kst(SATURDAY, 13, 0)


def test_first_weekday_after_weekend_uses_its_own_boundary() -> None:
    """월요일 06:00 회차는 월요일 일과의 하루(월 03:00~화 03:00) 안 → 월 06:00. 일요일 경계(07:00)를 쓰면 화 06:00(#304 재경 리뷰 2)."""
    routines = Routines(weekend=LATE_WEEKEND)
    assert dose_datetime(routines, MONDAY, time(6, 0)) == kst(MONDAY, 6, 0)
    assert dose_datetime(routines, MONDAY, time(0, 30)) == kst(date(2026, 12, 22), 0, 30)


def test_build_intake_logs_keeps_after_midnight_dose_of_today() -> None:
    # 수요일 23:00에 만들면 저녁 식후 00:10 회차는 아직 안 지났으므로 수요일 기록으로 만듦
    logs = build_intake_logs(
        user_id=1,
        prescription_item_id=1,
        dose_text="1정",
        start_date=WEDNESDAY,
        total_days=1,
        slots=[(1, time(8, 0)), (2, time(0, 10))],
        now_kst=kst(WEDNESDAY, 23, 0),
    )

    assert [(log.log_date, log.scheduled_time) for log in logs] == [(WEDNESDAY, time(0, 10))]


def test_build_intake_logs_uses_member_routine_boundary() -> None:
    # 경계 03:30 일과: 목요일 03:10에 만들면 아직 수요일. 수요일 03:20 회차(경계 전 = 목 03:20)는 안 지남
    logs = build_intake_logs(
        user_id=1,
        prescription_item_id=1,
        dose_text="1정",
        start_date=WEDNESDAY,
        total_days=1,
        slots=[(1, time(3, 20))],
        now_kst=kst(THURSDAY, 3, 10),
        routines=Routines(weekday=WEEKDAY),
    )

    assert [(log.log_date, log.scheduled_time) for log in logs] == [(WEDNESDAY, time(3, 20))]


def test_build_intake_logs_uses_weekend_slots_on_saturday_and_sunday() -> None:
    # 금~일 3일: 주말 회차가 있으면 토·일은 주말 시각
    logs = build_intake_logs(
        user_id=1,
        prescription_item_id=1,
        dose_text="1정",
        start_date=FRIDAY,
        total_days=3,
        slots=[(1, time(8, 30))],
        weekend_slots=[(1, time(9, 30))],
        now_kst=kst(FRIDAY, 0, 0),
        routines=Routines(weekday=Routine(), weekend=WEEKEND),
    )

    assert [(log.log_date, log.scheduled_time) for log in logs] == [
        (FRIDAY, time(8, 30)),
        (SATURDAY, time(9, 30)),
        (SUNDAY, time(9, 30)),
    ]


def test_build_intake_logs_without_weekend_slots_uses_weekday_every_day() -> None:
    logs = build_intake_logs(
        user_id=1,
        prescription_item_id=1,
        dose_text="1정",
        start_date=FRIDAY,
        total_days=2,
        slots=[(1, time(8, 30))],
        now_kst=kst(FRIDAY, 0, 0),
    )

    assert [(log.log_date, log.scheduled_time) for log in logs] == [(FRIDAY, time(8, 30)), (SATURDAY, time(8, 30))]


# ---- 직접 조정 경고 (명세 4-10 PATCH /dose-schedules: 같은 기준을 일과 저장 때도 다시 판정) ----
AFTER, BEFORE, BEDTIME = DoseConditionType.AFTER_MEAL, DoseConditionType.BEFORE_MEAL, DoseConditionType.BEDTIME


def test_after_meal_moved_before_meal() -> None:
    assert adjust_warning(DEFAULT_ROUTINE, AFTER, "breakfast", time(7, 50)) == "after_meal_moved_before"
    assert adjust_warning(DEFAULT_ROUTINE, AFTER, "breakfast", time(8, 0)) is None  # 식사 시각은 '전'이 아님
    assert adjust_warning(DEFAULT_ROUTINE, AFTER, "breakfast", time(8, 10)) is None  # 30분이 아니어도 식후면 괜찮음


def test_before_meal_moved_to_meal_time_or_after() -> None:
    assert adjust_warning(DEFAULT_ROUTINE, BEFORE, "lunch", time(12, 30)) == "before_meal_moved_after"
    assert adjust_warning(DEFAULT_ROUTINE, BEFORE, "lunch", time(13, 0)) == "before_meal_moved_after"
    assert adjust_warning(DEFAULT_ROUTINE, BEFORE, "lunch", time(12, 20)) is None


def test_meal_comparison_uses_minutes_from_boundary() -> None:
    # 저녁 18:30 식후를 00:10으로 → 시계로는 더 이르지만 하루 안에서는 식사 뒤
    assert adjust_warning(DEFAULT_ROUTINE, AFTER, "dinner", time(0, 10)) is None
    assert adjust_warning(DEFAULT_ROUTINE, BEFORE, "dinner", time(0, 10)) == "before_meal_moved_after"


def test_order_changed_with_previous_or_next_dose() -> None:
    assert adjust_warning(DEFAULT_ROUTINE, BEDTIME, None, time(18, 0), prev_at=time(19, 0)) == "order_changed"
    assert adjust_warning(DEFAULT_ROUTINE, AFTER, "breakfast", time(13, 0), next_at=time(12, 0)) == "order_changed"
    assert adjust_warning(DEFAULT_ROUTINE, BEDTIME, None, time(22, 0), prev_at=time(19, 0)) is None


def test_meal_warning_comes_before_order_changed() -> None:
    assert adjust_warning(DEFAULT_ROUTINE, AFTER, "breakfast", time(7, 0), prev_at=time(7, 30)) == (
        "after_meal_moved_before"
    )


def test_skipped_meal_has_no_meal_warning() -> None:
    assert adjust_warning(WEEKDAY, AFTER, "breakfast", time(6, 0)) is None  # WEEKDAY는 아침을 먹지 않음
