"""처방 문서 저장소와 OCR 처리에서 공유하는 원본 보관 기간, 문서 상태와 예외."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from app.dtos.scan import DocType, DocumentStatus, FailReason, ScanStep

if TYPE_CHECKING:
    from app.core.exceptions import ErrorCode

IMAGE_TTL = timedelta(hours=3)  # image_delete_due_at


@dataclass
class ScanDoc:
    scan_id: int
    user_id: int
    status: DocumentStatus
    step: ScanStep | None
    doc_type: DocType
    processing_started_at: datetime  # 90초 기준. 업로드 시각, 문서 종류 다시 고르면 그 시각
    image_delete_due_at: datetime
    page_count: int
    fail_reason: FailReason | None = None
    parsed_result: dict | None = None
    prescription_id: int | None = None
    pages_left: bool = True  # document_pages.deleted_at이 빈 페이지가 있는지


class ScanStateError(Exception):
    """문서 상태·소유 때문에 처리할 수 없음. 라우터가 `state_error()`로 {code, message}(1-1)로 바꿔 돌려줍니다.

    code: NOT_FOUND / DOCUMENT_NOT_READY / DOCUMENT_ALREADY_CONFIRMED / DOCUMENT_EXPIRED
    """

    def __init__(self, code: ErrorCode):
        super().__init__(code.value)
        self.code = code
