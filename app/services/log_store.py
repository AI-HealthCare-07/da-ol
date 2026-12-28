"""서버 로그(server_logs) 비동기 적재·조회 헬퍼 (REQ-NFR-010 확장).

- 응답 지연과 DB 장애 전파를 막기 위해 백그라운드 태스크로 저장하고 동시 쓰기(2개)·대기열(500개)을 제한합니다.
- 경로의 파트너 초대 토큰은 마스킹하고, 예외 원문·스택 트레이스 대신 예외 클래스명만 남깁니다.
"""

import asyncio
import logging
import re
import time
from collections.abc import Coroutine
from datetime import datetime, timedelta
from typing import Any, Literal
from weakref import WeakKeyDictionary

from tortoise import connections, timezone

from app.models.server_logs import ServerLog

LOG_RETENTION_DAYS = 30

logger = logging.getLogger("daol.log_store")

ACCESS_LOGGER_NAME = "daol.access"
ERROR_LOGGER_NAME = "daol.error"
WORKER_LOGGER_NAME = "daol.worker"
SKIP_ACCESS_PATHS = frozenset({"/health", "/healthz", "/api/v1/health"})
DB_WRITE_TIMEOUT_SEC = 1.0
MAX_PENDING_LOGS = 500
MAX_CONCURRENT_WRITES = 2
DRAIN_TIMEOUT_SEC = 3.0

_INVITE_TOKEN = re.compile(r"(/partner-invites/)[^/]+")

_pending_tasks: set[asyncio.Task[None]] = set()
_write_slots_by_loop: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


def safe_path(path: str) -> str:
    """주소 경로의 파트너 초대 토큰을 가립니다."""
    return _INVITE_TOKEN.sub(r"\1{token}", path)


def extract_user_id(raw: object) -> int | None:
    """request.state의 user_id가 순수 int일 때만 반환합니다."""
    return raw if isinstance(raw, int) and not isinstance(raw, bool) else None


def _get_write_slots() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    slots = _write_slots_by_loop.get(loop)
    if slots is None:
        slots = asyncio.Semaphore(MAX_CONCURRENT_WRITES)
        _write_slots_by_loop[loop] = slots
    return slots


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


async def _run_with_slot(coro: Coroutine[Any, Any, None]) -> None:
    async with _get_write_slots():
        await coro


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
                path=safe_path(path)[:255],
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
                path=safe_path(path)[:255],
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


async def save_job_error(
    *,
    job_name: str,
    target_id: int | str | None,
    error_type: str,
    at: str | None = None,
    app_at: str | None = None,
    user_id: int | None = None,
) -> None:
    """워커 작업 실패(가이드·처방 읽기 등)를 server_logs에 기록합니다. 예외 메시지는 저장하지 않습니다."""
    if not _is_db_ready():
        return
    job_path = f"{job_name}/{target_id}" if target_id is not None else job_name
    try:
        await asyncio.wait_for(
            ServerLog.create(
                level="ERROR",
                logger_name=WORKER_LOGGER_NAME,
                method="JOB",
                path=safe_path(job_path)[:255],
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
        logger.warning("server_log worker write failed: %s", type(exc).__name__)


def _spawn(coro: Coroutine[Any, Any, None]) -> asyncio.Task[None] | None:
    if len(_pending_tasks) >= MAX_PENDING_LOGS:
        coro.close()
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return None
    task = loop.create_task(_run_with_slot(coro))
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


async def list_server_logs(
    *,
    limit: int = 50,
    level: Literal["INFO", "WARNING", "ERROR"] | None = None,
    logger_name: Literal["daol.access", "daol.error", "daol.worker"] | None = None,
    status_code: int | None = None,
) -> list[ServerLog]:
    """최근 서버 로그를 최신 순으로 조회합니다."""
    query = ServerLog.all()
    if level is not None:
        query = query.filter(level=level)
    if logger_name is not None:
        query = query.filter(logger_name=logger_name)
    if status_code is not None:
        query = query.filter(status_code=status_code)
    return await query.order_by("-created_at", "-id").limit(limit)


async def drain_log_tasks(timeout: float = DRAIN_TIMEOUT_SEC) -> None:
    """진행 중인 로그 적재 태스크가 끝날 때까지 최대 timeout초만 대기합니다(종료·테스트용)."""
    deadline = time.monotonic() + timeout
    while _pending_tasks:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.warning("server_log drain timed out with %d pending tasks", len(_pending_tasks))
            break
        pending = list(_pending_tasks)
        _, not_done = await asyncio.wait(pending, timeout=remaining)
        if not_done:
            for task in not_done:
                task.cancel()
            logger.warning("server_log drain cancelled %d pending tasks", len(not_done))
            break


async def delete_stale_server_logs(now: datetime | None = None) -> int:
    """생성된 지 30일 지난 server_logs 행을 삭제하고 삭제된 행 수를 돌려줍니다 (REQ-NFR-010 확장)."""
    cutoff = (now or timezone.now()) - timedelta(days=LOG_RETENTION_DAYS)
    return await ServerLog.filter(created_at__lt=cutoff).delete()
