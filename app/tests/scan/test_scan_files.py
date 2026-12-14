"""scan 파일 저장 연결(#65): 저장 실패 되돌리기, 원본 삭제, 원본 이미지 조회(서비스·라우터). DB 없이 돕니다."""

import logging
from dataclasses import replace
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import ErrorCode
from app.dtos.scan import DocType, DocumentStatus
from app.services import scan_service as sp
from app.services.file_store import LocalFileStore
from app.services.scan_files import NewScan, ScanPageFiles, start_scan
from app.services.scan_upload import UploadedFile, prepare_pages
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
        assert len(stored(tmp_path)) == 3  # 행을 만들 때는 파일이 이미 저장돼 있음
        raise RuntimeError("db down")

    with pytest.raises(RuntimeError):
        await start_scan(store, broken_create, new_scan([UploadedFile("b.pdf", pdf_bytes(2))]))

    assert stored(tmp_path) == []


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

    files = ScanPageFiles(store, page_paths)
    await files.delete_pages(42)
    await files.delete_pages(42)  # 이미 없어도 에러 없음

    assert [p.relative_to(tmp_path).as_posix() for p in stored(tmp_path)] == ["scans/y/page-1.png"]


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


async def test_get_page_image_while_reading():
    deps = deps_with_image()
    deps.repo.doc = replace(deps.repo.doc, status=DocumentStatus.UPLOADED)  # 업로드 때 이미 만들어 둠
    assert (await sp.get_page_image(deps, 42, 1, 7))[1] == "image/jpeg"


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

    with pytest.raises(sp.ScanStateError) as e:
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
    ],
)
async def test_image_api_errors_use_error_format(image_api, page_no, doc_kw, status_code, code):
    deps = deps_with_image()
    deps.repo.doc = replace(deps.repo.doc, **doc_kw)

    response = await image_api(deps, page_no)

    assert response.status_code == status_code
    assert response.json()["code"] == code
