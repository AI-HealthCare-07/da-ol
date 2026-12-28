"""스캔 라우터의 에러 변환 (명세 6장 상태 코드·문구)"""

import pytest

from app.apis.v1 import scan_routers
from app.core.exceptions import ErrorCode
from app.repositories.scan_contracts import ScanStateError
from app.services import scan_service as sp


@pytest.mark.parametrize(
    "code, status_code, message",
    [
        (ErrorCode.NOT_FOUND, 404, "처방전을 찾을 수 없어요"),
        (ErrorCode.DOCUMENT_NOT_READY, 409, "아직 처방전을 읽고 있어요"),
        (ErrorCode.DOCUMENT_ALREADY_CONFIRMED, 409, "이미 등록된 처방이에요"),
        (ErrorCode.DOCUMENT_EXPIRED, 410, "파일이 삭제됐어요. 다시 올려 주세요"),
    ],
)
def test_state_error_maps_to_spec(code, status_code, message):
    err = scan_routers.state_error(ScanStateError(code))
    assert (err.status_code, err.code, err.message) == (status_code, code, message)


def test_validation_error_has_fields():
    err = scan_routers.validation_error({"drugs[0].total_days": "총 일수를 입력해 주세요"})
    assert err.status_code == 422
    assert err.code == ErrorCode.VALIDATION_ERROR
    assert err.extra == {"fields": {"drugs[0].total_days": "총 일수를 입력해 주세요"}}


def test_every_service_state_error_is_mapped_by_router():
    """서비스가 실제로 내는 상태 오류가 모두 라우터 표에 있어 500이 되지 않아야 함"""
    from dataclasses import replace

    from fastapi import BackgroundTasks

    from app.dtos.scan import ConfirmRequest, DocumentStatus
    from app.tests.scan.fakes import make_deps, new_doc, run

    body, tasks = ConfirmRequest.model_construct(), BackgroundTasks()

    async def never(*a, **k):
        raise AssertionError("부르면 안 됨")

    def deps_with(status):
        return make_deps(doc=replace(new_doc(), status=status))

    calls = [
        lambda: sp.confirm_scan(make_deps(), 42, 999, body, never, background_tasks=tasks),
        lambda: sp.confirm_scan(deps_with(DocumentStatus.UPLOADED), 42, 7, body, never, background_tasks=tasks),
        lambda: sp.confirm_scan(deps_with(DocumentStatus.CONFIRMED), 42, 7, body, never, background_tasks=tasks),
        lambda: sp.confirm_scan(deps_with(DocumentStatus.EXPIRED), 42, 7, body, never, background_tasks=tasks),
        lambda: sp.cancel_scan(make_deps(), 42, 999),
        lambda: sp.cancel_scan(deps_with(DocumentStatus.CONFIRMED), 42, 7),
    ]
    seen = set()
    for call in calls:
        with pytest.raises(ScanStateError) as e:
            run(call())
        err = scan_routers.state_error(e.value)
        assert err.status_code in {404, 409, 410}
        seen.add(err.code)
    assert seen == set(scan_routers.SCAN_STATE_ERRORS)


# ---------------------------------------------------------------------------
# GET·DELETE /scans/{scan_id} 라우터 (DB 없이 가짜 부품으로)
# ---------------------------------------------------------------------------
NOT_FOUND = {"code": "NOT_FOUND", "message": "처방전을 찾을 수 없어요"}


@pytest.fixture
def scan_api():
    """로그인(User id=7)·가짜 부품·끼니 채우기를 끼우고, deps를 받아 요청을 보내는 함수를 줌. 끝나면 override를 뺌."""
    from httpx import ASGITransport, AsyncClient

    from app.dependencies.scan import get_create_prescription, get_fill_default_meals, get_scan_deps
    from app.dependencies.security import get_request_user
    from app.main import app
    from app.models.users import User
    from app.tests.scan.fakes import fill_meals_passthrough

    async def call(method: str, deps, json=None, *, path: str = "", create=None):
        app.dependency_overrides[get_scan_deps] = lambda: deps
        if create is not None:
            app.dependency_overrides[get_create_prescription] = lambda: create
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, f"/api/v1/scans/42{path}", json=json)

    app.dependency_overrides[get_request_user] = lambda: User(id=7)
    app.dependency_overrides[get_fill_default_meals] = lambda: fill_meals_passthrough
    yield call
    for dep in (get_request_user, get_scan_deps, get_fill_default_meals, get_create_prescription):
        app.dependency_overrides.pop(dep, None)


def deps_for(**doc_kw):
    from app.tests.scan.fakes import make_deps, new_doc

    return make_deps(doc=new_doc(**doc_kw))


