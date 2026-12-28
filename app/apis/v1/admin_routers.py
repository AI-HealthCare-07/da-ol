"""관리자용 최근 서버 로그 조회 API (REQ-NFR-010 확장)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.core import config
from app.dependencies.security import get_admin_user
from app.dtos.server_log import ServerLogItem, ServerLogListResponse
from app.models.server_logs import ServerLog
from app.models.users import User

admin_router = APIRouter(prefix="/admin", tags=["admin"])


@admin_router.get("/server-logs", response_model=ServerLogListResponse)
async def list_server_logs(
    _admin: Annotated[User, Depends(get_admin_user)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    level: Annotated[Literal["INFO", "WARNING", "ERROR"] | None, Query()] = None,
    logger_name: Annotated[Literal["daol.access", "daol.error"] | None, Query()] = None,
    status_code: Annotated[int | None, Query(ge=100, le=599)] = None,
) -> ServerLogListResponse:
    """최근 서버 로그를 최신 순으로 반환합니다. 쿼리스트링·본문·예외 원문은 포함하지 않습니다."""
    query = ServerLog.all()
    if level is not None:
        query = query.filter(level=level)
    if logger_name is not None:
        query = query.filter(logger_name=logger_name)
    if status_code is not None:
        query = query.filter(status_code=status_code)

    rows = await query.order_by("-created_at", "-id").limit(limit)
    return ServerLogListResponse(
        items=[
            ServerLogItem(
                id=row.id,
                level=row.level,
                logger_name=row.logger_name,
                method=row.method,
                path=row.path,
                status_code=row.status_code,
                latency_ms=row.latency_ms,
                error_type=row.error_type,
                at=row.at,
                app_at=row.app_at,
                user_id=row.user_id,
                created_at=row.created_at.astimezone(config.TIMEZONE),
            )
            for row in rows
        ]
    )
