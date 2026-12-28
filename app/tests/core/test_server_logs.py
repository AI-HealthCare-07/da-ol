"""server_logs 비동기 적재·보관 정리·워커 실패·관리자 조회 API 테스트 (REQ-NFR-010 확장)."""

import asyncio
from collections.abc import Awaitable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise import timezone
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.exceptions import register_exception_handlers
from app.core.jwt.tokens import AccessToken
from app.core.middleware import RequestLoggingMiddleware
from app.dtos.scan import DocumentStatus, FailReason
from app.jobs.cleanup import run_forever
from app.main import app
from app.models.enums import GuideStatus, GuideType
from app.models.server_logs import ServerLog
from app.models.users import User
from app.services import guide_service, log_store, scan_service
from app.services.log_store import (
    delete_stale_server_logs,
    drain_log_tasks,
    schedule_access_log,
    schedule_error_log,
)
from app.services.scan_service import Deps, ScanFailed, run_scan_job
from app.worker import generate_guide, read_scan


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

    @test_app.get("/api/v1/partner-invites/{token}")
    async def invite(token: str) -> dict[str, str]:
        return {"status": token[:0] or "ok"}

    @test_app.get("/api/v1/partner-invites/{token}/boom")
    async def invite_boom(token: str) -> None:
        raise RuntimeError(f"invite-secret-boom:{token}")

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

    async def test_partner_invite_token_masked_in_console_and_db(self) -> None:
        invite_token = "0123456789abcdef"
        test_app = _build_error_app()
        with _enable_server_logs() as queued, self.assertLogs("daol.access", level="INFO") as access_logs:
            async with AsyncClient(
                transport=ASGITransport(app=test_app, raise_app_exceptions=False),
                base_url="http://test",
            ) as client:
                r_ok = await client.get(f"/api/v1/partner-invites/{invite_token}")
                with self.assertLogs("daol.error", level="ERROR") as error_logs:
                    r_err = await client.get(f"/api/v1/partner-invites/{invite_token}/boom")
            for coro in queued:
                await coro

        assert r_ok.status_code == 200
        assert r_err.status_code == 500
        assert invite_token not in "\n".join(access_logs.output)
        assert invite_token not in "\n".join(error_logs.output)

        rows = await ServerLog.all().order_by("id")
        assert len(rows) == 3
        for row in rows:
            assert invite_token not in row.path
            assert "/partner-invites/{token}" in row.path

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

    async def test_pending_limit_drops_new_logs_and_drain_times_out(self) -> None:
        with patch.object(log_store, "MAX_PENDING_LOGS", 0):
            dropped = schedule_access_log(method="GET", path="/api/v1/dropped", status_code=200, latency_ms=1)
        assert dropped is None

        blocker = asyncio.Event()

        async def hang() -> None:
            await blocker.wait()

        stuck = asyncio.get_running_loop().create_task(hang())
        log_store._pending_tasks.add(stuck)
        stuck.add_done_callback(log_store._pending_tasks.discard)
        try:
            with self.assertLogs("daol.log_store", level="WARNING"):
                await drain_log_tasks(timeout=0.05)
            await asyncio.sleep(0)
            assert stuck.cancelled()
        finally:
            blocker.set()
            log_store._pending_tasks.discard(stuck)

    async def test_delete_stale_server_logs_30_days_boundary_and_cleanup_isolation(self) -> None:
        now = timezone.now()
        old_log = await ServerLog.create(
            level="INFO", logger_name="daol.access", method="GET", path="/api/v1/old", status_code=200, latency_ms=10
        )
        recent_log = await ServerLog.create(
            level="INFO", logger_name="daol.access", method="GET", path="/api/v1/new", status_code=200, latency_ms=10
        )
        await ServerLog.filter(id=old_log.id).update(created_at=now - timedelta(days=31))
        await ServerLog.filter(id=recent_log.id).update(created_at=now - timedelta(days=29))

        deleted = await delete_stale_server_logs(now)
        assert deleted == 1
        assert await ServerLog.filter(id=old_log.id).exists() is False
        assert await ServerLog.filter(id=recent_log.id).exists() is True

        fake_deps = SimpleNamespace(now=lambda: now)
        called: list[str] = []

        async def failing_users(_dt: datetime) -> int:
            raise RuntimeError("user-purge-fail")

        async def ok_logs(_dt: datetime) -> int:
            called.append("logs")
            return 0

        await run_forever(
            fake_deps,  # type: ignore[arg-type]
            cycles=1,
            sleep=AsyncMock(),
            purge_tokens=AsyncMock(return_value=0),
            purge_users=failing_users,
            purge_demo_users=AsyncMock(return_value=0),
            purge_server_logs=ok_logs,
        )
        assert called == ["logs"]

    async def test_worker_and_service_failures_save_worker_logs(self) -> None:
        # 1) guide_service: 생성 실패
        fake_guide = SimpleNamespace(
            id=12,
            user_id=self.user.id,
            guide_type=GuideType.MEDICATION,
            status=GuideStatus.GENERATING,
        )
        with (
            patch.object(guide_service.Guide, "get_or_none", new=AsyncMock(return_value=fake_guide)),
            patch.object(guide_service, "_prompt_version_id", new=AsyncMock(return_value=None)),
            patch.object(guide_service, "load_drug_names", new=AsyncMock(side_effect=RuntimeError("secret-drug"))),
            patch.object(guide_service, "record_guide_attempt", new=AsyncMock()),
            patch.object(guide_service, "_change_status", new=AsyncMock(return_value=True)),
        ):
            await guide_service.run_guide_generation(12)

        # 2) guide_service: 검증 단계 실패
        with (
            patch.object(guide_service.Guide, "get_or_none", new=AsyncMock(return_value=fake_guide)),
            patch.object(guide_service, "_prompt_version_id", new=AsyncMock(return_value=None)),
            patch.object(guide_service, "load_drug_names", new=AsyncMock(return_value=frozenset())),
            patch.object(guide_service, "_write_medication", new=AsyncMock(return_value=SimpleNamespace())),
            patch.object(guide_service, "_change_status", new=AsyncMock(return_value=True)),
            patch.object(guide_service, "_verify_written", new=AsyncMock(side_effect=ValueError("secret-verify"))),
            patch.object(guide_service, "record_guide_attempt", new=AsyncMock()),
        ):
            await guide_service.run_guide_generation(13)

        # 3) scan_service: ScanFailed & 예상 못 한 Exception
        fake_repo = SimpleNamespace(
            get=AsyncMock(return_value=SimpleNamespace(status=DocumentStatus.UPLOADED)),
            finish_ocr_failed=AsyncMock(return_value=True),
        )
        fake_deps = Deps(
            repo=fake_repo,  # type: ignore[arg-type]
            ocr=Mock(),
            llm=Mock(),
            catalog=Mock(),
            instructions=Mock(),
            files=Mock(),
            now=timezone.now,
        )
        with patch.object(scan_service, "_draw_pdf_pages", new=AsyncMock(side_effect=ScanFailed(FailReason.TIMEOUT))):
            await run_scan_job(fake_deps, 21)
        with patch.object(scan_service, "_draw_pdf_pages", new=AsyncMock(side_effect=RuntimeError("ocr-secret"))):
            await run_scan_job(fake_deps, 22)

        # 4) worker.py 최상위 except
        with patch("app.worker.restart_guide_timer", new=AsyncMock(side_effect=RuntimeError("worker-guide-secret"))):
            await generate_guide({}, 31)
        with patch("app.worker.get_scan_deps", side_effect=RuntimeError("worker-scan-secret")):
            await read_scan({}, 32)

        worker_rows = await ServerLog.filter(logger_name="daol.worker").order_by("id")
        summary = [(r.level, r.method, r.path, r.status_code, r.error_type) for r in worker_rows]
        assert summary == [
            ("ERROR", "JOB", "generate_guide/12", 500, "RuntimeError"),
            ("ERROR", "JOB", "generate_guide/13", 500, "ValueError"),
            ("ERROR", "JOB", "read_scan/21", 500, FailReason.TIMEOUT.value),
            ("ERROR", "JOB", "read_scan/22", 500, "RuntimeError"),
            ("ERROR", "JOB", "generate_guide/31", 500, "RuntimeError"),
            ("ERROR", "JOB", "read_scan/32", 500, "RuntimeError"),
        ]
        all_text = " ".join((r.path + (r.error_type or "") + (r.at or "") + (r.app_at or "")) for r in worker_rows)
        for secret in ("secret-drug", "secret-verify", "ocr-secret", "worker-guide-secret", "worker-scan-secret"):
            assert secret not in all_text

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
        await ServerLog.create(
            level="ERROR",
            logger_name="daol.worker",
            method="JOB",
            path="generate_guide/99",
            status_code=500,
            error_type="RuntimeError",
        )

        admin_token = AccessToken.for_user(self.admin)
        user_token = AccessToken.for_user(self.user)
        newbie_token = AccessToken.for_user(self.newbie)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1) 비로그인 -> 401
            r_unauth = await client.get("/api/v1/admin/server-logs")
            assert r_unauth.status_code == status.HTTP_401_UNAUTHORIZED

            # 2) 설정 미지정 -> 관리자 후보여도 403 (fail-closed)
            with patch.object(config, "ADMIN_USER_IDS", ""):
                r_unset = await client.get(
                    "/api/v1/admin/server-logs",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert r_unset.status_code == status.HTTP_403_FORBIDDEN
                assert r_unset.json()["code"] == "ADMIN_REQUIRED"

            with patch.object(config, "ADMIN_USER_IDS", f" {self.admin.id}, 999999 "):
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

                # 5) 관리자 전체 조회 (최신 순) + limit(최대 1000)/level/logger_name/status_code 필터
                r_all = await client.get(
                    "/api/v1/admin/server-logs",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert r_all.status_code == status.HTTP_200_OK
                assert [item["path"] for item in r_all.json()["items"]] == [
                    "generate_guide/99",
                    "/api/v1/boom",
                    "/api/v1/unknown",
                    "/api/v1/gardens/me",
                ]

                r_max = await client.get(
                    "/api/v1/admin/server-logs",
                    params={"limit": 1000},
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert r_max.status_code == status.HTTP_200_OK

                r_over = await client.get(
                    "/api/v1/admin/server-logs",
                    params={"limit": 1001},
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert r_over.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

                r_worker = await client.get(
                    "/api/v1/admin/server-logs",
                    params={"level": "ERROR", "logger_name": "daol.worker", "status_code": 500},
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                worker_items = r_worker.json()["items"]
                assert len(worker_items) == 1
                assert worker_items[0]["path"] == "generate_guide/99"
                assert worker_items[0]["error_type"] == "RuntimeError"

                r_limit = await client.get(
                    "/api/v1/admin/server-logs",
                    params={"limit": 1},
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert len(r_limit.json()["items"]) == 1
