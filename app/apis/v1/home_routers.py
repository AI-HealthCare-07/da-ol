"""홈 API (명세 5장). 담당: 설아"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from tortoise.transactions import in_transaction

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.home import HomeResponse
from app.dtos.users import kst_today
from app.models.users import User
from app.services import home_service
from app.services.intake_service import IntakeDateOutOfRangeError

home_router = APIRouter(prefix="/home", tags=["home"])


@home_router.get("", response_model=HomeResponse, status_code=status.HTTP_200_OK)
async def get_home(
    user: Annotated[User, Depends(get_request_user)],
    target_date: Annotated[date | None, Query(alias="date", description="YYYY-MM-DD, 생략하면 오늘(KST)")] = None,
) -> HomeResponse:
    """날짜별 원형 약통 화면 데이터 (MED-005·008·009·016·017, A-2). 구현: 설아

    get_daily_intakes()가 지난 날짜 `pending` → `missed`를 바꾸므로 조회 API지만 커밋합니다(명세 5장 비고).
    """
    try:
        async with in_transaction() as conn:
            return await home_service.get_home(conn, user.id, target_date or kst_today())
    except IntakeDateOutOfRangeError:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": {"date": "오늘부터 6일 전까지만 볼 수 있어요"}},
        ) from None
