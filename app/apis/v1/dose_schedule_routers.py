"""복용 시각 직접 조정 API (명세 4-10 PATCH /dose-schedules/{schedule_id}, REQ-MED-010). 명세·구현: 민정"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.dose_schedule import DoseScheduleAdjusted, DoseScheduleAdjustRequest
from app.models.users import User
from app.services.dose_schedule_service import (
    DoseScheduleNotFoundError,
    DoseScheduleValidationError,
    adjust_dose_schedule,
)

dose_schedule_router = APIRouter(prefix="/dose-schedules", tags=["prescriptions"])


@dose_schedule_router.patch("/{schedule_id}", response_model=DoseScheduleAdjusted, status_code=status.HTTP_200_OK)
async def patch_dose_schedule(
    schedule_id: int, body: DoseScheduleAdjustRequest, user: Annotated[User, Depends(get_request_user)]
) -> DoseScheduleAdjusted:
    """복용 시각 직접 조정 (MED-010, A-2·C-2). 경고가 있어도 저장하고 `warning`으로 알려 줍니다. `null`이면 조정을 지움."""
    try:
        return await adjust_dose_schedule(user.id, schedule_id, body.adjusted_time)
    except DoseScheduleNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "복용 시간을 찾을 수 없어요") from None
    except DoseScheduleValidationError as e:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": e.fields},
        ) from None
