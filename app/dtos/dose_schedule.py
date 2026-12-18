"""PATCH /dose-schedules/{schedule_id} 요청·응답 (명세 4-10, REQ-MED-010). 담당: 민정"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.dtos.daily_routine import OptionalHhMm

AdjustWarning = Literal["after_meal_moved_before", "before_meal_moved_after", "order_changed"]


class DoseScheduleAdjustRequest(BaseModel):
    """`adjusted_time`은 꼭 보냅니다. `null`이면 조정을 지우고 계산된 시각으로 돌아갑니다."""

    model_config = ConfigDict(extra="ignore")

    adjusted_time: OptionalHhMm  # 생활 일과와 같은 "HH:MM"만(초·시간대·한 자리 시는 422, #310 재경 리뷰 3)


class DoseScheduleAdjusted(BaseModel):
    schedule_id: int
    prescription_item_id: int
    dose_no: int
    day_type: Literal["weekday", "weekend"]
    applies_to: list[Literal["weekday", "weekend"]]  # 주말 일과가 없으면 평일 행이 주말에도 쓰임
    adjusted_time: str | None  # "08:00". 조정이 없으면 None
    dose_time: str  # 쓰는 시각 = adjusted_time ?? calculated_time
    warning: AdjustWarning | None
    applies_from: date | None  # 새 시각이 처음 쓰이는 log_date(다시 만든 기록 기준). 남은 기록이 없으면 None
    visit_question_added: bool  # 경고가 있어 진료 준비 질문(time_adjusted)이 있음
