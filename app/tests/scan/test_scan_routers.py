"""라우터의 에러 변환 도우미 (명세 6-3, 1-1 형식)"""

import pytest

import app.services.scan_service as sp
from app.apis.v1 import scan_routers
from app.core.exceptions import ErrorCode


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
    err = scan_routers.state_error(sp.ScanStateError(code))
    assert (err.status_code, err.code, err.message) == (status_code, code, message)


def test_state_error_codes_cover_all_scan_state_errors():
    assert set(scan_routers.SCAN_STATE_ERRORS) == {
        ErrorCode.NOT_FOUND,
        ErrorCode.DOCUMENT_NOT_READY,
        ErrorCode.DOCUMENT_ALREADY_CONFIRMED,
        ErrorCode.DOCUMENT_EXPIRED,
    }
