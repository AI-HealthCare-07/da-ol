"""생활 일과 API (명세 4장 GET·PUT /users/me/daily-routines, REQ-USER-013). 명세·구현: 민정

회원 API(user_routers.py)와 주소 앞부분이 같지만, 2차 기능이라 파일을 나눴습니다.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from tortoise.transactions import in_transaction

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.daily_routine import (
    DailyRoutinesPreviewRequest,
    DailyRoutinesPreviewResponse,
    DailyRoutinesPutRequest,
    DailyRoutinesResponse,
    DailyRoutinesSaved,
)
from app.models.users import User
from app.services import daily_routine_service, routine_schedule

daily_routine_router = APIRouter(prefix="/users/me/daily-routines", tags=["users"])


@daily_routine_router.get("", response_model=DailyRoutinesResponse, status_code=status.HTTP_200_OK)
async def get_daily_routines(user: Annotated[User, Depends(get_request_user)]) -> DailyRoutinesResponse:
    """생활 일과 조회 (USER-013, E-2). 입력 전이면 404가 아니라 기본 일과 + `uses_default_routine: true`."""
    return await daily_routine_service.get_daily_routines(None, user.id)


@daily_routine_router.put("", response_model=DailyRoutinesSaved, status_code=status.HTTP_200_OK)
async def put_daily_routines(
    body: DailyRoutinesPutRequest, user: Annotated[User, Depends(get_request_user)]
) -> DailyRoutinesSaved:
    """생활 일과 저장 (USER-013·MED-011, E-2). 보낸 내용으로 전체를 바꿉니다."""
    try:
        async with in_transaction() as conn:
            return await daily_routine_service.save_daily_routines(conn, user.id, body)
    except daily_routine_service.DailyRoutineValidationError as e:
        raise _validation_error(e) from None


@daily_routine_router.post("/preview", response_model=DailyRoutinesPreviewResponse, status_code=status.HTTP_200_OK)
async def preview_daily_routines(
    body: DailyRoutinesPreviewRequest, user: Annotated[User, Depends(get_request_user)]
) -> DailyRoutinesPreviewResponse:
    """일과를 저장하기 전 바뀌는 복용 시각 (MED-011, E-2 변경 전후 팝업). DB를 바꾸지 않습니다."""
    try:
        return await routine_schedule.preview_daily_routines(None, user.id, body.routines)
    except daily_routine_service.DailyRoutineValidationError as e:
        raise _validation_error(e) from None


def _validation_error(e: daily_routine_service.DailyRoutineValidationError) -> AppError:
    return AppError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.VALIDATION_ERROR,
        VALIDATION_MESSAGE,
        extra={"fields": e.fields},
    )
