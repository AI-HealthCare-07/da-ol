"""CLOVA 동시 호출 제한과 OCR 재시도 간격 (REQ-NFR-002, 워커 동시 처리).

워커 하나가 처방 읽기를 최대 10건 같이 돌려서, 제한이 없으면 CLOVA가 호출 제한(code=0025)으로 거절합니다
(docs/memory_measurement.md 3-7 3번). 자리를 기다린 시간은 페이지당 10초에 넣지 않고, 남은 작업 시간(90초) 안에서만 기다립니다.
"""

import asyncio
import time
from datetime import timedelta

import app.services.scan_service as sp
from app.dtos.scan import DocumentStatus, FailReason
from app.tests.scan.fakes import NOW, FakeOcr, make_deps, new_doc, page1_lines, run


class SlowOcr:
    """동시에 몇 건이 CLOVA를 부르고 있는지 셉니다."""

    def __init__(self, delay=0.05):
        self.delay = delay
        self.calls = self.running = self.max_running = 0

    async def read_page(self, image):
        self.calls += 1
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.running -= 1
        return page1_lines()


def test_ocr_calls_never_exceed_slots():
    async def scenario():
        slots = asyncio.Semaphore(2)
        ocr = SlowOcr()
        jobs = [make_deps(ocr=ocr, ocr_slots=slots) for _ in range(5)]
        await asyncio.gather(*(sp.run_scan_job(deps, 42) for deps in jobs))
        return ocr, jobs

    ocr, jobs = run(scenario())

    assert ocr.calls == 5
    assert ocr.max_running == 2
    assert all(deps.repo.doc.status == DocumentStatus.OCR_DONE for deps in jobs)


def test_waiting_for_slot_is_not_counted_in_page_timeout(monkeypatch):
    monkeypatch.setattr(sp, "OCR_TIMEOUT_SEC", 0.1)

    async def scenario():
        slots = asyncio.Semaphore(1)
        await slots.acquire()  # 다른 처방이 자리를 쓰는 중
        ocr = FakeOcr()
        deps = make_deps(ocr=ocr, ocr_slots=slots)
        job = asyncio.create_task(sp.run_scan_job(deps, 42))
        await asyncio.sleep(0.3)  # 페이지당 제한(0.1초)보다 오래 자리를 기다림
        calls_while_waiting = ocr.calls
        slots.release()
        await job
        return calls_while_waiting, deps

    calls_while_waiting, deps = run(scenario())

    assert calls_while_waiting == 0  # 자리가 나기 전에는 CLOVA를 부르지 않음
    assert deps.repo.doc.status == DocumentStatus.OCR_DONE  # 기다린 0.3초가 페이지 제한으로 세지지 않음


def test_waiting_for_slot_past_job_deadline_is_timeout():
    async def scenario():
        slots = asyncio.Semaphore(1)
        await slots.acquire()  # 자리가 끝내 나지 않음
        ocr = FakeOcr()
        doc = new_doc(processing_started_at=NOW - timedelta(seconds=89.9))  # 90초까지 0.1초 남음
        deps = make_deps(ocr=ocr, ocr_slots=slots, doc=doc)
        await asyncio.wait_for(sp.run_scan_job(deps, 42), 5)
        return ocr, deps

    ocr, deps = run(scenario())

    assert ocr.calls == 0
    assert deps.repo.doc.status == DocumentStatus.OCR_FAILED
    assert deps.repo.doc.fail_reason == FailReason.TIMEOUT


def test_ocr_waits_before_retry(monkeypatch):
    monkeypatch.setattr(sp, "OCR_RETRY_DELAY_SEC", 0.2)
    called_at = []

    class FlakyOcr(FakeOcr):
        async def read_page(self, image):
            called_at.append(time.perf_counter())
            return await super().read_page(image)

    deps = make_deps(ocr=FlakyOcr(fail_times=1))
    run(sp.run_scan_job(deps, 42))

    assert deps.repo.doc.status == DocumentStatus.OCR_DONE
    assert called_at[1] - called_at[0] >= 0.2  # 바로 다시 부르면 같은 호출 제한에 또 걸림


def test_cancelled_while_waiting_for_slot_does_not_call_clova():
    async def scenario():
        slots = asyncio.Semaphore(1)
        await slots.acquire()  # 다른 처방이 자리를 쓰는 중
        ocr = FakeOcr()
        deps = make_deps(ocr=ocr, ocr_slots=slots)
        job = asyncio.create_task(sp.run_scan_job(deps, 42))
        await asyncio.sleep(0.05)
        await deps.repo.expire(42)  # 기다리는 중에 회원이 취소
        slots.release()
        await job
        return ocr, deps

    ocr, deps = run(scenario())

    assert ocr.calls == 0
    assert deps.repo.doc.status == DocumentStatus.EXPIRED


def test_slot_returned_after_ocr_failure():
    async def scenario():
        slots = asyncio.Semaphore(1)
        failed = make_deps(ocr=FakeOcr(fail_times=99), ocr_slots=slots)
        await sp.run_scan_job(failed, 42)
        ok = make_deps(ocr=FakeOcr(), ocr_slots=slots)
        await asyncio.wait_for(sp.run_scan_job(ok, 42), 5)  # 자리가 안 돌아오면 여기서 멈춤
        return failed, ok

    failed, ok = run(scenario())

    assert failed.repo.doc.fail_reason == FailReason.OCR_ERROR
    assert ok.repo.doc.status == DocumentStatus.OCR_DONE
