"""복약 통계 API (명세 7-D, 3차). 담당: 채민"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.dependencies.security import get_request_user
from app.dtos.stat import StatPeriod, StatsResponse
from app.models.users import User
from app.services import stat_service

stat_router = APIRouter(prefix="/stats", tags=["stats"])


@stat_router.get("/me", response_model=StatsResponse, status_code=status.HTTP_200_OK)
async def get_my_stats(
    user: Annotated[User, Depends(get_request_user)], period: Annotated[StatPeriod, Query()]
) -> StatsResponse:
    """고른 기간(일주일·한 달·1년)의 복약 통계 (REQ-MED-021, A-4). 구현: 채민

    period가 없거나 다른 값이면 공용 처리기가 422 VALIDATION_ERROR(fields.period). 조회만 하므로 트랜잭션 없이 읽습니다.
    """
    return await stat_service.get_stats(None, user.id, period)
