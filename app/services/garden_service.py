"""내 화단 조회 (명세 7-A GET /gardens/me, REQ-MED-006 · 화단 앨범 REQ-MED-020). 담당: 채민

intake_logs·daily_flowers를 읽기만 합니다(새 테이블 없음, 상태 바꾸기·커밋 없음).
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
from app.models.garden import DailyFlower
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


async def get_garden(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    *,
    joined_at: datetime,
    month: str | None = None,
    now: datetime | None = None,
) -> GardenResponse:
    """보는 달(기본 이번 달) 날짜 칸 + 어제까지 7일·30일 순응도. 쿼리는 날짜별 집계 한 번 + 꽃 조회 한 번.

    - month('YYYY-MM')는 가입한 달(joined_at의 KST 달) ~ 이번 달만 됩니다(화단 앨범, MED-020).
      형식이 틀리거나 범위 밖이면 GardenMonthOutOfRangeError. month를 생략하면 에러가 나지 않습니다.
    - 순응도는 보는 달과 상관없이 늘 어제까지 7일·30일입니다.

    - 조회만 하므로 conn은 None이어도 됩니다(기본 연결, API는 트랜잭션 없이 부름).
    - 기록은 어제까지만 읽습니다. 오늘·미래 칸은 기록과 상관없이 꽃이 없으면 빈 칸이기 때문입니다.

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

    # 보는 달 + 어제까지 30일만 읽음(먼 달을 봐도 그 사이 달은 읽지 않음)
    in_view = Q(log_date__gte=days[0], log_date__lte=days[-1])
    in_window = Q(log_date__gte=today - timedelta(days=WINDOW_30))
    rows = await (
        IntakeLog.filter(in_view | in_window, user_id=user_id, log_date__lt=today, is_as_needed=False)
        .using_db(conn)
        .annotate(total=Count("id"), done=Count("id", _filter=Q(status=IntakeStatus.TAKEN)))
        .group_by("log_date")
        .values("log_date", "total", "done")
    )
    counts: dict[date, tuple[int, int]] = {row["log_date"]: (row["done"], row["total"]) for row in rows}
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
