"""복약 통계 응답 모양 (명세 7-D GET /stats/me, REQ-MED-021). 담당: 채민

순응도(AdherenceWindow)·날짜 칸(GardenDay)은 내 화단(7-A)과 같은 모양을 씁니다.
"""

import datetime as dt
from typing import Literal

from pydantic import BaseModel

from app.dtos.garden import AdherenceWindow, GardenDay

StatPeriod = Literal["week", "month", "year"]
TimeSlot = Literal["morning", "lunch", "dinner", "bedtime"]  # 아침 / 점심 / 저녁 / 취침 전
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class TimeSlotStat(BaseModel):
    slot: TimeSlot
    adherence: AdherenceWindow


class StatDay(BaseModel):
    date: dt.date
    weekday: Weekday
    adherence: AdherenceWindow


class WeekStats(BaseModel):
    """어제까지 7일. adherence는 내 화단 last_7_days와 같은 값."""

    start: dt.date
    end: dt.date
    adherence: AdherenceWindow
    days: list[StatDay]  # 7개, 날짜 오름차순
    time_slots: list[TimeSlotStat]  # 항상 4개, 아침 → 점심 → 저녁 → 취침 전
    most_missed_slot: TimeSlot | None  # 2회 이상 놓친 시간대 중 순응도 최저


class MonthStats(BaseModel):
    representative_flower_code: str
    month: str  # "2026-12"
    adherence: AdherenceWindow  # 1일 ~ 어제
    flower_count: int  # 오늘 핀 꽃 포함
    longest_flower_run: int  # 그달 안 최장 연속 (예정 없는 날은 건너뜀)


class MonthAdherence(BaseModel):
    month: str  # "2026-01"
    adherence: AdherenceWindow  # 이번 달 이후는 percent = null


class YearStats(BaseModel):
    representative_flower_code: str
    year: int
    days: list[GardenDay]  # 올해 1/1 ~ 12/31, 잔디 그래프
    months: list[MonthAdherence]  # 12개


class StatsResponse(BaseModel):
    """고른 기간 칸 하나만 값이 있고 나머지 둘은 null."""

    period: StatPeriod
    today: dt.date
    week: WeekStats | None
    month: MonthStats | None
    year: YearStats | None
