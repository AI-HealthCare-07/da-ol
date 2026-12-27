"""워커가 큐에서 꺼낸 가이드 생성 작업(app/worker.py) 테스트. 테스트 DB를 쓰고 Redis·LLM은 부르지 않습니다."""

import logging
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from tortoise.contrib.test import TestCase

from app.core import config
from app.models.enums import AttemptType, GuideStatus, GuideType, PrescriptionSource
from app.models.guides import Guide
from app.models.prescriptions import Prescription
from app.models.users import User
from app.services.guide_service import GUIDE_TIMEOUT, is_guide_timed_out
from app.worker import WorkerSettings, generate_guide, restart_guide_timer, setup_app_logging


class GenerateGuideJobTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-worker", nickname="워커테스터")
        self.prescription = await Prescription.create(user=self.user, source=PrescriptionSource.MANUAL)

    async def make_guide(self, guide_type: GuideType, status: GuideStatus, **values) -> Guide:
        return await Guide.create(
            user_id=self.user.id, prescription_id=self.prescription.id, guide_type=guide_type, status=status, **values
        )

    async def test_job_runs_guide_generation_on_db(self):
        """워커 함수가 실제 DB 가이드 행을 갱신. 약 미포함 처방이므로 생활습관 가이드는 LLM 호출 없이 빈 목록으로 완료 처리."""
        guide = await self.make_guide(GuideType.LIFESTYLE, GuideStatus.GENERATING)

        await generate_guide({}, guide.id)

        updated = await Guide.get(id=guide.id)
        assert (updated.status, updated.content["items"]) == (GuideStatus.COMPLETED, [])

    async def test_job_skips_guide_not_generating(self):
        """같은 가이드가 두 번 들어와도(다시 시도 등) 이미 끝난 가이드는 건드리지 않음."""
        guide = await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, content={"drugs": [], "sources": []})

        await generate_guide({}, guide.id)

        assert (await Guide.get(id=guide.id)).status == GuideStatus.COMPLETED

    async def test_restart_timer_counts_timeout_from_pickup(self):
        """큐에서 280초 기다렸어도 꺼낸 때부터 5분을 다시 셈 (12/11 유정 리뷰)."""
        guide = await self.make_guide(GuideType.MEDICATION, GuideStatus.GENERATING)
        queued_at = datetime.now(config.TIMEZONE) - timedelta(seconds=280)
        await Guide.filter(id=guide.id).update(updated_at=queued_at)

        await restart_guide_timer(guide.id)

        updated = await Guide.get(id=guide.id)
        assert updated.updated_at > queued_at
        assert not is_guide_timed_out(updated.status, updated.updated_at, now=queued_at + timedelta(seconds=310))

    async def test_restart_timer_leaves_failed_guide(self):
        """큐에서 5분 넘게 기다려 이미 실패로 바뀐 가이드는 그대로 둠 (회원은 [다시 시도])."""
        guide = await self.make_guide(GuideType.MEDICATION, GuideStatus.FAILED)
        old = datetime.now(config.TIMEZONE) - timedelta(minutes=5)
        await Guide.filter(id=guide.id).update(updated_at=old)

        await restart_guide_timer(guide.id)

        updated = await Guide.get(id=guide.id)
        assert (updated.status, updated.updated_at) == (GuideStatus.FAILED, old)


@pytest.mark.asyncio
async def test_job_passes_use_cache() -> None:
    """5분 타이머를 다시 시작하고, 큐에 넣을 때의 use_cache를 run_guide_generation에 그대로 넘김 (12/11 유정 리뷰)."""
    with (
        patch("app.worker.restart_guide_timer", new=AsyncMock()) as restart,
        patch("app.worker.run_guide_generation", new=AsyncMock()) as run,
    ):
        await generate_guide({}, 7, use_cache=False)

    run.assert_awaited_once_with(7, use_cache=False, attempt_type=AttemptType.INITIAL)
    restart.assert_awaited_once_with(7)


@pytest.mark.asyncio
async def test_job_passes_attempt_type() -> None:
    """큐에 넣을 때의 시도 종류(문자열)를 AttemptType으로 바꿔 넘김 (VERI-006)."""
    with (
        patch("app.worker.restart_guide_timer", new=AsyncMock()),
        patch("app.worker.run_guide_generation", new=AsyncMock()) as run,
    ):
        await generate_guide({}, 7, attempt_type="user_retry")

    run.assert_awaited_once_with(7, use_cache=True, attempt_type=AttemptType.USER_RETRY)


@pytest.mark.asyncio
async def test_job_error_logs_type_only(caplog: pytest.LogCaptureFixture) -> None:
    """예상 못 한 에러도 워커 밖으로 던지지 않고 종류 이름만 남김. arq가 던져진 에러는 메시지·스택을 그대로 찍기 때문."""
    with (
        patch("app.worker.restart_guide_timer", new=AsyncMock()),
        patch("app.worker.run_guide_generation", new=AsyncMock(side_effect=RuntimeError("처방 내용 포함"))),
        caplog.at_level(logging.ERROR, logger="app.worker"),
    ):
        await generate_guide({}, 7)

    assert "guide job failed: guide_id=7 error=RuntimeError" in caplog.text
    assert "처방 내용" not in caplog.text


def test_worker_settings() -> None:
    """한 번만 시도(같은 가이드를 다시 돌려도 안전하지만, 실패는 회원의 [다시 시도]로). 가이드 자체 제한 5분보다 넉넉히."""
    assert WorkerSettings.max_tries == 1
    assert WorkerSettings.job_timeout == 330
    assert WorkerSettings.job_timeout > GUIDE_TIMEOUT.total_seconds()
    assert WorkerSettings.on_startup is not None
    assert WorkerSettings.on_shutdown is not None


def test_setup_app_logging() -> None:
    """워커에서도 app.* 로거의 INFO가 찍히게 함. arq는 자기 로거만 설정해서 없으면 WARNING 이상만 나옴 (12/11 유정 리뷰).

    루트가 아닌 app 로거에만 붙여, 루트로도 넘어가는 arq 로그가 두 번 찍히지 않게 함. 두 번 불러도 하나만 붙음."""
    app_logger = logging.getLogger("app")
    saved_handlers, saved_level = app_logger.handlers[:], app_logger.level
    app_logger.handlers.clear()
    root_handlers = logging.getLogger().handlers[:]
    try:
        setup_app_logging()
        setup_app_logging()

        assert len(app_logger.handlers) == 1
        assert logging.getLogger("app.services.guide_service").isEnabledFor(logging.INFO)
        assert logging.getLogger().handlers == root_handlers  # 루트는 그대로
    finally:
        app_logger.handlers[:] = saved_handlers
        app_logger.setLevel(saved_level)
