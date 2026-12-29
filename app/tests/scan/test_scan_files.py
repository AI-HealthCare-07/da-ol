"""scan 파일 저장 연결(#65): 저장 실패 되돌리기, 원본 삭제, 원본 이미지 조회(서비스·라우터). DB 없이 돕니다."""

import asyncio
import logging
from dataclasses import replace
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import ErrorCode
from app.dtos.scan import DocType, DocumentStatus, FailReason
from app.repositories.scan_contracts import ScanStateError
from app.services import scan_files as sf
from app.services import scan_service as sp
from app.services.file_store import LocalFileStore
from app.services.scan_files import NewScan, ScanPageFiles, start_scan
from app.services.scan_upload import UploadedFile, prepare_pages, render_pdf
from app.tests.scan.fakes import NOW, make_deps, new_doc
from app.tests.scan.test_scan_upload import image_bytes, pdf_bytes


def new_scan(files: list[UploadedFile]) -> NewScan:
    return NewScan(1, DocType.PRESCRIPTION, NOW, files, prepare_pages(files))


def stored(base) -> list[str]:
    return [p for p in base.rglob("*") if p.is_file()]


# ---------------------------------------------------------------------------
# start_scan: 저장 → 행 만들기, 실패하면 저장한 파일을 지움
# ---------------------------------------------------------------------------
async def test_start_scan_removes_files_when_row_create_fails(tmp_path):
    store = LocalFileStore(tmp_path)

    async def broken_create(*args):
        assert len(stored(tmp_path)) == 1  # 행을 만들 때는 원본 PDF가 이미 저장돼 있음(쪽 그림은 읽기 작업이 그림)
        raise RuntimeError("db down")

    with pytest.raises(RuntimeError):
        await start_scan(store, broken_create, new_scan([UploadedFile("b.pdf", pdf_bytes(2))]))

    assert stored(tmp_path) == []


async def test_save_upload_reserves_png_paths_for_pdf_pages(tmp_path):
    # PDF 페이지 그림은 읽기 작업이 이 경로에 그려 넣음(NFR-002). 업로드 때는 원본 PDF만 저장
    store = LocalFileStore(tmp_path)
    files = [UploadedFile("a.jpg", image_bytes("JPEG")), UploadedFile("b.pdf", pdf_bytes(2))]
    pages = await sf.save_upload(store, "scans/x", files, prepare_pages(files))

    assert sorted(p.relative_to(tmp_path).as_posix() for p in stored(tmp_path)) == [
        "scans/x/file-1.pdf",
        "scans/x/page-1.jpg",
    ]
    assert [(p.page_no, p.file_path, p.image_path, p.source_page_no) for p in pages] == [
        (1, "scans/x/page-1.jpg", "scans/x/page-1.jpg", 1),
        (2, "scans/x/file-1.pdf", "scans/x/page-2.png", 1),
        (3, "scans/x/file-1.pdf", "scans/x/page-3.png", 2),
    ]


async def test_start_scan_removes_files_when_save_fails_midway(tmp_path):
    store = LocalFileStore(tmp_path)
    real_save, calls = store.save, []

    async def flaky_save(path, data, *, content_type=None):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("disk full")
        return await real_save(path, data, content_type=content_type)

    store.save = flaky_save

    async def never(*args):
        raise AssertionError("저장이 실패하면 행을 만들지 않음")

    files = [UploadedFile("a.png", image_bytes()), UploadedFile("b.png", image_bytes())]
    with pytest.raises(OSError):
        await start_scan(store, never, new_scan(files))

    assert stored(tmp_path) == []


async def test_start_scan_keeps_original_error_when_rollback_fails(tmp_path, caplog):
    store = LocalFileStore(tmp_path)

    async def broken_delete(prefix):
        raise OSError("s3 down")

    async def broken_create(*args):
        raise RuntimeError("db down")

    store.delete_prefix = broken_delete
    with (
        caplog.at_level(logging.WARNING, logger="app.services.scan_files"),
        pytest.raises(RuntimeError, match="db down"),
    ):
        await start_scan(store, broken_create, new_scan([UploadedFile("a.png", image_bytes())]), prefix="scans/test")

    # 행이 없어 정리 작업도 못 찾으므로, 남은 폴더를 찾을 수 있게 prefix를 남김
    assert "scan upload rollback failed: prefix=scans/test error=OSError" in caplog.text


