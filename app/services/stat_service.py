"""복약 통계 (명세 7-D GET /stats/me, REQ-MED-021). 담당: 채민

intake_logs·daily_flowers를 읽기만 합니다(새 테이블 없음). 순응도·날짜 칸 규칙은 내 화단(garden_service)과 같습니다.
"""

import calendar
from datetime import date, datetime, time, timedelta
from fractions import Fraction

from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.expressions import Q
from tortoise.functions import Count

from app.core import config
from app.dtos.garden import AdherenceWindow, DayState, GardenDay
from app.dtos.stat import (
    MonthAdherence,
    MonthStats,
    StatDay,
    StatPeriod,
    StatsResponse,
    TimeSlot,
    TimeSlotStat,
    Weekday,
    WeekStats,
    YearStats,
)
from app.models.enums import DoseConditionType, IntakeStatus, MealType
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.services.daily_routine_service import routine_today
from app.services.garden_service import adherence_window, day_state, month_days

SLOTS: tuple[TimeSlot, ...] = ("morning", "lunch", "dinner", "bedtime")
WEEKDAYS: tuple[Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEK_DAYS = 7

MEAL_SLOTS: dict[MealType, TimeSlot] = {
    MealType.BREAKFAST: "morning",
    MealType.LUNCH: "lunch",
    MealType.DINNER: "dinner",
}
MIN_MISSES = 2  # 한 번 놓친 것으로 '자주 놓친다'고 하지 않음
# 끼니·취침 전이 아닌 회차(식간·n시간 간격·조건 없음)는 복용 시각으로 나눕니다. 새벽은 일과 기준 하루의 끝이라 취침 전.
MORNING_FROM, LUNCH_FROM, DINNER_FROM, BEDTIME_FROM = time(4, 0), time(11, 0), time(16, 0), time(21, 0)


def time_slot(
    condition_type: DoseConditionType | None, meal: MealType | None, scheduled_time: time | None
) -> TimeSlot | None:
    """기록 한 건의 시간대. 취침 전 조건 → 끼니 → 복용 시각 순서로 정하고, 다 없으면 None(시간대 셈에서만 뺌)."""
    if condition_type == DoseConditionType.BEDTIME:
        return "bedtime"
    if meal is not None:
        return MEAL_SLOTS[meal]
    if scheduled_time is None:
        return None
    if MORNING_FROM <= scheduled_time < LUNCH_FROM:
        return "morning"
    if LUNCH_FROM <= scheduled_time < DINNER_FROM:
        return "lunch"
    if DINNER_FROM <= scheduled_time < BEDTIME_FROM:
        return "dinner"
    return "bedtime"


def most_missed_slot(slots: list[TimeSlotStat]) -> TimeSlot | None:
    """놓친 횟수가 MIN_MISSES 이상인 시간대 중 순응도(반올림 전 비율)가 가장 낮은 것. 같으면 앞선 시간대, 없으면 None.

    slots는 아침 → 점심 → 저녁 → 취침 전 순서로 받습니다(min은 같은 값이면 먼저 나온 것을 고름).
    """
    candidates = [s for s in slots if s.adherence.scheduled_count - s.adherence.taken_count >= MIN_MISSES]
    if not candidates:
        return None
    return min(candidates, key=lambda s: Fraction(s.adherence.taken_count, s.adherence.scheduled_count)).slot


def longest_run(states: list[DayState]) -> int:
    """날짜순 칸 상태에서 꽃이 이어진 최장 일수. 빈 흙(soil)에서만 끊고 빈 칸(empty: 예정 없음·오늘 미완·미래)은 건너뜁니다."""
    best = run = 0
    for state in states:
        if state == "flower":
            run += 1
            best = max(best, run)
        elif state == "soil":
            run = 0
    return best


Counts = dict[date, tuple[int, int]]  # 날짜 → (복용 완료, 예정)


async def daily_counts(conn: BaseDBAsyncClient | None, user_id: int, start: date, end: date) -> Counts:
    """start ~ end(포함) 날짜별 (복용 완료, 예정). 필요시 약 제외, 지난날 pending은 안 먹은 것으로 셈(조회만)."""
    rows = await (
        IntakeLog.filter(user_id=user_id, log_date__gte=start, log_date__lte=end, is_as_needed=False)
        .using_db(conn)
        .annotate(total=Count("id"), done=Count("id", _filter=Q(status=IntakeStatus.TAKEN)))
        .group_by("log_date")
        .values("log_date", "total", "done")
    )
    return {row["log_date"]: (row["done"], row["total"]) for row in rows}


def sum_window(counts: Counts, start: date, end: date) -> AdherenceWindow:
    """start ~ end(포함) 순응도. end < start면 예정 0건 → percent None."""
    picked = [counts.get(start + timedelta(days=i), (0, 0)) for i in range((end - start).days + 1)]
    return adherence_window(sum(done for done, _ in picked), sum(total for _, total in picked))


async def _week(conn: BaseDBAsyncClient | None, user_id: int, today: date) -> WeekStats:
    start, end = today - timedelta(days=WEEK_DAYS), today - timedelta(days=1)
    counts = await daily_counts(conn, user_id, start, end)
    logs = await (
        IntakeLog.filter(user_id=user_id, log_date__gte=start, log_date__lte=end, is_as_needed=False)
        .using_db(conn)
        .values("scheduled_time", "status", "dose_condition__condition_type", "dose_condition__meal")
    )
    slot_counts = {slot: [0, 0] for slot in SLOTS}  # 복용 완료, 예정
    for log in logs:
        slot = time_slot(log["dose_condition__condition_type"], log["dose_condition__meal"], log["scheduled_time"])
        if slot is None:
            continue
        slot_counts[slot][0] += log["status"] == IntakeStatus.TAKEN
        slot_counts[slot][1] += 1
    time_slots = [TimeSlotStat(slot=slot, adherence=adherence_window(*slot_counts[slot])) for slot in SLOTS]
    days = [start + timedelta(days=i) for i in range(WEEK_DAYS)]
    return WeekStats(
        start=start,
        end=end,
        adherence=sum_window(counts, start, end),
        days=[StatDay(date=d, weekday=WEEKDAYS[d.weekday()], adherence=sum_window(counts, d, d)) for d in days],
        time_slots=time_slots,
        most_missed_slot=most_missed_slot(time_slots),
    )


async def bloom_summary(conn: BaseDBAsyncClient | None, user_id: int, start: date, end: date) -> tuple[set[date], str]:
    """기간의 개화일과 대표 꽃. 횟수, 현재 가격, 최근 개화일 순으로 비교합니다."""
    rows = (
        await DailyFlower.filter(user_id=user_id, log_date__gte=start, log_date__lte=end)
        .using_db(conn)
        .values_list("log_date", "flower_type__code", "flower_type__price_points")
    )
    days: set[date] = set()
    ranks: dict[str, tuple[int, int, date]] = {}
    for day, code, price in rows:
        days.add(day)
        code = code or "daisy"
        count, _, latest = ranks.get(code, (0, 0, day))
        ranks[code] = (count + 1, price or 0, max(day, latest))

    return days, max(ranks, key=ranks.__getitem__, default="daisy")


def states(days: list[date], today: date, counts: Counts, bloomed: set[date]) -> list[DayState]:
    """날짜 칸 상태 (내 화단 day_state와 같은 규칙)."""
    return [day_state(d, today, bloomed=d in bloomed, has_scheduled=counts.get(d, (0, 0))[1] > 0) for d in days]


async def _month(conn: BaseDBAsyncClient | None, user_id: int, today: date) -> MonthStats:
    days = month_days(today)
    yesterday = today - timedelta(days=1)
    counts = await daily_counts(conn, user_id, days[0], yesterday)
    bloomed, representative = await bloom_summary(conn, user_id, days[0], today)
    return MonthStats(
        representative_flower_code=representative,
        month=today.strftime("%Y-%m"),
        adherence=sum_window(counts, days[0], yesterday),
        flower_count=len(bloomed),
        longest_flower_run=longest_run(states(days, today, counts, bloomed)),
    )


async def _year(conn: BaseDBAsyncClient | None, user_id: int, today: date) -> YearStats:
    first, last = date(today.year, 1, 1), date(today.year, 12, 31)
    yesterday = today - timedelta(days=1)
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    counts = await daily_counts(conn, user_id, first, yesterday)
    bloomed, representative = await bloom_summary(conn, user_id, first, today)
    months = []
    for m in range(1, 13):
        start = date(today.year, m, 1)
        end = min(date(today.year, m, calendar.monthrange(today.year, m)[1]), yesterday)
        months.append(MonthAdherence(month=start.strftime("%Y-%m"), adherence=sum_window(counts, start, end)))
    return YearStats(
        representative_flower_code=representative,
        year=today.year,
        days=[GardenDay(date=d, state=s) for d, s in zip(days, states(days, today, counts, bloomed), strict=True)],
        months=months,
    )


async def get_stats(
    conn: BaseDBAsyncClient | None, user_id: int, period: StatPeriod, *, now: datetime | None = None
) -> StatsResponse:
    """고른 기간의 복약 통계. 조회만 하므로 conn은 None이어도 됩니다(API는 트랜잭션 없이 부름). now는 테스트용(KST).

    오늘은 회원 일과의 날짜 경계 기준입니다(routine_today(), 명세 4-10). 내 화단과 같은 기준이라 일주일 순응도가 같습니다.
    """
    today = await routine_today(conn, user_id, now or datetime.now(tz=config.TIMEZONE))
    week = await _week(conn, user_id, today) if period == "week" else None
    month = await _month(conn, user_id, today) if period == "month" else None
    year = await _year(conn, user_id, today) if period == "year" else None
    return StatsResponse(period=period, today=today, week=week, month=month, year=year)
