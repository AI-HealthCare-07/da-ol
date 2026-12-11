"""내 화단 조회 (명세 7-A GET /gardens/me, REQ-MED-006). 담당: 채민

intake_logs·daily_flowers를 읽기만 합니다(새 테이블 없음, 상태 바꾸기·커밋 없음).
"""

import calendar
from datetime import date

from app.dtos.garden import AdherenceWindow, DayState


def month_days(today: date) -> list[date]:
    """today가 속한 달의 1일 ~ 말일."""
    last = calendar.monthrange(today.year, today.month)[1]
    return [today.replace(day=d) for d in range(1, last + 1)]


def day_state(d: date, today: date, *, bloomed: bool, has_scheduled: bool) -> DayState:
    """꽃이 피었으면 flower, 지난날에 예정(필요시 약 제외)이 있었는데 꽃이 없으면 soil, 나머지(오늘·미래 포함)는 empty."""
    if bloomed:
        return "flower"
    if d < today and has_scheduled:
        return "soil"
    return "empty"


def adherence_window(taken: int, scheduled: int) -> AdherenceWindow:
    """percent는 0.5 올림 정수. 예정이 0건이면 None(화면은 '기록이 없어요')."""
    percent = None if scheduled == 0 else (taken * 200 + scheduled) // (scheduled * 2)
    return AdherenceWindow(percent=percent, taken_count=taken, scheduled_count=scheduled)

