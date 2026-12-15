"""요청 로깅 미들웨어 및 500 예외 로깅 테스트 (REQ-NFR-010)."""

import logging
import re

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import register_exception_handlers
from app.core.middleware import RequestLoggingMiddleware


def _build_test_app() -> FastAPI:
    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.add_middleware(RequestLoggingMiddleware)

    @test_app.get("/api/v1/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    @test_app.get("/api/v1/boom")
    async def boom() -> None:
        raise RuntimeError("unexpected failure")

    return test_app


@pytest.mark.asyncio
async def test_request_logging_records_method_path_status_and_duration(caplog: pytest.LogCaptureFixture) -> None:
    test_app = _build_test_app()
    with caplog.at_level(logging.INFO, logger="daol.access"):
        async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
            response = await client.get("/api/v1/ping?secret_token=should-not-appear")

    assert response.status_code == 200
    access_records = [r for r in caplog.records if r.name == "daol.access"]
    assert len(access_records) == 1
    msg = access_records[0].getMessage()
    assert re.match(r"^GET /api/v1/ping 200 \d+\.\d+ms$", msg)
    assert "should-not-appear" not in msg


@pytest.mark.asyncio
async def test_request_logging_records_404_status(caplog: pytest.LogCaptureFixture) -> None:
    test_app = _build_test_app()
    with caplog.at_level(logging.INFO, logger="daol.access"):
        async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
            response = await client.get("/api/v1/unknown-endpoint")

    assert response.status_code == 404
    access_records = [r for r in caplog.records if r.name == "daol.access"]
    assert len(access_records) == 1
    assert access_records[0].getMessage().startswith("GET /api/v1/unknown-endpoint 404 ")


@pytest.mark.asyncio
async def test_unhandled_500_logs_error_and_returns_generic_message(caplog: pytest.LogCaptureFixture) -> None:
    test_app = _build_test_app()
    with caplog.at_level(logging.INFO):
        async with AsyncClient(
            transport=ASGITransport(app=test_app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            response = await client.get("/api/v1/boom")

    assert response.status_code == 500
    assert response.json() == {"code": "INTERNAL_ERROR", "message": "잠시 후 다시 시도해 주세요"}

    access_records = [r for r in caplog.records if r.name == "daol.access"]
    assert len(access_records) == 1
    assert access_records[0].getMessage().startswith("GET /api/v1/boom 500 ")

    error_records = [r for r in caplog.records if r.name == "daol.error" and r.levelno == logging.ERROR]
    assert len(error_records) == 1
    assert "unhandled server error: GET /api/v1/boom error=RuntimeError at=" in error_records[0].getMessage()
    assert "unexpected failure" not in caplog.text
