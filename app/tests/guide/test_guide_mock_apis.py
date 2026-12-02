"""7장 가이드 가짜 응답 API 테스트. 명세서 7-1 ~ 7-3의 상태 코드와 응답 모양을 확인합니다.

DB를 쓰지 않아서 TestCase 없이 async 함수로 씁니다(pytest asyncio_mode=auto).
"""

import pytest
from httpx import ASGITransport, AsyncClient
from starlette import status

from app.dependencies.security import get_request_user
from app.main import app
from app.models.users import User


@pytest.fixture(autouse=True)
def logged_in():
    """로그인한 것처럼: 진짜 토큰 대신 가짜 회원을 돌려주게 바꿔 두고, 테스트가 끝나면 되돌립니다."""
    app.dependency_overrides[get_request_user] = lambda: User(id=1)
    yield
    app.dependency_overrides.pop(get_request_user, None)


async def test_guide_completed():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/prescriptions/555/guides")
    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["prescription_id"] == 555
    assert body["medication"]["status"] == "completed_with_replacements"
    assert body["disclaimer"]


async def test_guide_in_progress_and_failed_keep_same_keys():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        in_progress = (await client.get("/api/v1/prescriptions/1/guides?mock_state=in_progress")).json()
        failed = (await client.get("/api/v1/prescriptions/1/guides?mock_state=failed")).json()
    for body in (in_progress, failed):
        assert {"is_outdated", "used_default_profile", "disclaimer"} <= body.keys()
    assert failed["medication"]["fallback"]["drugs"]


async def test_retry_and_list():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        retry = await client.post("/api/v1/prescriptions/1/guides/retry")
        guides = await client.get("/api/v1/guides?page=2&size=10")
    assert retry.status_code == status.HTTP_202_ACCEPTED
    assert guides.json()["page"] == 2
