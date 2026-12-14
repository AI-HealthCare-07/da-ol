"""POST /scans 라우터: 하루 20회 → 파일 검사 → 파일 저장 → 문서 행 → 읽기 시작(202).

DB 대신 가짜 저장소(FakeRepo), 파일은 임시 폴더의 LocalFileStore를 씁니다(pytest asyncio_mode=auto).
읽기 작업은 큐에 넣은 것만 확인합니다(conftest의 가짜 큐). API 프로세스에서 직접 돌리지 않습니다(NFR-002).
"""

import hashlib

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import ErrorCode
from app.core.queue import SCAN_JOB
from app.dependencies.scan import get_file_store_dep, get_scan_deps
from app.dependencies.security import get_request_user
from app.dtos.scan import DocType
from app.main import app
from app.models.users import User
from app.services import scan_service as sp
from app.services import scan_upload as su
from app.services.file_store import LocalFileStore
from app.tests.scan.fakes import make_deps
from app.tests.scan.test_scan_upload import ENCRYPTED_PDF, image_bytes, pdf_bytes

URL = "/api/v1/scans"


@pytest.fixture(autouse=True)
def logged_in(tmp_path, monkeypatch, fake_queue):
    """로그인(User id=1)·가짜 부품·임시 폴더 저장소를 끼움. 큐에 넣은 읽기 작업은 started(가짜 큐 목록)에 모임."""
    deps = make_deps()
    started = fake_queue.jobs

    async def not_here(*args, **kwargs):
        raise AssertionError("읽기 작업은 API 프로세스가 아니라 워커가 돌림(NFR-002)")

    monkeypatch.setattr(sp, "run_scan_job", not_here)
    app.dependency_overrides[get_request_user] = lambda: User(id=1)
    app.dependency_overrides[get_scan_deps] = lambda: deps
    app.dependency_overrides[get_file_store_dep] = lambda: LocalFileStore(tmp_path)
    yield deps, started
    for dep in (get_request_user, get_scan_deps, get_file_store_dep):
        app.dependency_overrides.pop(dep, None)


def saved_files(tmp_path) -> list[str]:
    return sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())


