"""워커가 1분마다 부르는 작업 (명세 7-G [내부] send_dose_pushes, app/worker.py cron). DB·푸시 서버 없이 확인합니다."""

import logging
from datetime import datetime
from unittest.mock import patch

from app import worker
from app.core import config
from app.jobs import dose_push
from app.jobs.dose_push import run_dose_pushes, web_push_send


class Recorder:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[datetime, object]] = []
        self.error = error

    async def __call__(self, now: datetime, send: object) -> None:
        self.calls.append((now, send))
        if self.error:
            raise self.error


def keys(private: str = "test-private-key", subject: str = "mailto:test@example.com"):
    return (
        patch.object(config, "VAPID_PRIVATE_KEY", private),
        patch.object(config, "VAPID_SUBJECT", subject),
    )


async def test_runs_send_with_real_sender_and_kst_now_when_keys_are_set() -> None:
    recorder = Recorder()
    key, subject = keys()

    with key, subject, patch.object(dose_push, "send_dose_pushes", recorder):
        await run_dose_pushes()

    [(now, send)] = recorder.calls
    assert send is web_push_send
    assert now.tzinfo is not None and now.utcoffset() == datetime.now(config.TIMEZONE).utcoffset()  # KST


async def test_skips_everything_without_vapid_keys() -> None:
    # 키가 없으면 이력 행도 만들지 않아야, 키를 넣은 뒤 10분 안의 회차는 보낼 수 있음
    for private, subject_value in (("", "mailto:test@example.com"), ("test-private-key", "")):
        recorder = Recorder()
        key, subject = keys(private, subject_value)

        with key, subject, patch.object(dose_push, "send_dose_pushes", recorder):
            await run_dose_pushes()

        assert recorder.calls == []


async def test_skips_when_subject_has_no_mailto_or_https_prefix(caplog) -> None:
    # 연락처 형식이 틀리면 푸시 서버로 가기 전 서명 단계에서 VapidException이 나 모두 api_error가 됨(12/21 폰 시험)
    for bad in ("you@example.com", "mailto:", "http://example.com", " mailto:a@b.com"):
        recorder = Recorder()
        key, subject = keys(subject=bad)

        with key, subject, patch.object(dose_push, "send_dose_pushes", recorder), caplog.at_level(logging.WARNING):
            await run_dose_pushes()

        assert recorder.calls == [], bad


async def test_sends_when_subject_is_mailto_or_https() -> None:
    for good in ("mailto:test@example.com", "https://daol.site"):
        recorder = Recorder()
        key, subject = keys(subject=good)

        with key, subject, patch.object(dose_push, "send_dose_pushes", recorder):
            await run_dose_pushes()

        assert len(recorder.calls) == 1, good


async def test_bad_subject_warning_does_not_log_the_value(caplog) -> None:
    key, subject = keys(subject="secret-person@example.com")

    with key, subject, patch.object(dose_push, "send_dose_pushes", Recorder()), caplog.at_level(logging.WARNING):
        await run_dose_pushes()

    assert "VAPID_SUBJECT" in caplog.text
    assert "secret-person" not in caplog.text


async def test_unexpected_error_does_not_escape_the_job() -> None:
    # 던지면 arq가 메시지·스택을 로그에 남기므로 종류 이름만 남기고 삼킴
    recorder = Recorder(error=RuntimeError("secret details"))
    key, subject = keys()

    with key, subject, patch.object(dose_push, "send_dose_pushes", recorder):
        await run_dose_pushes()

    assert len(recorder.calls) == 1


def test_worker_runs_the_job_every_minute() -> None:
    (job,) = [j for j in worker.WorkerSettings.cron_jobs if j.coroutine is worker.send_dose_pushes_job]
    assert (job.second, job.minute, job.hour) == (0, None, None)


async def test_worker_job_calls_run_dose_pushes() -> None:
    recorder = Recorder()
    key, subject = keys()

    with key, subject, patch.object(dose_push, "send_dose_pushes", recorder):
        await worker.send_dose_pushes_job({})

    assert len(recorder.calls) == 1
