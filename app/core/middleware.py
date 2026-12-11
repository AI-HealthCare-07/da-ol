"""모든 API 요청의 메서드·경로·응답 코드·처리 시간을 기록하는 미들웨어 (REQ-NFR-010)."""

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("daol.access")


class RequestLoggingMiddleware:
    """HTTP 요청마다 메서드, 경로, 상태 코드, 처리 시간(ms)을 기록합니다.

    - 토큰·개인정보 유출을 막기 위해 쿼리 파라미터, 헤더, 본문은 기록하지 않습니다.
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
            logger.info("%s %s %d %.1fms", method, path, status_code, duration_ms)
