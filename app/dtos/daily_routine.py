"""생활 일과 요청·응답 (명세 4장 GET·PUT /users/me/daily-routines, REQ-USER-013)."""

import re
from datetime import datetime, time
from typing import Annotated, Literal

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


class DailyRoutinesPreviewRequest(BaseModel):
    routines: RoutinesIn  # PUT의 routines와 같음


class RoutineChange(BaseModel):
    """새 일과로 계산된 시각이나 상태가 바뀌는 회차 하나."""

    schedule_id: int | None  # 주말 일과를 처음 넣어 weekend 행이 아직 없으면 null
    prescription_item_id: int
    drug_name: str
    dose_no: int
    day_type: Literal["weekday", "weekend"]
    timing: str | None
    meal: str | None
    offset_min: int | None
    before_time: str | None  # 지금 쓰는 시각(조정값이 있으면 조정값). 지금 확인 필요면 null
    after_time: str | None  # 새 일과로 계산한 시각. needs_check면 null
    after_status: Literal["ok", "needs_check"]
    reason: Literal["meal_unknown", "meal_skipped", "timing_unknown"] | None
    adjusted_time: str | None  # 저장 뒤에도 남는 직접 조정 시각(use_calculated로 고르지 않으면)
    # 새 계산을 고르면 PUT use_calculated에 넣을 id. 평일 행 조정값을 따르는 weekend 회차(새 행·지워질 행)는 평일 행 id
    use_calculated_id: int | None


class DailyRoutinesPreviewResponse(BaseModel):
    changes: list[RoutineChange]  # 비어 있으면 팝업 없이 바로 PUT