async def upload(files: list[tuple[str, bytes]], doc_type: str | None = "prescription"):
    data = {"doc_type": doc_type} if doc_type else {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(URL, files=[("files", (name, body)) for name, body in files], data=data)


@pytest.mark.parametrize(
    "files, status_code, code",
    [
        ([("a.gif", b"GIF89a....")], 415, "UNSUPPORTED_FILE_TYPE"),
        ([("a.jpg", image_bytes()), ("secret.pdf", ENCRYPTED_PDF)], 422, "ENCRYPTED_PDF"),
        ([("broken.pdf", b"%PDF-1.4 broken")], 422, "INVALID_FILE"),
        ([("many.pdf", pdf_bytes(su.MAX_PAGES + 1))], 422, "TOO_MANY_PAGES"),
    ],
)
async def test_upload_errors_use_error_format(files, status_code, code, logged_in, tmp_path):
    deps, started = logged_in
    response = await upload(files)
    assert response.status_code == status_code
    body = response.json()
    assert body["code"] == code
    assert body["message"] == su.MESSAGES[ErrorCode(code)]
    assert set(body) == {"code", "message"}  # 파일 내용·이름은 응답에 넣지 않음
    assert saved_files(tmp_path) == [] and deps.repo.created == [] and started == []  # 검사 실패면 아무것도 안 남김


async def test_file_too_large(monkeypatch):
    monkeypatch.setattr(su, "MAX_FILE_BYTES", 100)
    response = await upload([("big.jpg", b"\xff\xd8\xff" + b"0" * 200)])
    assert response.status_code == 413 and response.json()["code"] == "FILE_TOO_LARGE"


@pytest.mark.parametrize(
    "files, doc_type, field",
    [
        ([("a.png", None)], None, "doc_type"),  # doc_type 없음
        ([("a.png", None)], "receipt", "doc_type"),  # 고를 수 없는 값
        ([], "prescription", "files"),  # 파일 없음
    ],
)
async def test_missing_or_wrong_fields_are_validation_error(files, doc_type, field):
    files = [(name, image_bytes()) for name, _ in files]
    data = {"doc_type": doc_type} if doc_type else {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(URL, files=[("files", f) for f in files] or None, data=data)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == ErrorCode.VALIDATION_ERROR
    assert field in body["fields"]  # 프론트가 이 칸 아래에 문구를 띄움


async def test_valid_upload_saves_files_and_starts_reading(logged_in, tmp_path):
    deps, started = logged_in
    jpg, pdf = image_bytes("JPEG"), pdf_bytes(2)

    response = await upload([("a.jpg", jpg), ("b.pdf", pdf)])

    assert response.status_code == 202
    body = response.json()
    assert body["scan_id"] == 42 and body["page_count"] == 3
    assert (body["status"], body["step"], body["doc_type"]) == ("uploaded", "reading", "prescription")
    assert set(body) == {"scan_id", "status", "step", "doc_type", "page_count", "image_delete_due_at"}

    user_id, doc_type, pages = deps.repo.created[0]
    assert (user_id, doc_type) == (1, DocType.PRESCRIPTION)
    folder = pages[0].image_path.rsplit("/", 1)[0]
    assert folder.startswith("scans/") and all(p.image_path.startswith(folder + "/") for p in pages)
    # 사진은 메타데이터를 지운 페이지 이미지 하나(#201), PDF는 원본 하나 + 페이지마다 그려 넣을 png 경로
    assert [(p.page_no, p.file_path.rsplit("/", 1)[1], p.image_path.rsplit("/", 1)[1]) for p in pages] == [
        (1, "page-1.jpg", "page-1.jpg"),
        (2, "file-1.pdf", "page-2.png"),
        (3, "file-1.pdf", "page-3.png"),
    ]
    assert [p.source_page_no for p in pages] == [1, 1, 2]
    assert [p.file_hash for p in pages] == [hashlib.sha256(jpg).hexdigest()] + [hashlib.sha256(pdf).hexdigest()] * 2
    # 해시·크기는 원본 기준(같은 사진 다시 올리기 감지용), 저장 파일은 다시 저장한 사진(#201)
    stored = (tmp_path / pages[0].image_path).read_bytes()
    assert stored.startswith(b"\xff\xd8\xff") and b"Exif" not in stored
    assert (tmp_path / pages[1].file_path).read_bytes() == pdf
    assert len(saved_files(tmp_path)) == 2  # jpg 1 + pdf 원본 1. PDF 쪽 그림은 읽기 작업이 그림(NFR-002)
    assert started == [(SCAN_JOB, (42,), {"from_saved_lines": False})]  # 응답 뒤 읽기 작업을 큐에 넣음


async def test_daily_limit_blocks_before_file_check(logged_in, tmp_path):
    deps, started = logged_in
    deps.repo.scan_count = sp.DAILY_SCAN_LIMIT

    response = await upload([("a.gif", b"GIF89a....")])  # 형식이 틀려도 429가 먼저

    assert response.status_code == 429
    assert response.json() == {"code": "RATE_LIMITED", "message": "오늘은 더 이상 올릴 수 없어요. 직접 입력해 주세요"}
    assert saved_files(tmp_path) == [] and deps.repo.created == [] and started == []


async def test_under_daily_limit_passes(logged_in):
    deps, _ = logged_in
    deps.repo.scan_count = sp.DAILY_SCAN_LIMIT - 1

    response = await upload([("a.png", image_bytes())])

    assert response.status_code == 202


async def test_requires_login():
    app.dependency_overrides.pop(get_request_user, None)
    response = await upload([("a.png", image_bytes())])
    assert response.status_code == 401


async def test_prepare_pages_runs_off_event_loop(monkeypatch):
    # PDF 그리기가 이벤트 루프를 막지 않게 스레드에서 도는지(#94 리뷰)
    import threading

    from app.apis.v1 import scan_routers

    seen = []
    real = scan_routers.prepare_pages

    def spy(files):
        seen.append(threading.current_thread() is threading.main_thread())
        return real(files)

    monkeypatch.setattr(scan_routers, "prepare_pages", spy)
    response = await upload([("a.png", image_bytes())])
    assert response.status_code == 202
    assert seen == [False]  # 메인 스레드(이벤트 루프)가 아닌 곳에서 실행됨