async def no_pdf_pages(scan_id):
    return []


# ---------------------------------------------------------------------------
# ScanPageFiles: document_pages에 적힌 경로를 지움(여러 번 불러도 됨)
# ---------------------------------------------------------------------------
async def test_delete_pages_removes_listed_paths_and_is_idempotent(tmp_path):
    store = LocalFileStore(tmp_path)
    for path in ("scans/x/file-0.pdf", "scans/x/page-1.png", "scans/y/page-1.png"):
        await store.save(path, b"data")

    async def page_paths(scan_id):
        assert scan_id == 42
        return ["scans/x/file-0.pdf", "scans/x/page-1.png"]

    files = ScanPageFiles(store, page_paths, no_pdf_pages)
    await files.delete_pages(42)
    await files.delete_pages(42)  # 이미 없어도 에러 없음

    assert [p.relative_to(tmp_path).as_posix() for p in stored(tmp_path)] == ["scans/y/page-1.png"]


# ---------------------------------------------------------------------------
# ScanPageFiles.draw_pdf_pages: 업로드 때 잡아 둔 image_path에 PDF 페이지를 그려 넣음 (NFR-002)
# ---------------------------------------------------------------------------
PDF_ROWS = [("scans/x/file-1.pdf", 1, "scans/x/page-2.png"), ("scans/x/file-1.pdf", 2, "scans/x/page-3.png")]


async def pdf_rows(scan_id):
    assert scan_id == 42
    return PDF_ROWS


async def test_draw_pdf_pages_saves_png_at_image_path(tmp_path):
    store = LocalFileStore(tmp_path)
    await store.save("scans/x/file-1.pdf", pdf_bytes(2))
    real_read, reads = store.read, []

    async def counting_read(path):
        reads.append(path)
        return await real_read(path)

    store.read = counting_read
    await ScanPageFiles(store, no_pdf_pages, pdf_rows).draw_pdf_pages(42)

    assert reads == ["scans/x/file-1.pdf"]  # 원본은 파일마다 한 번만 읽음
    for n in (2, 3):
        assert (await real_read(f"scans/x/page-{n}.png")).startswith(b"\x89PNG")


async def test_draw_pdf_pages_renders_in_thread(tmp_path, monkeypatch):
    # 그리기는 CPU를 써서, 워커의 이벤트 루프(같이 도는 가이드 작업)를 막지 않게 스레드에서
    store = LocalFileStore(tmp_path)
    await store.save("scans/x/file-1.pdf", pdf_bytes(2))
    real_to_thread, called = asyncio.to_thread, []

    async def spy(fn, *args, **kw):
        called.append(fn)
        return await real_to_thread(fn, *args, **kw)

    monkeypatch.setattr(sf.asyncio, "to_thread", spy)
    await ScanPageFiles(store, no_pdf_pages, pdf_rows).draw_pdf_pages(42)
    assert called.count(render_pdf) == 1  # 로컬 저장소의 읽기·쓰기도 스레드를 쓰므로 그리기만 셈


async def test_draw_pdf_pages_photo_only_does_nothing():
    class NoStore:
        def __getattr__(self, name):
            raise AssertionError(f"사진만 있으면 저장소를 부르지 않음: {name}")

    await ScanPageFiles(NoStore(), no_pdf_pages, no_pdf_pages).draw_pdf_pages(42)


async def test_draw_pdf_pages_broken_pdf_is_ocr_error(tmp_path):
    store = LocalFileStore(tmp_path)
    await store.save("scans/x/file-1.pdf", b"%PDF-1.4 broken")
    with pytest.raises(sp.ScanFailed) as e:
        await ScanPageFiles(store, no_pdf_pages, pdf_rows).draw_pdf_pages(42)
    assert e.value.reason == FailReason.OCR_ERROR


async def test_draw_pdf_pages_missing_original_raises_file_not_found(tmp_path):
    # 취소로 원본이 지워졌는지는 읽기 작업이 문서 상태를 다시 보고 판단함
    with pytest.raises(FileNotFoundError):
        await ScanPageFiles(LocalFileStore(tmp_path), no_pdf_pages, pdf_rows).draw_pdf_pages(42)


