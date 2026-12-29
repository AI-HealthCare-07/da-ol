"""내 화단 조회·최장 연속 기록 갱신 (명세 7-A GET /gardens/me, REQ-MED-006·018 · 화단 앨범 REQ-MED-020).
담당: 채민(날짜 칸·순응도), 재경(연속 기록)

get_garden()은 intake_logs·daily_flowers를 읽기만 합니다(상태 바꾸기·커밋 없음).
update_longest_streak()는 judge_flower()가 회원 행을 잠근 트랜잭션 안에서 부릅니다(커밋 없음).
"""

import calendar
import re
from datetime import date, datetime, timedelta

from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.expressions import Q
from tortoise.functions import Count

from app.core import config
from app.dtos.garden import Adherence, AdherenceWindow, DayState, GardenDay, GardenResponse
from app.models.enums import IntakeStatus
from app.models.garden import DailyFlower, GardenProfile
from app.models.intake import IntakeLog
from app.services import point_service
from app.services.daily_routine_service import routine_today

WINDOW_7 = 7
WINDOW_30 = 30
MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class GardenMonthOutOfRangeError(ValueError):
    """month가 YYYY-MM 형식이 아니거나, 가입한 달 ~ 이번 달 밖 (라우터가 VALIDATION_ERROR로 바꿈)."""


def parse_month(text: str) -> date:
    """'2026-11' → 2026-11-01. 형식이 틀리면 GardenMonthOutOfRangeError."""
    if not MONTH_PATTERN.fullmatch(text):
        raise GardenMonthOutOfRangeError(text)
    return date(int(text[:4]), int(text[5:]), 1)


def shift_month(first: date, months: int) -> date:
    """달의 1일을 months만큼 앞뒤로 옮김."""
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def month_days(day: date) -> list[date]:
    """day가 속한 달의 1일 ~ 말일."""
    last = calendar.monthrange(day.year, day.month)[1]
    return [day.replace(day=d) for d in range(1, last + 1)]


def day_state(d: date, today: date, *, bloomed: bool, has_scheduled: bool) -> DayState:
    """꽃이 피었으면 flower, 지난날에 예정(필요시 약 제외)이 있었는데 꽃이 없으면 soil, 나머지(오늘·미래 포함)는 empty."""
    if bloomed:
        return "flower"
    if d < today and has_scheduled:
        return "soil"
    return "empty"


def adherence_window(taken: int, scheduled: int) -> AdherenceWindow:
    """percent는 0.5 올림 정수. 예정이 0건이면 None(화면은 '기록이 없어요').

    한 번이라도 놓쳤으면 올림으로 100%가 되지 않게 99에서 멈춥니다(예: 209/210 → 99).
    """
    if scheduled == 0:
        return AdherenceWindow(percent=None, taken_count=taken, scheduled_count=scheduled)
    percent = (taken * 200 + scheduled) // (scheduled * 2)
    if taken < scheduled:
        percent = min(percent, 99)
    return AdherenceWindow(percent=percent, taken_count=taken, scheduled_count=scheduled)


def calculate_streak(
    today: date,
    counts: dict[date, tuple[int, int]],
    *,
    rest_days: set[date] | frozenset[date] = frozenset(),
) -> int:
    """어제(오늘 이미 다 먹었으면 오늘 포함)까지 이어진 연속 복용 완료 일수(명세 7-A, REQ-MED-018).

    - 복용 예정이 없는 날(counts에 없거나 total == 0, 필요시 약만 있는 날 포함)과 쉼표 날(rest_days)은
      연속을 끊지 않고 건너뛰며, 일수에는 더하지 않습니다.
    - 오늘(today)은 아직 안 끝나서 미완료여도 끊지 않고 건너뜁니다.
    - 예정이 있었는데 다 먹지 못한 지난날(done < total)을 만나면 멈춥니다. 기록이 없으면 0.
    """
    if not counts:
        return 0

    streak = 0
    cursor = today
    earliest = min(counts)

    while cursor >= earliest:
        if cursor in rest_days:
            cursor -= timedelta(days=1)
            continue
        done, total = counts.get(cursor, (0, 0))
        if total == 0:
            cursor -= timedelta(days=1)
            continue
        if done == total:
            streak += 1
        elif cursor < today:
            break
        cursor -= timedelta(days=1)

    return streak


def calculate_longest_streak(
    today: date,
    counts: dict[date, tuple[int, int]],
    *,
    rest_days: set[date] | frozenset[date] = frozenset(),
) -> int:
    """today 이하 기록에서 최장 연속 복용 완료 일수(명세 7-A, REQ-MED-018).

    - 복용 예정이 없는 날(counts에 없거나 total == 0, 필요시 약만 있는 날 포함)과 쉼표 날(rest_days)은
      연속을 끊지 않고 건너뛰며, 일수에는 더하지 않습니다.
    - 오늘(today)은 아직 안 끝나서 미완료여도 끊지 않고 건너뜁니다.
    - 예정이 있었는데 다 먹지 못한 지난날(done < total)을 만나면 현재 연속을 0으로 초기화합니다. 기록이 없으면 0.
    """
    if not counts:
        return 0

    longest = 0
    current = 0
    for log_date in sorted(counts):
        if log_date > today or log_date in rest_days:
            continue
        done, total = counts[log_date]
        if total == 0:
            continue
        if done == total:
            current += 1
            if current > longest:
                longest = current
        elif log_date < today:
            current = 0

    return longest


