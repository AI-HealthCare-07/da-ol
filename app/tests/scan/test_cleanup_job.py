"""정리 작업 진입점(#105) 테스트. DB 테스트는 conftest의 테스트 DB를 씁니다(docker compose의 db가 켜져 있어야 함)."""

import logging
import tempfile
from datetime import timedelta
from pathlib import Path

from tortoise import timezone
from tortoise.contrib.test import TestCase

import app.services.scan_service as sp
from app.dtos.scan import DocType, DocumentStatus
from app.jobs import cleanup
from app.models.documents import MedicalDocument
from app.models.users import User
from app.repositories.scan_contracts import IMAGE_TTL
from app.services.file_store import LocalFileStore
from app.services.scan_files import NewScan, start_scan
from app.services.scan_upload import UploadedFile, prepare_pages
from app.tests.scan.fakes import run
from app.tests.scan.test_scan_upload import image_bytes


class FlakyRepo:
    """첫 주기에는 처방 내용이 담긴 에러를 내고, 그다음부터는 후보 없음."""

    def __init__(self):
        self.calls = 0

    async def cleanup_candidates(self, now):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("가상정5mg 1일 3회")
        return []


def flaky_deps(repo) -> sp.Deps:
    return sp.Deps(repo=repo, ocr=None, llm=None, catalog=None, instructions=None, files=None, now=timezone.now)


def test_failure_is_retried_next_cycle_and_logs_only_error_type(caplog):
    # async 테스트 대신 run(): 뒤에 도는 DB 테스트(TestCase)와 이벤트 루프가 섞이지 않게 함
    repo, slept, purged = FlakyRepo(), [], []

    async def fake_sleep(seconds):
        slept.append(seconds)

    async def fake_purge(now):
        purged.append(now)
        return 0

    with caplog.at_level(logging.WARNING, logger=cleanup.__name__):
        run(cleanup.run_forever(flaky_deps(repo), sleep=fake_sleep, cycles=3, purge_tokens=fake_purge))

    assert repo.calls == 3  # 실패해도 멈추지 않음
    assert len(purged) == 3  # 원본 정리가 실패한 주기에도 토큰 정리는 돎(#51)
    assert slept == [cleanup.INTERVAL_SECONDS] * 2  # 마지막 주기 뒤에는 기다리지 않음
    assert "error=RuntimeError" in caplog.text
    assert "가상정" not in caplog.text


def test_token_purge_failure_does_not_stop_scan_cleanup(caplog):
    repo = FlakyRepo()
    repo.calls = 1  # 처음부터 후보 없음

    async def fake_sleep(seconds):
        pass

    async def broken_purge(now):
        raise ConnectionError("db down")

    with caplog.at_level(logging.WARNING, logger=cleanup.__name__):
        run(cleanup.run_forever(flaky_deps(repo), sleep=fake_sleep, cycles=2, purge_tokens=broken_purge))

    assert repo.calls == 3  # 두 주기 모두 원본 정리를 함
    assert "refresh token cleanup failed: error=ConnectionError" in caplog.text


def test_demo_purge_runs_every_cycle_and_failure_does_not_stop_others(caplog):
    # 24시간 지난 데모 회원 정리(REQ-USER-014)도 주기마다 돌고, 실패해도 다른 정리는 계속 돎
    repo = FlakyRepo()
    repo.calls = 1  # 처음부터 후보 없음
    tokens, demos = [], []

    async def fake_sleep(seconds):
        pass

    async def fake_tokens(now):
        tokens.append(now)
        return 0

    async def broken_demo_purge(now):
        demos.append(now)
        raise ConnectionError("db down")

    async def no_withdrawn(now):
        return 0

    with caplog.at_level(logging.WARNING, logger=cleanup.__name__):
        run(
            cleanup.run_forever(
                flaky_deps(repo),
                sleep=fake_sleep,
                cycles=2,
                purge_tokens=fake_tokens,
                purge_users=no_withdrawn,
                purge_demo_users=broken_demo_purge,
            )
        )

    assert (len(demos), len(tokens), repo.calls) == (2, 2, 3)
    assert "demo user purge failed: error=ConnectionError" in caplog.text


class CleanupJobDbTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.store = LocalFileStore(self.base)
        self.deps = cleanup.build_cleanup_deps(self.store)
        self.user = await User.create(kakao_id="kakao-cleanup-job", nickname="정리테스터")
        self.jpg = image_bytes("JPEG")

    async def asyncTearDown(self):
        self.tmp.cleanup()
        await super().asyncTearDown()

    async def upload(self, now) -> int:
        files = [UploadedFile("a.jpg", self.jpg)]
        scan = NewScan(self.user.id, DocType.PRESCRIPTION, now, files, prepare_pages(files))
        doc = await start_scan(self.store, self.deps.repo.create_scan, scan)
        return doc.scan_id

    def stored(self) -> set[str]:
        return {p.relative_to(self.base).as_posix() for p in self.base.rglob("*") if p.is_file()}

    async def test_run_once_cleans_due_and_closed_documents(self):
        now = timezone.now()
        due = await self.upload(now - IMAGE_TTL - timedelta(minutes=1))  # 3시간 지난 미확정
        fresh = await self.upload(now)  # 아직 3시간 안 됨
        confirmed = await self.upload(now)  # 확정됐는데 사진이 남음(지우다 실패한 경우)
        await MedicalDocument.filter(id=confirmed).update(status=DocumentStatus.CONFIRMED.value)
        seed = await MedicalDocument.create(  # 시드처럼 페이지 없는 확정 문서
            user=self.user,
            doc_type=DocType.PRESCRIPTION.value,
            status=DocumentStatus.CONFIRMED.value,
            image_delete_due_at=now - timedelta(hours=4),
        )
        fresh_paths = set(await self.deps.repo.page_paths(fresh))

        count = await cleanup.run_once(self.deps)

        assert count == 2  # due, confirmed만. 시드·아직 안 된 문서는 후보가 아님
        due_doc = await self.deps.repo.get(due)
        assert due_doc.status == DocumentStatus.EXPIRED and not due_doc.pages_left
        assert not (await self.deps.repo.get(confirmed)).pages_left
        assert (await self.deps.repo.get(fresh)).status == DocumentStatus.UPLOADED
        assert self.stored() == fresh_paths  # 남은 파일은 아직 안 된 문서 것뿐
        assert seed.id not in {d.scan_id for d in await self.deps.repo.cleanup_candidates(now)}

        assert await cleanup.run_once(self.deps) == 0  # 다시 돌려도 할 일 없음
