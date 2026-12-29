"""POST /scans 파일 검사 (명세 6장 POST /scans, 6-3 에러 코드) — 담당: AI A 채민

요청을 받을 때 크기·형식·암호·손상·페이지 수를 모두 검사하고, 통과하면 페이지 목록을 돌려줍니다.
통과한 경우에만 202를 돌려주므로(명세 비고) 이 단계에서 실패하면 문서 행을 만들지 않습니다.

- 형식은 확장자가 아니라 파일 내용(앞 몇 바이트)으로 판단합니다.
- PDF는 그 파일 자리에 페이지를 펼쳐서 번호를 매깁니다(사진 1장 + 3쪽 PDF → 1, 2, 3, 4).
  페이지를 PNG로 그리는 일은 업로드가 아니라 읽기 작업(워커)이 render_pdf로 합니다(NFR-002).
- 검사 순서: 크기(싸게 먼저) → 형식 → 열기(암호·손상) → 전체 페이지 수.
- 프로필 사진(7-F)도 `sanitize_image()`로 같은 검사를 씁니다.
- 사진(jpg·png)은 EXIF(위치·기기 정보 등)를 모두 지우고 다시 저장합니다(#201). 방향 정보도 같이 지워지므로
  `exif_transpose()`로 픽셀을 먼저 세웁니다. 이 바이트가 저장소 저장과 CLOVA 전송에 같이 쓰입니다.
  색 정보(ICC)는 위치가 없고 빠지면 사진 색이 바래서 남깁니다. `file_hash`·`file_size_bytes`는 원본 기준입니다.

DB·외부 호출이 없는 순수 함수입니다. 라우터는 UploadError를 1-1 에러 형식으로 바꿔 돌려줍니다.
"""

from __future__ import annotations

import io
import threading
import warnings
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Protocol

import pypdfium2 as pdfium
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.exceptions import ErrorCode
from app.services.pdf_text import PDFIUM_LOCK
from app.services.scan_service import MAX_FILE_BYTES, MAX_PAGES, MAX_TOTAL_BYTES

# PDF 그리기 배율. 1 = 72dpi. 2 ≈ 144dpi로 처방전 글자를 읽기에 충분하고 메모리도 적게 씀(12/9 메모리 측정 때 조정)
PDF_RENDER_SCALE = 2.0
# 그린 PDF 페이지의 긴 변 상한(픽셀). 페이지 크기가 비정상적으로 큰 PDF가 메모리를 다 쓰지 않게 배율을 줄임.
# A4는 2배율이면 1190×1684라 보통 처방전에는 영향 없음
MAX_RENDER_SIDE = 4000
# 사진 픽셀 수 상한. 작은 파일이 열면 엄청 커지는 사진(압축 폭탄)을 막음. 휴대폰 사진(약 1200만~5000만)보다 넉넉하게
MAX_IMAGE_PIXELS = 40_000_000
_PDFIUM_PASSWORD_ERROR = 4  # FPDF_ERR_PASSWORD
# 메타데이터를 지우며 다시 저장할 때 JPEG 품질. 95면 글자 가장자리가 원본과 눈으로 구분되지 않음(#201)
JPEG_QUALITY = 95
# 사진을 픽셀로 풀어 다시 저장하는 일은 프로세스 안에서 한 번에 한 장만(#201 리뷰).
# 업로드는 run_in_threadpool에서 돌고 Pillow는 풀기·압축 중 GIL을 놓아서, 제한이 없으면 동시 요청 수만큼 겹침
# (아이폰 원본 1장 약 +190 MiB, 동시 5개 +936 MiB. docs/memory_measurement.md 3-5). Dockerfile의 MALLOC_ARENA_MAX와 같이 씀
_REENCODE_LIMIT = threading.BoundedSemaphore(1)

MIME_BY_KIND = {"jpg": "image/jpeg", "png": "image/png", "pdf": "application/pdf"}