async def _load_streak_data(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    today: date,
) -> tuple[dict[date, tuple[int, int]], set[date]]:
    """today 이하 전체를 날짜별로 1회 집계하고 쉼표 날짜를 함께 조회합니다(필요시 약 제외)."""
    rows = await (
        IntakeLog.filter(user_id=user_id, log_date__lte=today, is_as_needed=False)
        .using_db(conn)
        .annotate(total=Count("id"), done=Count("id", _filter=Q(status=IntakeStatus.TAKEN)))
        .group_by("log_date")
        .values("log_date", "total", "done")
    )
    counts: dict[date, tuple[int, int]] = {row["log_date"]: (row["done"], row["total"]) for row in rows}
    rest_days = set(
        await DailyFlower.filter(user_id=user_id, log_date__lte=today, is_rest_day=True)
        .using_db(conn)
        .values_list("log_date", flat=True)
    )
    return counts, rest_days


async def update_longest_streak(
    conn: BaseDBAsyncClient,
    user_id: int,
    *,
    today: date,
) -> int:
    """today 이하 복용 기록 기준으로 garden_profiles.longest_streak을 전체 재계산해 저장합니다.

    - 체크 완료뿐 아니라 취소·과거 수정·처방 변경으로 최장 기록이 줄어드는 경우도 반영합니다.
    - 커밋하지 않습니다. 부르는 쪽(judge_flower())이 회원 행을 잠근 트랜잭션 안에서 부릅니다.
    - 프로필 행이 없고 계산값이 0이면 행을 새로 만들지 않습니다.
    """
    counts, rest_days = await _load_streak_data(conn, user_id, today)
    longest = calculate_longest_streak(today, counts, rest_days=rest_days)

    profile = await GardenProfile.filter(user_id=user_id).using_db(conn).first()
    if profile is None:
        if longest == 0:
            return 0
        await GardenProfile.create(user_id=user_id, longest_streak=longest, using_db=conn)
        return longest

    if profile.longest_streak != longest:
        profile.longest_streak = longest
        await profile.save(using_db=conn, update_fields=["longest_streak", "updated_at"])
    return longest


async def get_garden(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    *,
    joined_at: datetime,
    month: str | None = None,
    now: datetime | None = None,
) -> GardenResponse:
    """보는 달(기본 이번 달) 날짜 칸 + 어제까지 7일·30일 순응도 + 연속 기록(streak).

    - month('YYYY-MM')는 가입한 달(joined_at의 KST 달) ~ 이번 달만 됩니다(화단 앨범, MED-020).
      형식이 틀리거나 범위 밖이면 GardenMonthOutOfRangeError. month를 생략하면 에러가 나지 않습니다.
    - 순응도와 streak은 보는 달과 상관없이 늘 today 기준입니다.
    - 조회만 하므로 conn은 None이어도 됩니다(기본 연결, API는 트랜잭션 없이 부름).
    - 날짜 칸·순응도는 어제까지만 쓰며, 오늘(today) 집계는 streak(오늘 다 먹었는지) 판단에만 씁니다.
    - 필요시 약 기록(is_as_needed)은 빼고 셉니다(홈 _week와 같은 기준).
    - 지난날 pending은 안 먹은 것으로 세지만 missed로 바꾸지 않습니다(조회만).
    - 오늘은 회원 일과의 날짜 경계 기준입니다(routine_today(), 명세 4-10). now를 넣으면 그 시각 기준(테스트용).
    """
    today = await routine_today(conn, user_id, now or datetime.now(tz=config.TIMEZONE))
    this_month = today.replace(day=1)
    if joined_at.tzinfo is None:
        joined_at = joined_at.replace(tzinfo=config.TIMEZONE)
    joined_month = joined_at.astimezone(config.TIMEZONE).date().replace(day=1)
    view = this_month
    if month is not None:
        view = parse_month(month)
        if not joined_month <= view <= this_month:
            raise GardenMonthOutOfRangeError(month)
    days = month_days(view)

    # streak은 보는 달·30일을 넘어 이어질 수 있으므로 today 이하 전체를 날짜별로 1회 집계합니다.
    counts, rest_days = await _load_streak_data(conn, user_id, today)
    bloomed: dict[date, str | None] = dict(
        await DailyFlower.filter(user_id=user_id, log_date__gte=days[0], log_date__lte=days[-1])
        .using_db(conn)
        .values_list("log_date", "flower_type__code")
    )  # 날짜 → 꽃 종류(기본 꽃 None)

    def window(size: int) -> AdherenceWindow:
        picked = [counts.get(today - timedelta(days=i), (0, 0)) for i in range(1, size + 1)]
        return adherence_window(sum(done for done, _ in picked), sum(total for _, total in picked))

    return GardenResponse(
        month=view.strftime("%Y-%m"),
        today=today,
        prev_month=shift_month(view, -1).strftime("%Y-%m") if view > joined_month else None,
        next_month=shift_month(view, 1).strftime("%Y-%m") if view < this_month else None,
        streak=calculate_streak(today, counts, rest_days=rest_days),
        point_balance=await point_service.get_point_balance(conn, user_id),
        days=[
            GardenDay(
                date=d,
                state=day_state(d, today, bloomed=d in bloomed, has_scheduled=counts.get(d, (0, 0))[1] > 0),
                flower_code=bloomed.get(d),
            )
            for d in days
        ],
        adherence=Adherence(last_7_days=window(WINDOW_7), last_30_days=window(WINDOW_30)),
    )
