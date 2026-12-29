"""내 화단 API (명세 7-A, 2차 · 화단 앨범 3차). 담당: 채민(날짜 칸·순응도·화단 앨범), 재경(연속 기록)"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from tortoise.transactions import in_transaction

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.garden import GardenResponse
from app.dtos.points import NextFlowerRequest, NextFlowerResponse
from app.models.users import User
from app.services import garden_service, point_service

garden_router = APIRouter(prefix="/gardens", tags=["gardens"])


@garden_router.get("/me", response_model=GardenResponse, status_code=status.HTTP_200_OK)
async def get_my_garden(
    user: Annotated[User, Depends(get_request_user)],
    month: Annotated[str | None, Query(description="YYYY-MM, 생략하면 이번 달(KST). 가입한 달 ~ 이번 달")] = None,
) -> GardenResponse:
    """보는 달 날짜 칸(꽃·빈 흙·빈 칸)과 어제까지 7일·30일 순응도·연속 기록 (REQ-MED-006·018·020, A-3). 구현: 채민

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


@garden_router.put("/me/next-flower", response_model=NextFlowerResponse, status_code=status.HTTP_200_OK)
async def set_next_flower(
    body: NextFlowerRequest, user: Annotated[User, Depends(get_request_user)]
) -> NextFlowerResponse:
    """'다음에 키울 꽃' 고르기 (명세 7-H, REQ-MED-023). 구현: 설아. 다음에 피는 꽃부터 이 꽃입니다."""
    try:
        async with in_transaction() as conn:
            next_id = await point_service.set_next_flower(conn, user.id, body.flower_type_id)
    except point_service.NextFlowerNotOwnedError:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": {"flower_type_id": "가진 꽃만 고를 수 있어요"}},
        ) from None
    return NextFlowerResponse(next_flower_type_id=next_id)