# 6-3 화면 문구
MESSAGES = {
    ErrorCode.FILE_TOO_LARGE: "파일 용량이 너무 커요. 한 개에 10MB, 모두 합쳐 30MB까지 올릴 수 있어요",
    ErrorCode.UNSUPPORTED_FILE_TYPE: "jpg, png, pdf 파일만 올릴 수 있어요",
    ErrorCode.ENCRYPTED_PDF: "암호가 걸린 PDF는 읽을 수 없어요. 암호를 푼 파일이나 사진으로 올려 주세요",
    ErrorCode.INVALID_FILE: "파일을 열 수 없어요. 다른 파일로 다시 올려 주세요",
    ErrorCode.TOO_MANY_PAGES: f"한 번에 {MAX_PAGES}장까지 올릴 수 있어요",
}
STATUS_CODES = {
    ErrorCode.FILE_TOO_LARGE: 413,
    ErrorCode.UNSUPPORTED_FILE_TYPE: 415,
    ErrorCode.ENCRYPTED_PDF: 422,
    ErrorCode.INVALID_FILE: 422,
    ErrorCode.TOO_MANY_PAGES: 422,
}


class UploadError(Exception):
    """파일 검사 실패. 라우터가 {code, message}(1-1)로 바꿔 돌려줍니다. 메시지에 파일 내용은 넣지 않습니다."""

    def __init__(self, code: ErrorCode, file_index: int | None = None) -> None:
        super().__init__(code.value)
        self.code = code
        self.status_code = STATUS_CODES[code]
        self.message = MESSAGES[code]
        self.file_index = file_index  # 몇 번째 파일 때문인지(0부터). 합계 초과·페이지 초과는 None


@dataclass(frozen=True)
class UploadedFile:
    name: str | None
    data: bytes


@dataclass(frozen=True)
class PageImage:
    """document_pages 한 행이 될 페이지. image는 OCR에 보낼 jpg·png 바이트.

    PDF 페이지는 image가 None입니다. 읽기 작업이 image_kind(png) 경로에 그려 넣습니다(NFR-002).
    """

    page_no: int  # 1부터, 올린 순서대로(PDF는 그 자리에 펼침)
    file_index: int  # 몇 번째 파일에서 나왔는지(0부터)
    original_name: str | None
    mime_type: str  # 원본 파일 형식(document_pages.mime_type)
    file_size_bytes: int  # 원본 파일 크기. PDF는 페이지마다 같은 값(ERD)
    image: bytes | None
    image_kind: str  # "jpg" / "png" (CLOVA 요청 format)


class ReadableUpload(Protocol):
    """FastAPI UploadFile과 같은 모양(이름 + async read)."""

    filename: str | None

    async def read(self, size: int = -1) -> bytes: ...


async def read_uploads(uploads: list[ReadableUpload]) -> list[UploadedFile]:
    """업로드 파일을 한 개당 MAX_FILE_BYTES + 1바이트까지만 읽습니다.

    다 읽은 뒤에 크기를 재면 아주 큰 파일이 메모리에 통째로 올라오므로, 한도를 넘는 순간 FILE_TOO_LARGE로 막습니다.
    합계(30MB)는 읽으면서 더해 보고, 넘으면 남은 파일은 읽지 않습니다.
    """
    files: list[UploadedFile] = []
    total = 0
    for i, upload in enumerate(uploads):
        data = await upload.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise UploadError(ErrorCode.FILE_TOO_LARGE, i)
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise UploadError(ErrorCode.FILE_TOO_LARGE)
        files.append(UploadedFile(upload.filename, data))
    return files


