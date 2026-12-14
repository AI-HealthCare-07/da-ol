"""내 화단 API (명세 7-A, 2차 · 화단 앨범 3차). 담당: 채민(날짜 칸·순응도·화단 앨범), 재경(연속 기록 칸 추가 예정)"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.garden import GardenResponse
from app.models.users import User
from app.services import garden_service

garden_router = APIRouter(prefix="/gardens", tags=["gardens"])


@garden_router.get("/me", response_model=GardenResponse, status_code=status.HTTP_200_OK)
async def get_my_garden(
    user: Annotated[User, Depends(get_request_user)],
    month: Annotated[str | None, Query(description="YYYY-MM, 생략하면 이번 달(KST). 가입한 달 ~ 이번 달")] = None,
) -> GardenResponse:
    """보는 달 날짜 칸(꽃·빈 흙·빈 칸)과 어제까지 7일·30일 순응도 (REQ-MED-006·020, A-3). 구현: 채민

    조회만 하므로 트랜잭션 없이 기본 연결로 읽습니다. 가입한 달은 이미 읽은 user.created_at을 씁니다.
    """
    try:
        return await garden_service.get_garden(None, user.id, month=month, joined_at=user.created_at)
    except garden_service.GardenMonthOutOfRangeError:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": {"month": "볼 수 없는 달이에요"}},
        ) from None
