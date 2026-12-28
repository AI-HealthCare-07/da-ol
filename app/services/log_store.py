"""서버 로그(server_logs) 비동기 적재 헬퍼 (REQ-NFR-010 확장).

- 응답 지연과 DB 장애 전파를 막기 위해 백그라운드 태스크로 저장하고 모든 예외를 격리합니다.
- 저장 실패 시에도 예외 원문·스택 트레이스 대신 예외 클래스명만 남깁니다.
"""

import asyncio
import logging

from tortoise import connections

from app.models.server_logs import ServerLog

logger = logging.getLogger("daol.log_store")

ACCESS_LOGGER_NAME = "daol.access"
ERROR_LOGGER_NAME = "daol.error"
SKIP_ACCESS_PATHS = frozenset({"/health", "/healthz", "/api/v1/health"})
DB_WRITE_TIMEOUT_SEC = 1.0

_pending_tasks: set[asyncio.Task[None]] = set()


def extract_user_id(raw: object) -> int | None:
    """request.state의 user_id가 순수 int일 때만 반환합니다."""
    return raw if isinstance(raw, int) and not isinstance(raw, bool) else None


def _access_level(status_code: int) -> str:
    if status_code >= 500:
        return "ERROR"
    if status_code >= 400:
        return "WARNING"
    return "INFO"


def _clip(value: str | None, limit: int) -> str | None:
    return value[:limit] if value is not None else None


def _is_db_ready() -> bool:
    alias = ServerLog._meta.default_connection
    if not alias:
        return False
    try:
        connections.get(alias)
    except Exception:
        return False
    return True


async def save_access_log(
    *,
    method: str,
    path: str,
    status_code: int,
    latency_ms: int,
    user_id: int | None = None,
) -> None:
    try:
        await asyncio.wait_for(
            ServerLog.create(
                level=_access_level(status_code),
                logger_name=ACCESS_LOGGER_NAME,
                method=method[:10],
                path=path[:255],
                status_code=status_code,
                latency_ms=latency_ms,
                error_type=None,
                at=None,
                app_at=None,
                user_id=user_id,
            ),
            timeout=DB_WRITE_TIMEOUT_SEC,
        )
    except Exception as exc:
        logger.warning("server_log access write failed: %s", type(exc).__name__)


async def save_error_log(
    *,
    method: str,
    path: str,
    error_type: str,
    at: str | None = None,
    app_at: str | None = None,
    user_id: int | None = None,
) -> None:
    try:
        await asyncio.wait_for(
            ServerLog.create(
                level="ERROR",
                logger_name=ERROR_LOGGER_NAME,
                method=method[:10],
                path=path[:255],
                status_code=500,
                latency_ms=None,
                error_type=_clip(error_type, 100),
                at=_clip(at, 255),
                app_at=_clip(app_at, 255),
                user_id=user_id,
            ),
            timeout=DB_WRITE_TIMEOUT_SEC,
        )
    except Exception as exc:
        logger.warning("server_log error write failed: %s", type(exc).__name__)


def _spawn(coro: asyncio.Future[None] | asyncio.Task[None] | object) -> asyncio.Task[None] | None:
    if not asyncio.iscoroutine(coro):
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return None
    task = loop.create_task(coro)
    _pending_tasks.add(task)
    task.add_done_callback(_pending_tasks.discard)
    return task


def schedule_access_log(
    *,
    method: str,
    path: str,
    status_code: int,
    latency_ms: int,
    user_id: int | None = None,
) -> asyncio.Task[None] | None:
    if path in SKIP_ACCESS_PATHS or not _is_db_ready():
        return None
    return _spawn(
        save_access_log(
            method=method,
            path=path,
            status_code=status_code,
            latency_ms=latency_ms,
            user_id=user_id,
        )
    )


def schedule_error_log(
    *,
    method: str,
    path: str,
    error_type: str,
    at: str | None = None,
    app_at: str | None = None,
    user_id: int | None = None,
) -> asyncio.Task[None] | None:
    if not _is_db_ready():
        return None
    return _spawn(
        save_error_log(
            method=method,
            path=path,
            error_type=error_type,
            at=at,
            app_at=app_at,
            user_id=user_id,
        )
    )


async def drain_log_tasks() -> None:
    """진행 중인 로그 적재 태스크가 끝날 때까지 대기합니다(종료·테스트용)."""
    while _pending_tasks:
        pending = list(_pending_tasks)
        await asyncio.gather(*pending, return_exceptions=True)
