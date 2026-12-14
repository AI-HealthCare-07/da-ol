"""처방 등록(scan) DB 연결 — scan_service.ScanRepo의 Tortoise 구현. 담당: AI A 채민

- conn을 받는 메서드는 그 트랜잭션 안에서 실행합니다(확정·취소·다시 고르기처럼 "잠그고 확인 후 바꾸기").
- 읽기 작업이 끝날 때 상태를 바꾸는 메서드(finish_ocr_done/failed)는 "아직 uploaded일 때만" 바꾸는
  조건부 UPDATE라서, 그사이 회원이 취소(expired)하거나 시간 초과로 바뀐 문서를 덮어쓰지 않습니다.
- parsed_result·masked_lines는 마스킹한 JSON을 AES-256으로 암호화해 저장합니다(NFR-004, #104).
  암호화·복호화는 _encode/_decode 두 곳에서만 합니다(app/core/crypto.py). DB에서 직접 보면 "v1:..." 글자만 보여요.
- document_pages.ocr_text(ERD '암호화' 칸)는 지금 저장하지 않습니다. 같은 내용은 masked_lines에 있고 확정·만료 때
  비워지기 때문입니다(#125). 혹시 평문이 들어오면 앱 시작 확인이 막고 encrypt_plain_rows가 암호화합니다.
- 시각은 tortoise.timezone.now()와 같은 기준으로 넘겨 주세요(Deps.now).
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from tortoise.expressions import Q
from tortoise.transactions import in_transaction

from app.core.crypto import TOKEN_PREFIX, decrypt_json, decrypt_text, encrypt_json, encrypt_text, is_encrypted
from app.core.exceptions import ErrorCode
from app.dtos.scan import DocType, DocumentStatus, FailReason, ScanStep
from app.models.documents import DocumentPage, MedicalDocument
from app.models.enums import TextSource
from app.models.prescriptions import Prescription
from app.services.scan_service import IMAGE_TTL, ScanDoc, ScanStateError

OPEN_STATUSES = (DocumentStatus.UPLOADED, DocumentStatus.OCR_DONE, DocumentStatus.OCR_FAILED)


@dataclass(frozen=True)
class NewPage:
    """document_pages 한 행. 파일은 FileStore로 먼저 저장하고 그 경로를 넣습니다."""

    page_no: int
    original_name: str | None
    mime_type: str
    file_size_bytes: int
    file_hash: str  # 원본 파일 SHA-256
    file_path: str  # 원본 파일(PDF면 여러 페이지가 같은 경로)
    image_path: str  # OCR·원본 보기용 페이지 이미지
    source_page_no: int = 1  # 원본 파일 안의 페이지(PDF), 이미지는 1


ENCRYPTED_FIELDS = ("parsed_result", "masked_lines")


def _encode(value: Any) -> str:
    """마스킹한 값 → JSON → AES-256 암호화(NFR-004)."""
    return encrypt_json(value)


def _decode(text: str | None) -> Any:
    return decrypt_json(text)


async def check_stored_rows_readable() -> None:
    """저장된 값을 지금 키로 풀 수 있는지 한 행만 확인합니다. 앱 시작 때 부릅니다(app/main.py).

    키가 암호화할 때와 다르거나, 암호화 전에 저장된 평문 행이 남아 있으면 DecryptionError로 시작을 멈춥니다.
    평문 행은 scripts/encrypt_scan_rows.py(encrypt_plain_rows)로 바꿀 수 있어요.
    """
    # 칸마다 평문 행이 하나라도 있으면 막고(오래된 평문 위에 새 암호문이 있어도), 최신 행으로 키를 확인 (#252 리뷰)
    for name in ENCRYPTED_FIELDS:
        docs = MedicalDocument.filter(**{f"{name}__isnull": False})
        plain = await docs.exclude(**{f"{name}__startswith": TOKEN_PREFIX}).first().values_list(name, flat=True)
        latest = await docs.order_by("-id").first().values_list(name, flat=True)
        for text in (plain, latest):
            if text is not None:
                _decode(text)
    # ocr_text(#125)도 같은 방식. 지금은 저장하지 않아 보통 행이 없음
    pages = DocumentPage.filter(ocr_text__isnull=False)
    plain = await pages.exclude(ocr_text__startswith=TOKEN_PREFIX).first().values_list("ocr_text", flat=True)
    latest = await pages.order_by("-id").first().values_list("ocr_text", flat=True)
    for text in (plain, latest):
        if text is not None:
            decrypt_text(text)


async def encrypt_plain_rows() -> int:
    """평문으로 저장된 parsed_result·masked_lines(#104)와 document_pages.ocr_text(#125)를 암호화합니다.
    바꾼 행 수(문서 + 페이지)를 돌려줌.

    이미 암호화된 값("v1:")은 건너뛰므로 여러 번 실행해도 됩니다. parsed_result·masked_lines는 JSON인지 확인한 뒤,
    ocr_text는 글자 그대로 암호화합니다.
    """
    changed = 0
    q = Q(parsed_result__isnull=False) | Q(masked_lines__isnull=False)
    for doc in await MedicalDocument.filter(q).only("id", *ENCRYPTED_FIELDS):
        updates = {}
        for name in ENCRYPTED_FIELDS:
            value = getattr(doc, name)
            if value is not None and not is_encrypted(value):
                json.loads(value)  # 평문 JSON이 아니면 여기서 멈춤(무엇인지 모르는 값은 건드리지 않음)
                updates[name] = encrypt_text(value)
        if updates:
            await MedicalDocument.filter(id=doc.id).update(**updates)
            changed += 1
    plain_pages = DocumentPage.filter(ocr_text__isnull=False).exclude(ocr_text__startswith=TOKEN_PREFIX)
    for page_id, text in await plain_pages.values_list("id", "ocr_text"):
        await DocumentPage.filter(id=page_id).update(ocr_text=encrypt_text(text))
        changed += 1
    return changed


class ScanRepository:
    """scan_service.ScanRepo 구현.

    read_file: 페이지 이미지 경로 → 바이트(FileStore). 로컬 폴더/S3는 FileStore가 정합니다.
    """

    def __init__(self, read_file: Callable[[str], Awaitable[bytes]] | None = None) -> None:
        self._read_file = read_file

    # ------------------------------------------------------------------
    # 트랜잭션·조회
    # ------------------------------------------------------------------
    def transaction(self):
        return in_transaction()

    async def get(self, scan_id: int, *, for_update: bool = False, conn: Any = None) -> ScanDoc:
        query = MedicalDocument.filter(id=scan_id)
        if conn is not None:
            query = query.using_db(conn)
        if for_update:
            query = query.select_for_update()
        doc = await query.first()
        if doc is None:
            raise ScanStateError(ErrorCode.NOT_FOUND)
        return await self._to_scan_doc(doc, conn)

    async def _to_scan_doc(self, doc: MedicalDocument, conn: Any = None) -> ScanDoc:
        pages = DocumentPage.filter(document_id=doc.id)
        prescriptions = Prescription.filter(document_id=doc.id)
        if conn is not None:
            pages, prescriptions = pages.using_db(conn), prescriptions.using_db(conn)
        page_count = await pages.count()
        pages_left = await pages.filter(deleted_at__isnull=True).exists()
        prescription_id = await prescriptions.first().values_list("id", flat=True)
        return ScanDoc(
            scan_id=doc.id,
            user_id=doc.user_id,  # type: ignore[attr-defined]
            status=DocumentStatus(doc.status),
            step=ScanStep(doc.step) if doc.step else None,
            doc_type=DocType(doc.doc_type),
            processing_started_at=doc.processing_started_at or doc.created_at,
            image_delete_due_at=doc.image_delete_due_at,
            page_count=page_count,
            fail_reason=FailReason(doc.fail_reason) if doc.fail_reason else None,
            parsed_result=_decode(doc.parsed_result),
            prescription_id=prescription_id,
            pages_left=pages_left,
        )

    # ------------------------------------------------------------------
    # POST /scans
    # ------------------------------------------------------------------
    async def count_scans_since(self, user_id: int, since: datetime) -> int:
        """하루 올린 횟수(6장 하루 20회). 취소·만료(expired)된 문서도 셉니다."""
        return await MedicalDocument.filter(user_id=user_id, created_at__gte=since).count()

    async def create_scan(self, user_id: int, doc_type: DocType, now: datetime, pages: list[NewPage]) -> ScanDoc:
        """문서 + 페이지 행을 한 트랜잭션으로 만듭니다(uploaded / reading, 업로드 + 3시간 뒤 삭제)."""
        async with in_transaction() as conn:
            doc = await MedicalDocument.create(
                user_id=user_id,
                doc_type=doc_type.value,
                status=DocumentStatus.UPLOADED.value,
                step=ScanStep.READING.value,
                image_delete_due_at=now + IMAGE_TTL,
                processing_started_at=now,
                using_db=conn,
            )
            await DocumentPage.bulk_create(
                [
                    DocumentPage(
                        document_id=doc.id,
                        page_no=p.page_no,
                        original_name=p.original_name,
                        mime_type=p.mime_type,
                        file_size_bytes=p.file_size_bytes,
                        file_hash=p.file_hash,
                        file_path=p.file_path,
                        source_page_no=p.source_page_no,
                        image_path=p.image_path,
                    )
                    for p in pages
                ],
                using_db=conn,
            )
            return await self._to_scan_doc(doc, conn)

    # ------------------------------------------------------------------
    # 읽기 작업(run_scan_job)
    # ------------------------------------------------------------------
    async def set_step(self, scan_id: int, step: ScanStep) -> None:
        await MedicalDocument.filter(id=scan_id, status=DocumentStatus.UPLOADED.value).update(step=step.value)

    async def finish_ocr_done(self, scan_id: int, parsed_result: dict) -> bool:
        updated = await MedicalDocument.filter(id=scan_id, status=DocumentStatus.UPLOADED.value).update(
            status=DocumentStatus.OCR_DONE.value, step=None, fail_reason=None, parsed_result=_encode(parsed_result)
        )
        return updated > 0

    async def finish_ocr_failed(self, scan_id: int, reason: FailReason) -> bool:
        updated = await MedicalDocument.filter(id=scan_id, status=DocumentStatus.UPLOADED.value).update(
            status=DocumentStatus.OCR_FAILED.value, step=None, fail_reason=reason.value
        )
        return updated > 0

    async def page_images(self, scan_id: int) -> list[tuple[int, bytes]]:
        if self._read_file is None:
            raise RuntimeError("ScanRepository에 read_file(FileStore)이 연결되지 않았어요")
        pages = (
            await DocumentPage.filter(document_id=scan_id, deleted_at__isnull=True)
            .order_by("page_no")
            .values_list("page_no", "image_path")
        )
        return [(page_no, await self._read_file(path)) for page_no, path in pages]

    async def pdf_pages(self, scan_id: int) -> dict[int, tuple[bytes, int]]:
        """전자 PDF 바로 읽기(REQ-OCR-002 2차)용: page_no → (원본 PDF 바이트, 원본 안 쪽 번호 source_page_no).

        PDF에서 나온 지우지 않은 페이지만 담고, 같은 원본 파일은 한 번만 읽습니다.
        """
        if self._read_file is None:
            raise RuntimeError("ScanRepository에 read_file(FileStore)이 연결되지 않았어요")
        pages = (
            await DocumentPage.filter(document_id=scan_id, mime_type="application/pdf", deleted_at__isnull=True)
            .order_by("page_no")
            .values_list("page_no", "file_path", "source_page_no")
        )
        originals: dict[str, bytes] = {}
        result: dict[int, tuple[bytes, int]] = {}
        for page_no, path, source_page_no in pages:
            if path not in originals:
                originals[path] = await self._read_file(path)
            result[page_no] = (originals[path], source_page_no)
        return result

    async def mark_pdf_text_pages(self, scan_id: int, page_nos: list[int]) -> None:
        """전자 PDF에서 바로 읽은 페이지의 text_source를 pdf_text로(REQ-OCR-002 2차). 나머지는 기본값 ocr."""
        await DocumentPage.filter(document_id=scan_id, page_no__in=page_nos).update(text_source=TextSource.PDF_TEXT)

    async def page_image(self, scan_id: int, page_no: int) -> tuple[str, bytes] | None:
        """원본 보기(GET .../pages/{page_no}/image)용 (image_path, 바이트). 없는 페이지·이미 지운 페이지면 None."""
        if self._read_file is None:
            raise RuntimeError("ScanRepository에 read_file(FileStore)이 연결되지 않았어요")
        path = (
            await DocumentPage.filter(document_id=scan_id, page_no=page_no, deleted_at__isnull=True)
            .first()
            .values_list("image_path", flat=True)
        )
        if path is None:
            return None
        try:
            return path, await self._read_file(path)
        except FileNotFoundError:  # 행은 남았는데 파일이 지워진 경우(삭제 도중 등)
            return None

    async def page_paths(self, scan_id: int) -> list[str]:
        """문서의 원본·페이지 이미지 경로(중복 없이). 원본 삭제(ScanPageFiles)가 씁니다.

        이미 지운 페이지도 넣습니다. 지우다 실패했으면 다음 정리 때 다시 지워야 하고, 없는 파일은 그냥 넘어가요.
        """
        rows = await DocumentPage.filter(document_id=scan_id).order_by("page_no").values_list("file_path", "image_path")
        return list(dict.fromkeys(path for row in rows for path in row))

    async def pdf_page_paths(self, scan_id: int) -> list[tuple[str, int, str]]:
        """PDF 페이지 행의 (원본 경로, 원본 안 쪽 번호, 그려 넣을 이미지 경로)를 page_no 순서로. 읽기 전 PDF 그리기가 씁니다.

        지운 페이지는 넣지 않습니다. 취소·정리로 지운 뒤에 그림을 다시 만들지 않게요.
        """
        rows = (
            await DocumentPage.filter(document_id=scan_id, mime_type="application/pdf", deleted_at__isnull=True)
            .order_by("page_no")
            .values_list("file_path", "source_page_no", "image_path")
        )
        return [(file_path, source_page_no, image_path) for file_path, source_page_no, image_path in rows]

    async def save_masked_lines(self, scan_id: int, lines: list[dict]) -> None:
        # 읽는 중(uploaded)일 때만 저장. OCR 도중 회원이 취소하면 expire()가 비운 뒤에 다시 저장돼
        # 만료 문서에 가린 줄이 남는 것을 막음(NFR-004, #96 리뷰)
        await MedicalDocument.filter(id=scan_id, status=DocumentStatus.UPLOADED.value).update(
            masked_lines=_encode(lines)
        )

    async def load_masked_lines(self, scan_id: int) -> list[dict]:
        text = await MedicalDocument.filter(id=scan_id).first().values_list("masked_lines", flat=True)
        return _decode(text) or []

    async def owner_name(self, scan_id: int) -> str | None:
        """문서 주인의 User.name. 표지 없는 이름도 가리는 데 씁니다(#165). 추가 정보 입력 전이면 None."""
        return await MedicalDocument.filter(id=scan_id).first().values_list("user__name", flat=True)

    # ------------------------------------------------------------------
    # PATCH /scans (고친 값 저장·문서 종류 다시 고르기)
    # ------------------------------------------------------------------
    async def save_parsed_result(self, scan_id: int, parsed_result: dict, *, conn: Any = None) -> None:
        # 고친 값 저장(PATCH ①)은 확인 화면(ocr_done)일 때만. 그사이 만료·확정된 문서에 다시 쓰지 않음
        query = MedicalDocument.filter(id=scan_id, status=DocumentStatus.OCR_DONE.value)
        if conn is not None:
            query = query.using_db(conn)
        await query.update(parsed_result=_encode(parsed_result))

    async def set_reprocessing(self, scan_id: int, doc_type: DocType, now: datetime, *, conn: Any = None) -> None:
        """문서 종류를 다시 골라 정리만 다시 함: uploaded / structuring, 90초 기준 시각을 지금으로."""
        query = MedicalDocument.filter(id=scan_id)
        if conn is not None:
            query = query.using_db(conn)
        await query.update(
            doc_type=doc_type.value,
            status=DocumentStatus.UPLOADED.value,
            step=ScanStep.STRUCTURING.value,
            processing_started_at=now,
            parsed_result=None,
            fail_reason=None,
        )

    # ------------------------------------------------------------------
    # 취소·만료·정리
    # ------------------------------------------------------------------
    async def expire(self, scan_id: int, *, conn: Any = None) -> None:
        """status=expired, 인식 결과·가린 줄 비우기(NFR-004). 행은 남겨 하루 20회에 셈."""
        query = MedicalDocument.filter(id=scan_id)
        if conn is not None:
            query = query.using_db(conn)
        await query.update(status=DocumentStatus.EXPIRED.value, step=None, parsed_result=None, masked_lines=None)

    async def mark_pages_deleted(self, scan_id: int, now: datetime) -> None:
        await DocumentPage.filter(document_id=scan_id, deleted_at__isnull=True).update(deleted_at=now)

    async def cleanup_candidates(self, now: datetime) -> list[ScanDoc]:
        """정리 작업 후보: 3시간 지난 미확정 문서, 또는 확정·만료됐는데 사진이 남은 문서."""
        due = Q(status__in=[s.value for s in OPEN_STATUSES], image_delete_due_at__lte=now)
        # 페이지 테이블을 붙일 때 페이지가 없는 문서는 빈 칸으로 붙어 deleted_at IS NULL에 맞으므로,
        # 실제 페이지 행이 있을 때만(pages__id__isnull=False) 고름 (#96 리뷰: 페이지 없는 시드 확정 문서)
        closed_with_pages = Q(
            status__in=[DocumentStatus.CONFIRMED.value, DocumentStatus.EXPIRED.value],
            pages__id__isnull=False,
            pages__deleted_at__isnull=True,
        )
        docs = await MedicalDocument.filter(due | closed_with_pages).distinct()
        return [await self._to_scan_doc(d) for d in docs]


KST = timezone(timedelta(hours=9))  # 한국은 서머타임이 없어 고정 +9시간(Windows에서 tzdata 없이도 동작)


def kst_day_start(now: datetime) -> datetime:
    """하루 20회를 셀 '오늘'의 시작(한국 시간 자정)."""
    if now.tzinfo is None:  # Tortoise use_tz=False면 이미 Asia/Seoul 기준의 시간대 없는 시각
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    return now.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
