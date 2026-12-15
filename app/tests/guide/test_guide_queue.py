"""가이드 생성 작업을 큐(Redis)에 넣는 쪽(app/core/queue.py) 테스트. 진짜 Redis 없이 가짜 큐로 확인합니다.

테스트 전체에서 큐는 conftest의 `fake_queue`(자동 적용)로 바뀌어 있어서 진짜 Redis에 접속하지 않습니다.
"""

import logging
from unittest.mock import AsyncMock, patch

import pytest

from app.core import queue
from app.core.queue import GUIDE_JOB, enqueue_guide
from app.core.queue import get_queue as real_get_queue  # conftest가 바꾸기 전 진짜 함수 (연결 재시도 테스트용)
from app.models.enums import AttemptType
from app.tests.conftest import FakeQueue


@pytest.mark.asyncio
async def test_enqueue_guide_puts_job_with_guide_id(fake_queue: FakeQueue) -> None:
    await enqueue_guide(42)

    assert fake_queue.jobs == [(GUIDE_JOB, (42,), {"use_cache": True, "attempt_type": "initial"})]


@pytest.mark.asyncio
async def test_enqueue_guide_passes_use_cache(fake_queue: FakeQueue) -> None:
    """2차 '다시 만들기'(GUIDE-005)는 캐시 없이 다시 만듦 (12/11 유정 리뷰)."""
    await enqueue_guide(42, use_cache=False)

    assert fake_queue.jobs == [(GUIDE_JOB, (42,), {"use_cache": False, "attempt_type": "initial"})]


@pytest.mark.asyncio
async def test_enqueue_failure_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    """Redis가 꺼져 있어도 API 응답(202)은 그대로. 가이드는 30초 뒤 실패로 보이고 회원이 다시 시도합니다(7-2)."""
    with (
        patch.object(queue, "get_queue", new=AsyncMock(side_effect=ConnectionError("redis down at 10.0.0.1"))),
        caplog.at_level(logging.WARNING, logger="app.core.queue"),
    ):
        await enqueue_guide(42)

    assert "guide enqueue failed: guide_id=42 error=ConnectionError" in caplog.text
    assert "10.0.0.1" not in caplog.text  # 에러 메시지는 남기지 않음 (be-code-convention 5장)


@pytest.mark.asyncio
async def test_failed_connection_is_retried_next_time() -> None:
    """처음 연결에 실패해도 큐를 None으로 굳히지 않고 다음 작업 때 다시 연결합니다."""
    fake = FakeQueue()
    connect = AsyncMock(side_effect=[ConnectionError(), fake])
    queue._queue = None
    with patch.object(queue, "get_queue", new=real_get_queue), patch.object(queue, "create_pool", new=connect):
        await enqueue_guide(1)
        await enqueue_guide(2)
    queue._queue = None

    assert connect.await_count == 2
    assert fake.jobs == [(GUIDE_JOB, (2,), {"use_cache": True, "attempt_type": "initial"})]


@pytest.mark.asyncio
async def test_enqueue_guide_passes_attempt_type(fake_queue: FakeQueue) -> None:
    """7-2 [다시 시도]는 user_retry로 넣어 guide_attempts에 시도 종류가 남음 (VERI-006, 명세 6-5)."""
    await enqueue_guide(42, attempt_type=AttemptType.USER_RETRY)

    assert fake_queue.jobs == [(GUIDE_JOB, (42,), {"use_cache": True, "attempt_type": "user_retry"})]


def test_guide_job_name_matches_worker_function() -> None:
    """큐에 넣는 이름과 워커가 등록한 함수 이름이 다르면 워커가 일을 못 찾습니다."""
    from app.worker import WorkerSettings

    names = [getattr(f, "name", None) or f.__name__ for f in WorkerSettings.functions]  # arq func()는 .name
    assert GUIDE_JOB in names
