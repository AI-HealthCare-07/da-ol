"""server_logs 비동기 적재 및 관리자 최근 로그 조회 API 테스트 (REQ-NFR-010 확장)."""

import asyncio
import os
from collections.abc import Awaitable, Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.exceptions import register_exception_handlers
from app.core.jwt.tokens import AccessToken
from app.core.middleware import RequestLoggingMiddleware
from app.main import app
from app.models.server_logs import ServerLog
from app.models.users import User
from app.services.log_store import drain_log_tasks, schedule_access_log, schedule_error_log


def _build_error_app() -> FastAPI:
    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.add_middleware(RequestLoggingMiddleware)

    @test_app.get("/api/v1/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @test_app.get("/api/v1/boom")
    async def boom() -> None:
        raise RuntimeError("super-secret-error-detail")

    return test_app


@contextmanager
def _enable_server_logs() -> Iterator[list[Awaitable[object]]]:
    """conftest의 기본 비활성화를 잠시 풀고, 생성된 로그 코루틴을 TestCase 단일 연결에서 순차 실행할 수 있게 모읍니다."""
    queued: list[Awaitable[object]] = []

    def capture(coro: object) -> None:
        if asyncio.iscoroutine(coro):
            queued.append(coro)

    with (
        patch("app.core.middleware.schedule_access_log", side_effect=schedule_access_log),
        patch("app.core.exceptions.schedule_error_log", side_effect=schedule_error_log),
        patch("app.services.log_store._spawn", side_effect=capture),
    ):
        yield queued


class ServerLogTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-log-user", nickname="로그유저", is_profile_completed=True)
        self.admin = await User.create(kakao_id="kakao-log-admin", nickname="로그관리자", is_profile_completed=True)
        self.newbie = await User.create(kakao_id="kakao-log-new", nickname="미완료유저")

    async def test_access_log_saves_user_id_and_excludes_query_string(self) -> None:
        token = AccessToken.for_user(self.user)
        with _enable_server_logs() as queued:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get(
                    "/api/v1/gardens/me?secret_token=abc123",
                    headers={"Authorization": f"Bearer {token}"},
                )
            for coro in queued:
                await coro

        assert response.status_code == status.HTTP_200_OK
        rows = await ServerLog.filter(logger_name="daol.access").all()
        assert len(rows) == 1
        row = rows[0]
        assert row.level == "INFO"
        assert row.method == "GET"
        assert row.path == "/api/v1/gardens/me"
        assert "abc123" not in row.path
        assert row.status_code == 200
        assert row.latency_ms is not None
        assert row.user_id == self.user.id

    async def test_access_log_skips_health_path(self) -> None:
        test_app = _build_error_app()
        with _enable_server_logs() as queued:
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                response = await client.get("/api/v1/health")
            for coro in queued:
                await coro

        assert response.status_code == 200
        assert queued == []
        assert await ServerLog.all().count() == 0

    async def test_unhandled_500_saves_error_and_access_logs_without_message(self) -> None:
        test_app = _build_error_app()
        with _enable_server_logs() as queued:
            async with AsyncClient(
                transport=ASGITransport(app=test_app, raise_app_exceptions=False),
                base_url="http://test",
            ) as client:
                response = await client.get("/api/v1/boom?secret=hide-me")
            for coro in queued:
                await coro

        assert response.status_code == 500
        error_rows = await ServerLog.filter(logger_name="daol.error").all()
        assert len(error_rows) == 1
        err = error_rows[0]
        assert err.level == "ERROR"
        assert err.path == "/api/v1/boom"
        assert err.status_code == 500
        assert err.latency_ms is None
        assert err.error_type == "RuntimeError"
        assert err.at is not None
        assert err.app_at is not None
        assert "super-secret-error-detail" not in (err.at + err.app_at + err.path)
        assert "hide-me" not in err.path

        access_rows = await ServerLog.filter(logger_name="daol.access").all()
        assert len(access_rows) == 1
        assert access_rows[0].level == "ERROR"
        assert access_rows[0].status_code == 500

    async def test_db_failure_does_not_break_response(self) -> None:
        token = AccessToken.for_user(self.user)
        with (
            _enable_server_logs() as queued,
            patch("app.services.log_store.ServerLog.create", new=AsyncMock(side_effect=RuntimeError("db-secret-down"))),
            self.assertLogs("daol.log_store", level="WARNING") as captured,
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get(
                    "/api/v1/gardens/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
            for coro in queued:
                await coro

        assert response.status_code == 200
        joined = "\n".join(captured.output)
        assert "RuntimeError" in joined
        assert "db-secret-down" not in joined

    async def test_schedule_spawns_background_task_and_drains(self) -> None:
        task = schedule_access_log(
            method="GET",
            path="/api/v1/direct-task",
            status_code=200,
            latency_ms=5,
            user_id=self.user.id,
        )
        assert task is not None
        await drain_log_tasks()

        rows = await ServerLog.filter(path="/api/v1/direct-task").all()
        assert len(rows) == 1
        assert rows[0].user_id == self.user.id

    async def test_admin_server_logs_permissions_and_filters(self) -> None:
        await ServerLog.create(
            level="INFO",
            logger_name="daol.access",
            method="GET",
            path="/api/v1/gardens/me",
            status_code=200,
            latency_ms=12,
            user_id=self.user.id,
        )
        await ServerLog.create(
            level="WARNING",
            logger_name="daol.access",
            method="GET",
            path="/api/v1/unknown",
            status_code=404,
            latency_ms=3,
        )
        await ServerLog.create(
            level="ERROR",
            logger_name="daol.error",
            method="GET",
            path="/api/v1/boom",
            status_code=500,
            error_type="RuntimeError",
            at="boom.py:10",
            app_at="boom.py:10",
        )

        admin_token = AccessToken.for_user(self.admin)
        user_token = AccessToken.for_user(self.user)
        newbie_token = AccessToken.for_user(self.newbie)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1) 비로그인 -> 401
            r_unauth = await client.get("/api/v1/admin/server-logs")
            assert r_unauth.status_code == status.HTTP_401_UNAUTHORIZED

            # 2) 환경변수 미설정 -> 관리자 후보여도 403 (fail-closed)
            with patch.dict(os.environ, {"ADMIN_USER_IDS": ""}):
                r_unset = await client.get(
                    "/api/v1/admin/server-logs",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert r_unset.status_code == status.HTTP_403_FORBIDDEN
                assert r_unset.json()["code"] == "ADMIN_REQUIRED"

            with patch.dict(os.environ, {"ADMIN_USER_IDS": f" {self.admin.id}, 999999 "}):
                # 3) 프로필 미완료 -> 403 PROFILE_REQUIRED
                r_newbie = await client.get(
                    "/api/v1/admin/server-logs",
                    headers={"Authorization": f"Bearer {newbie_token}"},
                )
                assert r_newbie.status_code == status.HTTP_403_FORBIDDEN
                assert r_newbie.json()["code"] == "PROFILE_REQUIRED"

                # 4) 일반 회원 -> 403 ADMIN_REQUIRED
                r_user = await client.get(
                    "/api/v1/admin/server-logs",
                    headers={"Authorization": f"Bearer {user_token}"},
                )
                assert r_user.status_code == status.HTTP_403_FORBIDDEN
                assert r_user.json()["code"] == "ADMIN_REQUIRED"

                # 5) 관리자 전체 조회 (최신 순) + limit/level/logger_name/status_code 필터
                r_all = await client.get(
                    "/api/v1/admin/server-logs",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert r_all.status_code == status.HTTP_200_OK
                items = r_all.json()["items"]
                assert [item["path"] for item in items] == [
                    "/api/v1/boom",
                    "/api/v1/unknown",
                    "/api/v1/gardens/me",
                ]

                r_limit = await client.get(
                    "/api/v1/admin/server-logs",
                    params={"limit": 1},
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert len(r_limit.json()["items"]) == 1
                assert r_limit.json()["items"][0]["path"] == "/api/v1/boom"

                r_filter = await client.get(
                    "/api/v1/admin/server-logs",
                    params={"level": "ERROR", "logger_name": "daol.error", "status_code": 500},
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                filtered = r_filter.json()["items"]
                assert len(filtered) == 1
                assert filtered[0]["error_type"] == "RuntimeError"
