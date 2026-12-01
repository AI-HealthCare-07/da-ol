"""스캔 라우터의 에러 변환 (명세 6장 상태 코드·문구)"""

import pytest

from app.apis.v1 import scan_routers
from app.core.exceptions import ErrorCode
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
    err = scan_routers.state_error(sp.ScanStateError(code))
    assert (err.status_code, err.code, err.message) == (status_code, code, message)


def test_validation_error_has_fields():
    err = scan_routers.validation_error({"drugs[0].total_days": "총 일수를 입력해 주세요"})
    assert err.status_code == 422
    assert err.code == ErrorCode.VALIDATION_ERROR
    assert err.extra == {"fields": {"drugs[0].total_days": "총 일수를 입력해 주세요"}}


def test_every_service_state_error_is_mapped_by_router():
    """서비스가 실제로 내는 상태 오류가 모두 라우터 표에 있어 500이 되지 않아야 함"""
    from dataclasses import replace

    from app.dtos.scan import ConfirmRequest, DocumentStatus
    from app.tests.scan.fakes import make_deps, new_doc, run

    body = ConfirmRequest.model_construct()

    async def never(*a, **k):
        raise AssertionError("부르면 안 됨")

    def deps_with(status):
        return make_deps(doc=replace(new_doc(), status=status))

    calls = [
        lambda: sp.confirm_scan(make_deps(), 42, 999, body, never),
        lambda: sp.confirm_scan(deps_with(DocumentStatus.UPLOADED), 42, 7, body, never),
        lambda: sp.confirm_scan(deps_with(DocumentStatus.CONFIRMED), 42, 7, body, never),
        lambda: sp.confirm_scan(deps_with(DocumentStatus.EXPIRED), 42, 7, body, never),
        lambda: sp.cancel_scan(make_deps(), 42, 999),
        lambda: sp.cancel_scan(deps_with(DocumentStatus.CONFIRMED), 42, 7),
    ]
    seen = set()
    for call in calls:
        with pytest.raises(sp.ScanStateError) as e:
            run(call())
        err = scan_routers.state_error(e.value)
        assert err.status_code in {404, 409, 410}
        seen.add(err.code)
    assert seen == set(scan_routers.SCAN_STATE_ERRORS)