@pytest.mark.parametrize(
    "doc_kw, expected_keys",
    [
        ({"status": "uploaded"}, {"scan_id", "status", "step", "doc_type", "image_delete_due_at"}),
        (
            {"status": "ocr_failed", "fail_reason": "no_text", "step": None},
            {"scan_id", "status", "step", "doc_type", "fail_reason", "message"},
        ),
        (
            {"status": "confirmed", "prescription_id": 88, "step": None},
            {"scan_id", "status", "step", "prescription_id"},
        ),
        ({"status": "expired", "step": None}, {"scan_id", "status", "step"}),
    ],
)
async def test_get_shape_by_status(scan_api, doc_kw, expected_keys):
    from app.dtos.scan import DocumentStatus, FailReason

    doc_kw = {**doc_kw, "status": DocumentStatus(doc_kw["status"])}
    if "fail_reason" in doc_kw:
        doc_kw["fail_reason"] = FailReason(doc_kw["fail_reason"])

    response = await scan_api("GET", deps_for(**doc_kw))

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == doc_kw["status"].value
    assert set(body) == expected_keys


@pytest.fixture
def parsed():
    """run_scan_job을 한 번 돌려 얻은 인식 결과. 이벤트 루프가 도는 async 테스트 밖(동기 픽스처)에서 만듦."""
    from app.tests.scan.fakes import parsed_after_job

    return parsed_after_job()


async def test_get_ocr_done_has_drugs_and_pages(scan_api, parsed):
    from app.dtos.scan import DocumentStatus

    response = await scan_api("GET", deps_for(status=DocumentStatus.OCR_DONE, step=None, parsed_result=parsed))

    assert response.status_code == 200
    body = response.json()
    assert body["pages"] == [{"page_no": 1}]
    assert len(body["drugs"]) == 2
    assert "possibly_missing" in body


async def test_get_timeout_becomes_ocr_failed(scan_api):
    from datetime import timedelta

    from app.dtos.scan import FAIL_MESSAGES, FailReason
    from app.tests.scan.fakes import NOW

    response = await scan_api("GET", deps_for(processing_started_at=NOW - timedelta(seconds=200)))

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "ocr_failed"
    assert body["fail_reason"] == "timeout"
    assert body["message"] == FAIL_MESSAGES[FailReason.TIMEOUT]


async def test_get_other_user_404(scan_api):
    response = await scan_api("GET", deps_for(user_id=999))

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


async def test_get_missing_doc_404(scan_api):
    from app.tests.scan.fakes import FakeRepo

    deps = deps_for()
    deps.repo = FakeRepo(deps.repo.doc, missing=True)

    response = await scan_api("GET", deps)

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


async def test_delete_twice_is_204(scan_api):
    deps = deps_for()  # 같은 deps로 두 번: 두 번째는 이미 취소된(expired) 문서

    for _ in range(2):
        response = await scan_api("DELETE", deps)
        assert response.status_code == 204
        assert response.content == b""


async def test_delete_confirmed_409(scan_api):
    from app.dtos.scan import DocumentStatus

    response = await scan_api("DELETE", deps_for(status=DocumentStatus.CONFIRMED, prescription_id=88))

    assert response.status_code == 409
    assert response.json() == {"code": "DOCUMENT_ALREADY_CONFIRMED", "message": "이미 등록된 처방이에요"}


async def test_delete_other_user_404(scan_api):
    response = await scan_api("DELETE", deps_for(user_id=999))

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


# ---------------------------------------------------------------------------
# PATCH /scans/{scan_id} 라우터 (수정 200 · 문서 종류 다시 고르기 202)
# ---------------------------------------------------------------------------
def done_deps(parsed, **doc_kw):
    from app.dtos.scan import DocumentStatus

    return deps_for(status=DocumentStatus.OCR_DONE, step=None, parsed_result=parsed, **doc_kw)


async def test_patch_edit_200_edited(scan_api, parsed):
    response = await scan_api("PATCH", done_deps(parsed), {"prescribed_date": "2026-11-19"})

    assert response.status_code == 200
    body = response.json()
    assert body["edited"] is True
    assert body["status"] == "ocr_done"


async def test_patch_null_dose_422(scan_api, parsed):
    response = await scan_api("PATCH", done_deps(parsed), {"drugs": [{"line_no": 1, "dose_per_time": None}]})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert "drugs[0].dose_per_time" in body["fields"]


async def test_patch_null_drugs_422(scan_api, parsed):
    deps = done_deps(parsed)

    response = await scan_api("PATCH", deps, {"drugs": None})

    assert response.status_code == 422
    assert response.json()["fields"] == {"drugs": "약 목록을 보내 주세요"}
    assert deps.repo.doc.parsed_result == parsed  # 아무것도 저장하지 않음


async def test_patch_wrong_type_422(scan_api, parsed):
    response = await scan_api("PATCH", done_deps(parsed), {"drugs": [{"line_no": "a"}]})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert "drugs[0].line_no" in body["fields"]


async def test_patch_empty_body_422(scan_api, parsed):
    response = await scan_api("PATCH", done_deps(parsed), {})

    assert response.status_code == 422
    assert response.json()["fields"] == {"body": "고칠 내용을 보내 주세요"}


async def test_patch_unknown_keys_only_422(scan_api, parsed):
    response = await scan_api("PATCH", done_deps(parsed), {"foo": 1})

    assert response.status_code == 422
    assert response.json()["fields"] == {"body": "고칠 내용을 보내 주세요"}


