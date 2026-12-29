"""라우터 뼈대: 명세 3장 1차 API 28개가 모두 등록돼 있고, 로그인 없이 부르면 401인지 확인합니다."""

import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from starlette import status

from app.main import app

# 명세 3장 1차 API 목록 (경로 앞 /api/v1 생략)
SPEC_ROUTES = {
    ("POST", "/auth/kakao"),
    ("POST", "/auth/refresh"),
    ("POST", "/auth/logout"),
    ("GET", "/users/me"),
    ("POST", "/users/me/profile"),
    ("GET", "/users/me/health-profile"),
    ("PUT", "/users/me/health-profile"),
    ("GET", "/intakes"),
    ("PATCH", "/intakes/{intake_id}"),
    ("POST", "/prescriptions"),
    ("GET", "/home"),
    ("GET", "/prescription-items/{prescription_item_id}"),
    ("GET", "/prescriptions"),
    ("GET", "/prescriptions/{prescription_id}"),
    ("PATCH", "/prescriptions/{prescription_id}"),
    ("DELETE", "/prescriptions/{prescription_id}"),
    ("POST", "/scans"),
    ("GET", "/scans/{scan_id}"),
    ("PATCH", "/scans/{scan_id}"),
    ("GET", "/scans/{scan_id}/pages/{page_no}/image"),
    ("POST", "/scans/{scan_id}/confirm"),
    ("DELETE", "/scans/{scan_id}"),
    ("GET", "/drugs"),
    ("PATCH", "/dose-conditions/{condition_id}"),
    ("GET", "/prescriptions/{prescription_id}/guides"),
    ("POST", "/prescriptions/{prescription_id}/guides/retry"),
    ("GET", "/guides"),
    ("GET", "/chat/suggestions"),
    ("POST", "/chat/sessions"),
    ("POST", "/chat/sessions/{session_id}/messages"),
}

# 2차 API (명세 7-A 등)
PHASE2_ROUTES = {
    ("GET", "/users/me/daily-routines"),
    ("PUT", "/users/me/daily-routines"),
    ("POST", "/users/me/daily-routines/preview"),
    ("PATCH", "/dose-schedules/{schedule_id}"),
    ("POST", "/auth/demo"),  # 데모 계정으로 둘러보기 (REQ-USER-014)
    ("GET", "/gardens/me"),
    ("POST", "/prescriptions/{prescription_id}/guides/regenerate"),
    ("GET", "/guides/{guide_id}/feedback"),
    ("PUT", "/guides/{guide_id}/feedback"),
    ("GET", "/chat/messages/{message_id}/feedback"),
    ("PUT", "/chat/messages/{message_id}/feedback"),
    ("GET", "/chat/sessions"),
    ("GET", "/chat/sessions/{session_id}/messages"),
    ("DELETE", "/chat/sessions/{session_id}"),
    ("POST", "/push-subscriptions"),  # 웹 푸시 켜기 (REQ-NOTI-002, 명세 7-G)
    ("DELETE", "/push-subscriptions"),  # 웹 푸시 끄기
    ("POST", "/kakao-consents"),  # 카카오 추가 동의 (REQ-NOTI-006, 명세 7-G)
    ("POST", "/partner-invites"),  # 파트너 초대 링크
    ("GET", "/partner-invites/{token}"),  # 초대 미리 보기 (인증 없음)
    ("POST", "/partner-invites/{token}/accept"),  # 파트너 수락
    ("GET", "/partner-links/me"),  # 연결 상태
    ("DELETE", "/partner-links/{partner_link_id}"),  # 연결 끊기
    ("GET", "/points/me"),  # 포인트 내역 (REQ-MED-022, 명세 7-H)
    ("GET", "/shop/items"),  # 꽃 상점 (REQ-MED-023)
    ("POST", "/shop/items/{flower_type_id}/purchase"),
    ("PUT", "/gardens/me/next-flower"),
    ("PATCH", "/users/me"),
    ("DELETE", "/users/me"),
    ("GET", "/users/me/profile-image"),
    ("GET", "/visit-questions"),
    ("POST", "/visit-questions"),
    ("PATCH", "/visit-questions/{question_id}"),
    ("DELETE", "/visit-questions/{question_id}"),
    ("GET", "/admin/server-logs"),  # 관리자 최근 서버 로그 (REQ-NFR-010)
}

# 3차 API (명세 7-D 등)
PHASE3_ROUTES = {
    ("GET", "/stats/me"),
}

PUBLIC_ROUTES = {
    ("POST", "/auth/kakao"),
    ("POST", "/auth/refresh"),
    ("POST", "/auth/demo"),
    ("GET", "/partner-invites/{token}"),  # 초대 미리 보기: 파트너는 로그인 전 (명세 7-G)
}


def registered_routes() -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1"):
            for method in route.methods:
                routes.add((method, route.path.removeprefix("/api/v1")))
    return routes


def test_all_spec_routes_registered() -> None:
    assert registered_routes() == SPEC_ROUTES | PHASE2_ROUTES | PHASE3_ROUTES


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path"), sorted((SPEC_ROUTES | PHASE2_ROUTES | PHASE3_ROUTES) - PUBLIC_ROUTES))
async def test_routes_require_login(method: str, path: str) -> None:
    url = "/api/v1" + path.format(
        intake_id=1,
        prescription_item_id=1,
        prescription_id=1,
        scan_id=1,
        page_no=1,
        condition_id=1,
        session_id=1,
        guide_id=1,
        message_id=1,
        question_id=1,
        schedule_id=1,
        flower_type_id=1,
        partner_link_id=1,
        token="a" * 32,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.request(method, url, params={"q": "타이레놀"} if path == "/drugs" else None)
    assert response.status_code == status.HTTP_401_UNAUTHORIZED
