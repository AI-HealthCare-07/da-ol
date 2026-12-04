"""복용 기록 API (명세 4장). 담당: 민정"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from tortoise.transactions import in_transaction

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.intake import DailyIntakes, IntakeUpdated, IntakeUpdateRequest
from app.dtos.users import kst_today
from app.models.users import User
from app.services import intake_service

intake_router = APIRouter(prefix="/intakes", tags=["intakes"])


@intake_router.get("", response_model=DailyIntakes, status_code=status.HTTP_200_OK)
async def get_daily_intakes(
    user: Annotated[User, Depends(get_request_user)],
    target_date: Annotated[date | None, Query(alias="date", description="YYYY-MM-DD, 생략하면 오늘(KST)")] = None,
) -> DailyIntakes:
    """날짜별 복용 기록, 조회 오늘−6일 ~ 오늘·수정 오늘−3일 ~ 오늘 (MED-005·016, A-2). 구현: 민정

    지난 날짜 `pending` → `missed`를 바꾸므로 조회 API지만 커밋합니다(명세 4장 비고).
    """
    try:
        async with in_transaction() as conn:
            return await intake_service.get_daily_intakes(conn, user.id, target_date or kst_today())
    except intake_service.IntakeDateOutOfRangeError:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": {"date": "오늘부터 6일 전까지만 볼 수 있어요"}},
        ) from None


@intake_router.patch("/{intake_id}", response_model=IntakeUpdated, status_code=status.HTTP_200_OK)
async def update_intake(
    intake_id: int,
    body: IntakeUpdateRequest,
    user: Annotated[User, Depends(get_request_user)],
) -> IntakeUpdated:
    """복용 체크·취소 + 꽃 결과 (MED-005·017, A-2). 구현: 민정, 꽃 판정: judge_flower()(재경님)"""
    try:
        async with in_transaction() as conn:
            return await intake_service.update_intake(conn, user.id, intake_id, body.status)
    except intake_service.IntakeNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "복용 기록을 찾을 수 없어요") from None
    except intake_service.IntakeEditExpiredError:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.INTAKE_EDIT_EXPIRED, "3일이 지난 기록은 수정할 수 없어요"
        ) from None
    except intake_service.IntakeFutureDateError:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.INTAKE_FUTURE_DATE, "아직 오지 않은 날은 체크할 수 없어요"
        ) from None