async def test_patch_repick_not_retryable_422(scan_api):
    from app.dtos.scan import DocumentStatus, FailReason

    deps = deps_for(status=DocumentStatus.OCR_FAILED, step=None, fail_reason=FailReason.NO_TEXT)
    response = await scan_api("PATCH", deps, {"doc_type": "pill_envelope"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["fields"] == {"doc_type": "지금은 문서 종류를 바꿀 수 없어요"}


async def test_patch_doc_type_with_edits_422(scan_api, parsed):
    response = await scan_api("PATCH", done_deps(parsed), {"doc_type": "pill_envelope", "drugs": []})

    assert response.status_code == 422
    assert "doc_type" in response.json()["fields"]


async def test_patch_repick_202(scan_api, parsed, fake_queue):
    response = await scan_api("PATCH", done_deps(parsed), {"doc_type": "pill_envelope"})

    assert response.status_code == 202
    assert response.json() == {"scan_id": 42, "status": "uploaded", "step": "structuring", "doc_type": "pill_envelope"}
    # 저장된 줄에서 다시 읽는 작업을 큐에 넣음(그리기·OCR 없음, NFR-002)
    assert fake_queue.jobs == [("read_scan", (42,), {"from_saved_lines": True})]


async def test_patch_while_reading_409(scan_api):
    response = await scan_api("PATCH", deps_for(), {"prescribed_date": "2026-11-19"})

    assert response.status_code == 409
    assert response.json()["code"] == "DOCUMENT_NOT_READY"


async def test_patch_expired_410(scan_api):
    from app.dtos.scan import DocumentStatus

    response = await scan_api(
        "PATCH", deps_for(status=DocumentStatus.EXPIRED, step=None), {"prescribed_date": "2026-11-19"}
    )

    assert response.status_code == 410
    assert response.json()["code"] == "DOCUMENT_EXPIRED"


async def test_patch_other_user_404(scan_api, parsed):
    response = await scan_api("PATCH", done_deps(parsed, user_id=999), {"prescribed_date": "2026-11-19"})

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


# ---------------------------------------------------------------------------
# POST /scans/{scan_id}/confirm 라우터 (확정 201)
# ---------------------------------------------------------------------------
def confirm_json():
    from app.tests.scan.fakes import confirm_body

    return confirm_body().model_dump(mode="json")


def fake_create_ok():
    from app.tests.scan.fakes import created

    async def fake_create(conn, user_id, data, **kw):
        return created()

    return fake_create


async def test_confirm_201(scan_api, parsed):
    response = await scan_api("POST", done_deps(parsed), confirm_json(), path="/confirm", create=fake_create_ok())

    assert response.status_code == 201
    assert response.json() == {
        "scan_id": 42,
        "status": "confirmed",
        "prescription_id": 88,
        "conditions_to_confirm": [
            {
                "condition_id": 5,
                "prescription_item_id": 3,
                "drug_name": "가상정5mg",
                "dose_no": 1,
                "reason": "timing_unknown",
            }
        ],
    }


async def test_confirm_validation_422(scan_api, parsed):
    from app.core.exceptions import VALIDATION_MESSAGE
    from app.services.prescription_service import PrescriptionValidationError

    fields = {"drugs[0].dose_per_time.text": "용량을 입력해 주세요"}

    async def fake_create(conn, user_id, data, **kw):
        raise PrescriptionValidationError(fields)

    deps = done_deps(parsed)
    response = await scan_api("POST", deps, confirm_json(), path="/confirm", create=fake_create)

    assert response.status_code == 422
    assert response.json() == {"code": "VALIDATION_ERROR", "message": VALIDATION_MESSAGE, "fields": fields}
    assert deps.files.deleted == []  # 되돌려지고 원본도 그대로


async def test_confirm_bad_body_422(scan_api, parsed):
    response = await scan_api(
        "POST", done_deps(parsed), {"drugs": [{"drug_name": "가상정"}]}, path="/confirm", create=fake_create_ok()
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert "drugs[0].total_days" in body["fields"]


@pytest.mark.parametrize(
    "status_name, http, code",
    [
        ("UPLOADED", 409, "DOCUMENT_NOT_READY"),
        ("CONFIRMED", 409, "DOCUMENT_ALREADY_CONFIRMED"),
        ("EXPIRED", 410, "DOCUMENT_EXPIRED"),
    ],
)
async def test_confirm_state_errors(scan_api, status_name, http, code):
    from app.dtos.scan import DocumentStatus

    deps = deps_for(status=DocumentStatus[status_name], step=None)
    response = await scan_api("POST", deps, confirm_json(), path="/confirm", create=fake_create_ok())

    assert response.status_code == http
    assert response.json()["code"] == code


async def test_confirm_other_user_404(scan_api, parsed):
    response = await scan_api(
        "POST", done_deps(parsed, user_id=999), confirm_json(), path="/confirm", create=fake_create_ok()
    )

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
