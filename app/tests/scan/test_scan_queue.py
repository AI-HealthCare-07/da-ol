"""처방 읽기 작업을 큐(Redis)에 넣는 쪽(app/core/queue.py)과 워커 함수(app/worker.py read_scan) 테스트 (NFR-002).

큐는 conftest의 `fake_queue`(자동 적용)로 바뀌어 있어 진짜 Redis에 접속하지 않습니다. 읽기 작업 자체는 test_scan_service.py.
"""

import logging
from unittest.mock import AsyncMock, patch

import pytest

from app import worker
from app.core import queue
from app.core.queue import SCAN_JOB, enqueue_scan
from app.services.scan_service import JOB_TIMEOUT
from app.tests.conftest import FakeQueue


@pytest.mark.asyncio
async def test_enqueue_scan_puts_job_with_scan_id(fake_queue: FakeQueue) -> None:
    await enqueue_scan(42)

    assert fake_queue.jobs == [(SCAN_JOB, (42,), {"from_saved_lines": False})]


@pytest.mark.asyncio
async def test_enqueue_scan_passes_from_saved_lines(fake_queue: FakeQueue) -> None:
    """문서 종류 다시 고르기는 저장된 줄에서 시작(그리기·OCR 없음)."""
    await enqueue_scan(42, from_saved_lines=True)

    assert fake_queue.jobs == [(SCAN_JOB, (42,), {"from_saved_lines": True})]


@pytest.mark.asyncio
async def test_enqueue_scan_failure_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    """Redis가 꺼져 있어도 업로드 응답(202)은 그대로. 문서는 90초 뒤 조회할 때 timeout으로 실패합니다."""
    with (
        patch.object(queue, "get_queue", new=AsyncMock(side_effect=ConnectionError("redis down at 10.0.0.1"))),
        caplog.at_level(logging.WARNING, logger="app.core.queue"),
    ):
        await enqueue_scan(42)

    assert "scan enqueue failed: scan_id=42 error=ConnectionError" in caplog.text
    assert "10.0.0.1" not in caplog.text  # 에러 메시지는 남기지 않음 (be-code-convention 5장)


def _scan_function():
    (fn,) = [f for f in worker.WorkerSettings.functions if getattr(f, "name", None) == SCAN_JOB]
    return fn


def test_scan_job_name_matches_worker_function() -> None:
    """큐에 넣는 이름과 워커가 등록한 이름이 다르면 워커가 일을 못 찾습니다."""
    assert _scan_function().coroutine is worker.read_scan


def test_worker_scan_timeout_is_longer_than_job_timeout() -> None:
    """워커 기본 제한(job_timeout 60초)이 읽기 제한 90초보다 먼저 작업을 끊지 않게 따로 늘림."""
    assert _scan_function().timeout_s > JOB_TIMEOUT.total_seconds()


@pytest.mark.asyncio
async def test_read_scan_runs_job_with_scan_deps(monkeypatch: pytest.MonkeyPatch) -> None:
    store, deps, ran = object(), object(), []
    monkeypatch.setattr(worker, "get_file_store_dep", lambda: store)
    monkeypatch.setattr(worker, "get_scan_deps", lambda s: deps if s is store else None)

    async def fake_job(deps_arg, scan_id, *, from_saved_lines=False):
        ran.append((deps_arg, scan_id, from_saved_lines))

    monkeypatch.setattr(worker, "run_scan_job", fake_job)
    await worker.read_scan({}, 42, from_saved_lines=True)

    assert ran == [(deps, 42, True)]


@pytest.mark.asyncio
async def test_read_scan_logs_only_error_type(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """예상 못 한 에러도 밖으로 던지지 않음. 던지면 arq가 메시지·스택을 남기는데 처방 글자가 섞일 수 있음."""
    monkeypatch.setattr(worker, "get_file_store_dep", lambda: object())
    monkeypatch.setattr(worker, "get_scan_deps", lambda s: object())
    monkeypatch.setattr(worker, "run_scan_job", AsyncMock(side_effect=RuntimeError("가상정비밀약")))

    with caplog.at_level(logging.WARNING, logger="app.worker"):
        await worker.read_scan({}, 42)

    assert "scan job failed: scan_id=42 error=RuntimeError" in caplog.text
    assert "가상정비밀약" not in caplog.text
