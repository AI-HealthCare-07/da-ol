"""요청 로깅 미들웨어 및 500 예외 로깅 테스트 (REQ-NFR-010)."""

import logging
import re

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import register_exception_handlers
from app.core.middleware import (
    UVICORN_ERROR_LOGGER_NAME,
    DropTraceback,
    RequestLoggingMiddleware,
    install_drop_traceback_filter,
)
from app.models.users import User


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

    @test_app.get("/api/v1/library-boom")
    async def library_boom() -> None:
        await User.filter(id="not-a-number").first()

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


def test_drop_traceback_strips_asgi_exception_details(caplog: pytest.LogCaptureFixture) -> None:
    uvicorn_logger = logging.getLogger(UVICORN_ERROR_LOGGER_NAME)
    original_filters = uvicorn_logger.filters[:]
    try:
        install_drop_traceback_filter()
        with caplog.at_level(logging.ERROR, logger=UVICORN_ERROR_LOGGER_NAME):
            try:
                raise RuntimeError("sensitive-error-message")
            except RuntimeError:
                uvicorn_logger.exception("Exception in ASGI application\n")
    finally:
        uvicorn_logger.filters[:] = original_filters

    records = [r for r in caplog.records if r.name == UVICORN_ERROR_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].exc_info is None
    assert records[0].exc_text is None
    assert records[0].stack_info is None
    assert "Exception in ASGI application" in records[0].getMessage()
    assert "sensitive-error-message" not in caplog.text
    assert "Traceback" not in caplog.text


def test_drop_traceback_keeps_non_asgi_startup_traceback(caplog: pytest.LogCaptureFixture) -> None:
    uvicorn_logger = logging.getLogger(UVICORN_ERROR_LOGGER_NAME)
    original_filters = uvicorn_logger.filters[:]
    try:
        install_drop_traceback_filter()
        with caplog.at_level(logging.ERROR, logger=UVICORN_ERROR_LOGGER_NAME):
            try:
                raise RuntimeError("startup-db-error")
            except RuntimeError:
                uvicorn_logger.exception("Application startup failed. Exiting.")
    finally:
        uvicorn_logger.filters[:] = original_filters

    records = [r for r in caplog.records if r.name == UVICORN_ERROR_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].exc_info is not None
    assert "startup-db-error" in caplog.text


def test_install_drop_traceback_filter_is_idempotent() -> None:
    uvicorn_logger = logging.getLogger(UVICORN_ERROR_LOGGER_NAME)
    original_filters = uvicorn_logger.filters[:]
    try:
        uvicorn_logger.filters.clear()
        install_drop_traceback_filter()
        install_drop_traceback_filter()
        assert sum(isinstance(f, DropTraceback) for f in uvicorn_logger.filters) == 1
    finally:
        uvicorn_logger.filters[:] = original_filters


@pytest.mark.asyncio
async def test_unhandled_500_in_library_logs_app_at_without_message(caplog: pytest.LogCaptureFixture) -> None:
    test_app = _build_test_app()
    with caplog.at_level(logging.INFO):
        async with AsyncClient(
            transport=ASGITransport(app=test_app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            response = await client.get("/api/v1/library-boom")

    assert response.status_code == 500
    error_records = [r for r in caplog.records if r.name == "daol.error" and r.levelno == logging.ERROR]
    assert len(error_records) == 1
    msg = error_records[0].getMessage()
    assert "app_at=" in msg
    at_part, app_at_part = msg.split(" app_at=", maxsplit=1)
    assert "test_request_logging.py" in app_at_part
    assert "test_request_logging.py" not in at_part
    assert "not-a-number" not in caplog.text
