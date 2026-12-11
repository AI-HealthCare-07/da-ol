"""내 화단 응답 모양 (명세 7-A GET /gardens/me). 담당: 채민(날짜 칸·순응도), 재경(연속 기록)

날짜 칸은 REQ-MED-006·019, 순응도는 REQ-MED-006. 연속 기록(REQ-MED-018)·포인트(REQ-MED-022)는 각 담당이 칸을 더합니다.
"""

import datetime as dt
from typing import Literal

from pydantic import BaseModel

DayState = Literal["flower", "soil", "empty"]  # 꽃 / 빈 흙(다 못 먹은 지난날) / 빈 칸(예정 없음·오늘·미래)


class GardenDay(BaseModel):
    date: dt.date
    state: DayState


class AdherenceWindow(BaseModel):
    """순응도 = 복용 완료 횟수 ÷ 복용 예정 횟수 × 100 (필요시 약 제외). 예정이 0건이면 percent = null."""

    percent: int | None
    taken_count: int
    scheduled_count: int


class Adherence(BaseModel):
    last_7_days: AdherenceWindow  # 어제까지 7일
    last_30_days: AdherenceWindow  # 어제까지 30일


class GardenResponse(BaseModel):
    month: str  # "2026-12"
    today: dt.date
    days: list[GardenDay]  # 이번 달 1일 ~ 말일
    adherence: Adherence
