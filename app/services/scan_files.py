"""처방 등록(scan) 파일 저장 연결 (#65) — 담당: AI A 채민

FileStore(로컬 폴더/S3, `app/services/file_store.py`, 재경)를 scan 흐름에 붙입니다.

- 저장 위치: 한 번 올린 묶음마다 `scans/{무작위 32자}/` 폴더 하나.
  사진은 메타데이터를 지운 `page-{번호}.jpg|png` 하나를 원본 대신 저장하고(file_path = image_path, #201),
  PDF는 원본 `file-{순서}.pdf`와 페이지마다 그린 `page-{번호}.png`를 따로 둡니다.
  문서 번호(scan_id)는 행을 만든 뒤에야 생기므로 폴더 이름에 넣지 않습니다.
- 문서 행을 만들기 전에 파일을 먼저 저장하고, 행 만들기가 실패하면 그 폴더를 지웁니다(start_scan).
- 확정·취소·정리 작업의 원본 삭제(scan_service.FileStore.delete_pages)는 `document_pages`에 적힌 경로를
  하나씩 지웁니다(ScanPageFiles). 이미 없는 파일이어도 에러 없이 넘어가서 여러 번 불러도 됩니다.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from app.dtos.scan import DocType, FailReason
from app.repositories.scan_contracts import ScanDoc
from app.repositories.scan_repository import NewPage
from app.services.file_store import FileStore as Storage
from app.services.scan_service import ScanFailed
from app.services.scan_upload import MIME_BY_KIND, PageImage, UploadedFile, UploadError, render_pdf

SCAN_PREFIX = "scans"

logger = logging.getLogger(__name__)


def new_batch_prefix() -> str:
    return f"{SCAN_PREFIX}/{uuid.uuid4().hex}"


async def save_upload(store: Storage, prefix: str, files: list[UploadedFile], pages: list[PageImage]) -> list[NewPage]:
    """사진 페이지 이미지와 PDF 원본을 prefix 폴더에 저장하고 document_pages 행 값을 돌려줍니다.

    PDF 페이지는 그림 경로(page-{n}.png)만 정해 두고, 그림은 읽기 작업이 그 경로에 그려 넣습니다(NFR-002).
    """
    # 해시는 받은 원본 바이트 기준. Pillow 버전·저장 설정이 바뀌어도 같은 사진이 같은 해시가 되게(#201)
    hashes = [hashlib.sha256(f.data).hexdigest() for f in files]
    pdf_paths: dict[int, str] = {}  # file_index → 저장한 PDF 원본 경로
    source_page: dict[int, int] = {}  # file_index → 그 파일 안에서 몇 번째 페이지인지
    result = []
    for p in pages:
        image_path = f"{prefix}/page-{p.page_no}.{p.image_kind}"
        if p.image is not None:
            image_path = await store.save(image_path, p.image, content_type=MIME_BY_KIND[p.image_kind])
        if p.mime_type == MIME_BY_KIND["pdf"]:
            if p.file_index not in pdf_paths:
                pdf_paths[p.file_index] = await store.save(
                    f"{prefix}/file-{p.file_index}.pdf", files[p.file_index].data, content_type=p.mime_type
                )
            file_path = pdf_paths[p.file_index]
        else:
            file_path = image_path  # 사진은 메타데이터를 지운 페이지 이미지를 원본 대신 저장(#201)
        source_page[p.file_index] = source_page.get(p.file_index, 0) + 1
        result.append(
            NewPage(
                page_no=p.page_no,
                original_name=p.original_name,
                mime_type=p.mime_type,
                file_size_bytes=p.file_size_bytes,
                file_hash=hashes[p.file_index],
                file_path=file_path,
                image_path=image_path,
                source_page_no=source_page[p.file_index],
            )
        )
    return result


@dataclass(frozen=True)
class NewScan:
    user_id: int
    doc_type: DocType
    now: datetime
    files: list[UploadedFile]
    pages: list[PageImage]


async def start_scan(
    store: Storage,
    create_scan: Callable[[int, DocType, datetime, list[NewPage]], Awaitable[ScanDoc]],
    scan: NewScan,
    *,
    prefix: str | None = None,
) -> ScanDoc:
    """파일 저장 → 문서·페이지 행 만들기. 중간에 실패하면 저장한 파일을 지우고 에러를 그대로 올립니다.

    행은 한 트랜잭션(create_scan)이라 실패하면 남지 않습니다. 읽기 작업 시작은 라우터가 합니다.
    """
    prefix = prefix or new_batch_prefix()
    try:
        new_pages = await save_upload(store, prefix, scan.files, scan.pages)
        return await create_scan(scan.user_id, scan.doc_type, scan.now, new_pages)
    except BaseException:
        try:
            await store.delete_prefix(prefix)
        except Exception as e:  # 원래 에러를 가리지 않음. 행이 없어 정리 작업도 못 찾으므로 기록은 남김
            logger.warning("scan upload rollback failed: prefix=%s error=%s", prefix, type(e).__name__)
        raise


class ScanPageFiles:
    """scan_service.FileStore 구현. 문서 한 건의 원본·페이지 이미지를 지우고, 읽기 전에 PDF 페이지를 그려 넣습니다.

    page_paths: scan_id → 그 문서의 file_path·image_path 목록(ScanRepository.page_paths)
    pdf_page_paths: scan_id → PDF 페이지의 (원본 경로, 원본 안 쪽 번호, image_path) 목록(ScanRepository.pdf_page_paths)
    """

    def __init__(
        self,
        store: Storage,
        page_paths: Callable[[int], Awaitable[list[str]]],
        pdf_page_paths: Callable[[int], Awaitable[list[tuple[str, int, str]]]],
    ) -> None:
        self._store = store
        self._page_paths = page_paths
        self._pdf_page_paths = pdf_page_paths

    async def draw_pdf_pages(self, scan_id: int) -> None:
        """PDF 페이지를 행에 적힌 image_path에 PNG로 그려 넣습니다. 사진만 있으면 아무것도 하지 않습니다.

        원본은 파일마다 한 번만 읽고, 그리기는 CPU를 써서 스레드에서 합니다(워커의 다른 작업을 막지 않게).
        깨진 PDF는 다시 그려도 똑같아서 ScanFailed(ocr_error). 원본이 없으면 FileNotFoundError를 그대로 올립니다
        (취소로 지운 건지는 읽기 작업이 문서 상태를 보고 판단).
        """
        by_file: dict[str, list[tuple[int, str]]] = {}
        for file_path, source_page_no, image_path in await self._pdf_page_paths(scan_id):
            by_file.setdefault(file_path, []).append((source_page_no, image_path))
        for file_path, pages in by_file.items():
            data = await self._store.read(file_path)
            try:
                images = await asyncio.to_thread(render_pdf, data)
            except UploadError as e:
                raise ScanFailed(FailReason.OCR_ERROR) from e
            for source_page_no, image_path in pages:
                await self._store.save(image_path, images[source_page_no - 1], content_type=MIME_BY_KIND["png"])

    async def delete_pages(self, scan_id: int) -> None:
        for path in await self._page_paths(scan_id):
            await self._store.delete(path)