# ---------------------------------------------------------------------------
# get_page_image (서비스)
# ---------------------------------------------------------------------------
def deps_with_image(**doc_kw):
    deps = make_deps(doc=new_doc(status=DocumentStatus.OCR_DONE, step=None, **doc_kw))
    deps.repo.images = {1: ("scans/x/page-1.jpg", b"jpg-bytes"), 2: ("scans/x/page-2.png", b"png-bytes")}
    return deps


@pytest.mark.parametrize("page_no, expected", [(1, (b"jpg-bytes", "image/jpeg")), (2, (b"png-bytes", "image/png"))])
async def test_get_page_image_returns_bytes_and_type(page_no, expected):
    assert await sp.get_page_image(deps_with_image(), 42, page_no, 7) == expected


@pytest.mark.parametrize("page_no", [1, 2])  # 사진·PDF 페이지 같음. 파일이 있는지는 보지 않고 상태로만(12/14 채민·설아)
async def test_get_page_image_while_reading_is_not_ready(page_no):
    deps = deps_with_image()
    deps.repo.doc = replace(deps.repo.doc, status=DocumentStatus.UPLOADED)  # PDF 페이지는 읽기 작업이 그림(NFR-002)
    with pytest.raises(ScanStateError) as e:
        await sp.get_page_image(deps, 42, page_no, 7)
    assert e.value.code == ErrorCode.DOCUMENT_NOT_READY


@pytest.mark.parametrize(
    "user_id, page_no, doc_kw, code",
    [
        (999, 1, {}, ErrorCode.NOT_FOUND),  # 다른 회원의 문서도 404
        (7, 3, {}, ErrorCode.NOT_FOUND),  # 없는 페이지
        (7, 1, {"status": DocumentStatus.CONFIRMED}, ErrorCode.DOCUMENT_EXPIRED),
        (7, 1, {"status": DocumentStatus.EXPIRED}, ErrorCode.DOCUMENT_EXPIRED),
        (7, 1, {"pages_left": False}, ErrorCode.DOCUMENT_EXPIRED),  # 원본을 이미 지움
        (7, 1, {"image_delete_due_at": NOW - timedelta(seconds=1)}, ErrorCode.DOCUMENT_EXPIRED),  # 정리 작업 전
    ],
)
async def test_get_page_image_errors(user_id, page_no, doc_kw, code):
    deps = deps_with_image()
    deps.repo.doc = replace(deps.repo.doc, **doc_kw)

    with pytest.raises(ScanStateError) as e:
        await sp.get_page_image(deps, 42, page_no, user_id)

    assert e.value.code == code


# ---------------------------------------------------------------------------
# GET /scans/{scan_id}/pages/{page_no}/image (라우터)
# ---------------------------------------------------------------------------
@pytest.fixture
def image_api():
    from app.dependencies.scan import get_scan_deps
    from app.dependencies.security import get_request_user
    from app.main import app
    from app.models.users import User

    async def call(deps, page_no: int):
        app.dependency_overrides[get_scan_deps] = lambda: deps
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(f"/api/v1/scans/42/pages/{page_no}/image")

    app.dependency_overrides[get_request_user] = lambda: User(id=7)
    yield call
    for dep in (get_request_user, get_scan_deps):
        app.dependency_overrides.pop(dep, None)


async def test_image_api_sends_file_without_cache(image_api):
    response = await image_api(deps_with_image(), 2)

    assert response.status_code == 200
    assert response.content == b"png-bytes"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "page_no, doc_kw, status_code, code",
    [
        (9, {}, 404, "NOT_FOUND"),
        (1, {"status": DocumentStatus.CONFIRMED}, 410, "DOCUMENT_EXPIRED"),
        (1, {"status": DocumentStatus.UPLOADED}, 409, "DOCUMENT_NOT_READY"),
    ],
)
async def test_image_api_errors_use_error_format(image_api, page_no, doc_kw, status_code, code):
    deps = deps_with_image()
    deps.repo.doc = replace(deps.repo.doc, **doc_kw)

    response = await image_api(deps, page_no)

    assert response.status_code == status_code
    assert response.json()["code"] == code
