"""내 화단 API (명세 7-A, 2차). 담당: 채민(날짜 칸·순응도), 재경(연속 기록 칸 추가 예정)"""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from tortoise.transactions import in_transaction

from app.dependencies.security import get_request_user
from app.dtos.garden import GardenResponse
from app.models.users import User
from app.services import garden_service

garden_router = APIRouter(prefix="/gardens", tags=["gardens"])


@garden_router.get("/me", response_model=GardenResponse, status_code=status.HTTP_200_OK)
async def get_my_garden(user: Annotated[User, Depends(get_request_user)]) -> GardenResponse:
    """이번 달 날짜 칸(꽃·빈 흙·빈 칸)과 어제까지 7일·30일 순응도 (REQ-MED-006, A-3). 구현: 채민

    조회만 하므로 커밋할 변경은 없습니다.
    """
    async with in_transaction() as conn:
        return await garden_service.get_garden(conn, user.id)
