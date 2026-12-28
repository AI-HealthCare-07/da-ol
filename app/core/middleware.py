"""모든 API 요청의 메서드·경로·응답 코드·처리 시간을 기록하는 미들웨어 (REQ-NFR-010)."""

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.services.log_store import extract_user_id, safe_path, schedule_access_log

logger = logging.getLogger("daol.access")

UVICORN_ERROR_LOGGER_NAME = "uvicorn.error"
ASGI_EXCEPTION_PREFIX = "Exception in ASGI application"


class DropTraceback(logging.Filter):
    """uvicorn.error의 ASGI 예외 로그에서 스택 트레이스와 예외 메시지를 제거합니다.

    Starlette가 500 처리기 뒤 예외를 다시 던지면서 uvicorn이 전체 스택·메시지를
    남기는 것을 막습니다(예외 종류·발생 위치는 daol.error가 별도로 기록).
    서버 시작 실패(lifespan 오류 등)는 원인을 확인할 수 있게 그대로 둡니다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.getMessage().startswith(ASGI_EXCEPTION_PREFIX):
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


def install_drop_traceback_filter() -> None:
    """uvicorn.error 로거에 DropTraceback 필터를 중복 없이 붙입니다."""
    uvicorn_error_logger = logging.getLogger(UVICORN_ERROR_LOGGER_NAME)
    if not any(isinstance(f, DropTraceback) for f in uvicorn_error_logger.filters):
        uvicorn_error_logger.addFilter(DropTraceback())


class RequestLoggingMiddleware:
    """HTTP 요청마다 메서드, 경로, 상태 코드, 처리 시간(ms)을 기록합니다.

    - 토큰·개인정보 유출을 막기 위해 쿼리 파라미터, 헤더, 본문은 기록하지 않고 경로의 초대 토큰도 가립니다.
    - 순수 ASGI 미들웨어로 구현해 챗봇 SSE 스트리밍 응답을 버퍼링하지 않습니다.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method: str = scope.get("method", "")
        path: str = scope.get("path", "")
        status_code = 500
        start = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = (time.perf_counter() - start) * 1000
            cleaned_path = safe_path(path)
            logger.info("%s %s %d %.1fms", method, cleaned_path, status_code, duration_ms)
            state = scope.get("state")
            user_id = extract_user_id(state.get("user_id") if isinstance(state, dict) else None)
            schedule_access_log(
                method=method,
                path=cleaned_path,
                status_code=status_code,
                latency_ms=round(duration_ms),
                user_id=user_id,
            )
