"""PATCH /dose-conditions/{condition_id} 요청·응답 (명세 6장). 담당: 채민"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.exceptions import UserMessageError

# 1차에 고를 수 있는 조건은 직접 입력(MED-001)과 같음. 식간·공복·n시간 간격은 2차, 필요시는 약 단위라 여기서 안 바꿈
PickTiming = Literal["after_meal", "before_meal", "bedtime"]
PickMeal = Literal["breakfast", "lunch", "dinner"]
DoseReason = Literal["meal_unknown", "timing_unknown", "meal_skipped"]


class DoseConditionUpdateRequest(BaseModel):
    """바꿀 칸만 보냅니다. 보내지 않은 칸은 저장된 값을 그대로 둡니다(부분 수정)."""

    model_config = ConfigDict(extra="ignore")

    timing: PickTiming | None = None
    meal: PickMeal | None = None
    offset_min: int | None = Field(default=None, ge=0, le=120)

    @field_validator("timing")
    @classmethod
    def _timing_not_null(cls, value: str | None) -> str | None:
        # 보낸 경우에만 불림. 고른 조건을 다시 '모름'으로 돌리지는 않음
        if value is None:
            raise UserMessageError("복용법을 골라 주세요")
        return value


class DoseConditionUpdated(BaseModel):
    condition_id: int
    prescription_item_id: int
    dose_no: int
    meal: str | None
    timing: str | None
    offset_min: int | None
    parsed_by: str
    needs_confirm: bool
    dose_time: str | None  # "08:30". 확인이 남았으면 None
    remaining_to_confirm: int  # 같은 처방에서 아직 확인이 필요한 회차 수(meal_skipped 회차는 빠짐)
    reason: DoseReason | None  # dose_time이 없는 이유. meal_skipped면 needs_confirm false(설아 디코 답 [5])