def detect_kind(data: bytes) -> str | None:
    """파일 앞부분으로 형식을 판단합니다. jpg·png·pdf가 아니면 None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.lstrip()[:5] == b"%PDF-":
        return "pdf"
    return None


def _check_sizes(files: list[UploadedFile]) -> None:
    for i, f in enumerate(files):
        if len(f.data) > MAX_FILE_BYTES:
            raise UploadError(ErrorCode.FILE_TOO_LARGE, i)
    if sum(len(f.data) for f in files) > MAX_TOTAL_BYTES:
        raise UploadError(ErrorCode.FILE_TOO_LARGE)


def _check_image(data: bytes, index: int) -> None:
    try:
        with warnings.catch_warnings():
            # Pillow는 약 8900만~1억 7900만 픽셀은 경고만 하고 통과시킴. 아래에서 더 낮은 상한으로 직접 막으므로 경고는 끔
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as img:  # 크기는 머리 부분만 읽어서 알 수 있음
                width, height = img.size
                if width * height > MAX_IMAGE_PIXELS:
                    raise UploadError(ErrorCode.INVALID_FILE, index)
                img.verify()  # 잘린 파일·깨진 헤더를 찾음(픽셀은 디코딩하지 않음)
    except Image.DecompressionBombError as e:  # 약 1억 7900만 픽셀 초과: Pillow가 열기부터 거절
        raise UploadError(ErrorCode.INVALID_FILE, index) from e
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as e:
        raise UploadError(ErrorCode.INVALID_FILE, index) from e


def _strip_metadata(data: bytes, kind: str, index: int) -> bytes:
    """사진을 방향대로 세우고 EXIF·글자 정보 없이 다시 저장합니다. 색 정보(ICC)만 남깁니다.

    Pillow는 save()에 exif=를 넘기지 않으면 EXIF를 쓰지 않습니다. PNG의 tEXt 같은 글자 묶음도 pnginfo=를
    넘기지 않으면 빠집니다. 다만 JPEG 주석(COM)은 원본 것을 다시 쓰므로 comment=b""로 막습니다.
    열기·크기 검사는 _check_image에서 이미 했습니다.
    """
    try:
        with _REENCODE_LIMIT, Image.open(io.BytesIO(data)) as img:
            icc = img.info.get("icc_profile")
            # 방향 정보대로 픽셀을 돌림. in_place: 방향이 1(그대로)이면 복사본을 만들지 않아 메모리를 아낌
            ImageOps.exif_transpose(img, in_place=True)
            buf = io.BytesIO()
            if kind == "jpg":
                img.save(buf, "JPEG", quality=JPEG_QUALITY, icc_profile=icc, comment=b"")
            else:
                img.save(buf, "PNG", icc_profile=icc)
            return buf.getvalue()
    except (OSError, SyntaxError, ValueError) as e:  # 머리는 멀쩡하지만 픽셀이 잘린 파일 등
        raise UploadError(ErrorCode.INVALID_FILE, index) from e


def sanitize_image(data: bytes, kind: str) -> bytes:
    """단건 이미지(jpg/png)의 손상 여부를 확인하고 EXIF 메타데이터를 제거한 바이트를 반환합니다."""
    _check_image(data, 0)
    return _strip_metadata(data, kind, 0)


def _open_pdf(data: bytes, index: int) -> pdfium.PdfDocument:
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as e:
        # PDFium은 오류 코드를 따로 남기지 않은 실패에서 이전 호출의 코드를 그대로 돌려줄 때가 있음.
        # 그래서 '비밀번호 오류' 코드이면서 파일에 암호 사전(/Encrypt)이 있을 때만 암호 PDF로 봄
        is_encrypted = getattr(e, "err_code", None) == _PDFIUM_PASSWORD_ERROR and b"/Encrypt" in data
        code = ErrorCode.ENCRYPTED_PDF if is_encrypted else ErrorCode.INVALID_FILE
        raise UploadError(code, index) from e
    if len(pdf) == 0:  # 쪽이 없는 PDF는 그 파일 번호로 알려 줌(다른 파일과 섞여도 몇 번째인지 맞게)
        pdf.close()
        raise UploadError(ErrorCode.INVALID_FILE, index)
    return pdf


def _render_scale(page: pdfium.PdfPage) -> float:
    """긴 변이 MAX_RENDER_SIDE를 넘지 않는 배율. 페이지 크기는 포인트(1/72인치) 단위."""
    width, height = page.get_size()
    longest = max(width, height)
    if longest <= 0:
        return PDF_RENDER_SCALE
    return min(PDF_RENDER_SCALE, MAX_RENDER_SIDE / longest)


def _render_pdf(pdf: pdfium.PdfDocument, index: int) -> list[bytes]:
    pages = []
    try:
        for page in pdf:
            buf = io.BytesIO()
            page.render(scale=_render_scale(page)).to_pil().save(buf, "PNG")
            pages.append(buf.getvalue())
    except (pdfium.PdfiumError, OSError, ValueError) as e:
        raise UploadError(ErrorCode.INVALID_FILE, index) from e
    return pages


def render_pdf(data: bytes) -> list[bytes]:
    """원본 PDF를 페이지마다 PNG로 그립니다(읽기 전에 워커가 부름, NFR-002). 배율은 업로드 때와 같습니다.

    업로드 검사(열기·페이지 수)를 통과한 파일이어도 그리다 깨지면 UploadError(INVALID_FILE).
    pdfium은 스레드에 안전하지 않아 업로드 그리기·전자 PDF 글자 읽기와 같은 PDFIUM_LOCK 안에서 그립니다.
    한 번에 한 파일만 그려지므로 워커가 PDF 여러 건을 동시에 그려 메모리가 겹치는 일도 막습니다.
    """
    with PDFIUM_LOCK:
        pdf = _open_pdf(data, 0)
        try:
            return _render_pdf(pdf, 0)
        finally:
            pdf.close()


def _detect_kinds(files: list[UploadedFile]) -> list[str]:
    kinds = []
    for i, f in enumerate(files):
        kind = detect_kind(f.data)
        if kind is None:
            raise UploadError(ErrorCode.UNSUPPORTED_FILE_TYPE, i)
        kinds.append(kind)
    return kinds


def _open_all(files: list[UploadedFile], kinds: list[str], opened: list[pdfium.PdfDocument | None]) -> None:
    """이미지는 검사만, PDF는 열어서 opened에 담습니다(닫는 건 부른 쪽)."""
    for i, (f, kind) in enumerate(zip(files, kinds, strict=True)):
        if kind == "pdf":
            opened.append(_open_pdf(f.data, i))
        else:
            _check_image(f.data, i)
            opened.append(None)


def _check_page_count(opened: list[pdfium.PdfDocument | None]) -> None:
    total = sum(len(pdf) if pdf is not None else 1 for pdf in opened)
    if total > MAX_PAGES:
        raise UploadError(ErrorCode.TOO_MANY_PAGES)


def prepare_pages(files: list[UploadedFile]) -> list[PageImage]:
    """파일을 검사하고 페이지 이미지 목록을 돌려줍니다. 하나라도 실패하면 UploadError.

    파일 없음은 라우터의 요청 검사(VALIDATION_ERROR)에서 막습니다.
    """
    _check_sizes(files)
    kinds = _detect_kinds(files)
    # PDF가 있으면 여는 것부터 닫는 것까지 pdfium 잠금 안에서(전자 PDF 글자 읽기와 겹치지 않게). 사진만이면 잠그지 않음
    with PDFIUM_LOCK if "pdf" in kinds else nullcontext():
        return _prepare(files, kinds)


def _prepare(files: list[UploadedFile], kinds: list[str]) -> list[PageImage]:
    opened: list[pdfium.PdfDocument | None] = []
    try:
        _open_all(files, kinds, opened)
        _check_page_count(opened)
        result: list[PageImage] = []
        for i, (f, kind, pdf) in enumerate(zip(files, kinds, opened, strict=True)):
            if pdf is None:
                images: list[tuple[bytes | None, str]] = [(_strip_metadata(f.data, kind, i), kind)]
            else:  # PDF 페이지는 읽기 작업이 새로 그린 PNG(메타데이터 없음)로 채움
                images = [(None, "png")] * len(pdf)
            for image, image_kind in images:
                result.append(
                    PageImage(
                        page_no=len(result) + 1,
                        file_index=i,
                        original_name=f.name,
                        mime_type=MIME_BY_KIND[kind],
                        file_size_bytes=len(f.data),  # 원본 크기(ERD). 다시 저장한 사진 크기가 아님
                        image=image,
                        image_kind=image_kind,
                    )
                )
        return result
    finally:
        for pdf in opened:
            if pdf is not None:
                pdf.close()
