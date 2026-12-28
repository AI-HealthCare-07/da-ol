"""파일 저장소 연결(#65) DB 테스트: 로컬 저장소로 업로드 → 원본 이미지 조회 → 확정·취소 뒤 파일 없음.
conftest의 테스트 DB를 씁니다(docker compose의 db가 켜져 있어야 함)."""

import tempfile
from pathlib import Path

from fastapi import BackgroundTasks
from tortoise import timezone
from tortoise.contrib.test import TestCase

import app.services.scan_service as sp
from app.core.exceptions import ErrorCode
from app.dtos.scan import DocType, DocumentStatus
from app.models.documents import DocumentPage
from app.models.users import User
from app.repositories.scan_contracts import IMAGE_TTL, ScanStateError
from app.repositories.scan_repository import ScanRepository
from app.services.file_store import LocalFileStore
from app.services.prescription_service import create_prescription
from app.services.scan_files import NewScan, ScanPageFiles, start_scan
from app.services.scan_upload import UploadedFile, prepare_pages
from app.tests.scan.fakes import GOOD_LLM, FakeCatalog, FakeInstructions, FakeLlm, FakeOcr
from app.tests.scan.test_scan_confirm_db import confirm_request
from app.tests.scan.test_scan_upload import image_bytes, pdf_bytes


class ScanFileFlowDbTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.store = LocalFileStore(self.base)
        self.user = await User.create(kakao_id="kakao-scan-files", nickname="파일테스터")
        self.repo = ScanRepository(read_file=self.store.read)
        self.deps = sp.Deps(
            repo=self.repo,
            ocr=FakeOcr(),
            llm=FakeLlm((GOOD_LLM,)),
            catalog=FakeCatalog(),
            instructions=FakeInstructions(),
            files=ScanPageFiles(self.store, self.repo.page_paths, self.repo.pdf_page_paths),
            now=timezone.now,
        )
        self.jpg, self.pdf = image_bytes("JPEG"), pdf_bytes(2)

    async def asyncTearDown(self):
        self.tmp.cleanup()
        await super().asyncTearDown()

    def stored(self) -> list[Path]:
        return [p for p in self.base.rglob("*") if p.is_file()]

    async def upload(self) -> int:
        files = [UploadedFile("a.jpg", self.jpg), UploadedFile("b.pdf", self.pdf)]
        self.pages = prepare_pages(files)
        scan = NewScan(self.user.id, DocType.PRESCRIPTION, timezone.now(), files, self.pages)
        doc = await start_scan(self.store, self.repo.create_scan, scan)
        return doc.scan_id

    async def test_upload_saves_paths_and_image_is_readable(self):
        scan_id = await self.upload()

        rows = await DocumentPage.filter(document_id=scan_id).order_by("page_no")
        assert [r.source_page_no for r in rows] == [1, 1, 2]
        assert rows[1].file_path == rows[2].file_path != rows[1].image_path  # PDF 원본은 페이지끼리 같은 경로
        assert len(self.stored()) == 2  # 사진 + PDF 원본. PDF 쪽 그림은 읽기 작업이 그림(NFR-002)
        with self.assertRaises(ScanStateError) as e:  # 읽는 중에는 원본 보기 전(사진·PDF 같음)
            await sp.get_page_image(self.deps, scan_id, 1, self.user.id)
        assert e.exception.code == ErrorCode.DOCUMENT_NOT_READY

        await sp.run_scan_job(self.deps, scan_id)  # 그리기 → 읽기
        assert (await self.repo.get(scan_id)).status == DocumentStatus.OCR_DONE
        assert len(self.stored()) == 4
        # 사진은 EXIF를 지우며 다시 저장한 바이트가 저장·전송됨(#201). 원본 바이트가 아님
        assert await sp.get_page_image(self.deps, scan_id, 1, self.user.id) == (self.pages[0].image, "image/jpeg")
        image, media_type = await sp.get_page_image(self.deps, scan_id, 3, self.user.id)
        assert media_type == "image/png" and image.startswith(b"\x89PNG")
        assert len(await self.repo.page_paths(scan_id)) == 4  # jpg + pdf 원본 + 그린 페이지 2 (중복 없이)

    async def test_confirm_deletes_files(self):
        scan_id = await self.upload()
        await self.repo.save_masked_lines(scan_id, [{"page_no": 1, "line_idx": 0, "words": [["가상정5mg", 0.95]]}])
        await self.repo.finish_ocr_done(scan_id, {"masked": True, "drugs": [{"line_no": 1}]})

        await sp.confirm_scan(
            self.deps, scan_id, self.user.id, confirm_request(), create_prescription, background_tasks=BackgroundTasks()
        )

        assert self.stored() == []  # 확정 후 원본이 남지 않음
        assert not await DocumentPage.filter(document_id=scan_id, deleted_at__isnull=True).exists()
        with self.assertRaises(ScanStateError) as e:
            await sp.get_page_image(self.deps, scan_id, 1, self.user.id)
        assert e.exception.code == ErrorCode.DOCUMENT_EXPIRED

    async def test_cancel_deletes_files(self):
        scan_id = await self.upload()

        await sp.cancel_scan(self.deps, scan_id, self.user.id)

        assert self.stored() == []

    async def test_cleanup_deletes_files_after_due(self):
        scan_id = await self.upload()
        later = timezone.now() + IMAGE_TTL
        self.deps.now = lambda: later

        await sp.run_cleanup(self.deps, await self.repo.cleanup_candidates(later))

        assert self.stored() == []
        assert (await self.repo.get(scan_id)).pages_left is False

    async def test_page_image_missing_page_and_missing_file(self):
        scan_id = await self.upload()

        assert await self.repo.page_image(scan_id, 9) is None
        (self.base / (await DocumentPage.get(document_id=scan_id, page_no=1)).image_path).unlink()
        assert await self.repo.page_image(scan_id, 1) is None  # 파일이 없으면 404로 처리
