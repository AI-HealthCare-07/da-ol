"""생활 일과 요청·응답 (명세 4장 GET·PUT /users/me/daily-routines, REQ-USER-013)."""

import re
from datetime import datetime, time
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field

from app.core.exceptions import UserMessageError
from app.services.daily_routine import Routine

_HH_MM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _parse_hh_mm(value: object) -> object:
    """ "HH:MM"만 받습니다("6:30", "24:00", 초가 붙은 값은 422)."""
    if value is None:
        return None
    if not isinstance(value, str) or not _HH_MM.match(value):
        raise UserMessageError("시각은 07:00처럼 입력해 주세요")
    return time.fromisoformat(value)


HhMm = Annotated[time, BeforeValidator(_parse_hh_mm)]
OptionalHhMm = Annotated[time | None, BeforeValidator(_parse_hh_mm)]


class RoutineTimesIn(BaseModel):
    """하루 일과. 끼니 null = '먹지 않음'. 칸은 모두 보내야 합니다(빠뜨린 끼니를 '먹지 않음'으로 잘못 저장하지 않게)."""

    wake_time: HhMm
    breakfast_time: OptionalHhMm
    lunch_time: OptionalHhMm
    dinner_time: OptionalHhMm
    sleep_time: HhMm

    def to_routine(self) -> Routine:
        return Routine(
            wake=self.wake_time,
            breakfast=self.breakfast_time,
            lunch=self.lunch_time,
            dinner=self.dinner_time,
            bedtime=self.sleep_time,
        )


class RoutinesIn(BaseModel):
    weekday: RoutineTimesIn
    weekend: RoutineTimesIn | None  # null이면 주말 행을 지우고 주말에도 평일 값을 씀


class DailyRoutinesPutRequest(BaseModel):
    routines: RoutinesIn
    use_calculated: list[int] = Field(default_factory=list)  # 직접 조정 대신 새 계산값을 쓸 schedule_id (7장에서 씀)


def _hh_mm(value: time | None) -> str | None:
    return value.strftime("%H:%M") if value else None


class RoutineTimesOut(BaseModel):
    wake_time: str  # "06:30"
    breakfast_time: str | None
    lunch_time: str | None
    dinner_time: str | None
    sleep_time: str

    @classmethod
    def from_routine(cls, routine: Routine) -> "RoutineTimesOut":
        return cls(
            wake_time=routine.wake.strftime("%H:%M"),
            breakfast_time=_hh_mm(routine.breakfast),
            lunch_time=_hh_mm(routine.lunch),
            dinner_time=_hh_mm(routine.dinner),
            sleep_time=routine.bedtime.strftime("%H:%M"),
        )


class RoutinesOut(BaseModel):
    weekday: RoutineTimesOut
    weekend: RoutineTimesOut | None


class DailyRoutinesResponse(BaseModel):
    uses_default_routine: bool  # 저장한 일과가 없으면 true(weekday에 기본 일과)
    routines: RoutinesOut
    updated_at: datetime | None  # KST. 입력 전이면 null


class DailyRoutinesSaved(DailyRoutinesResponse):
    changed_count: int  # 시각·상태가 바뀐 회차 수
