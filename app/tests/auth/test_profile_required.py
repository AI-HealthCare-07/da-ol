"""PROFILE_REQUIRED (명세 1-1, #111): 추가 정보 입력 전 회원은 예외 API를 뺀 모든 API에서 403.

예외 API: `/auth/*`, `GET /users/me`, `POST /users/me/profile`
- `POST /auth/logout`은 test_auth_apis.py의 로그아웃 테스트(가입 직후 회원)가 확인합니다.
- `POST /users/me/profile`은 test_profile_api.py(추가 정보 입력 전 회원)가 확인합니다.
- `GET /users/me`는 아래 test_get_me_allowed_before_profile이 확인합니다.
"""

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.users import User

INTAKES = "/api/v1/intakes"  # 예외가 아닌 일반 API 예시
ME = "/api/v1/users/me"


class TestProfileRequired(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.new_user = await User.create(kakao_id="5001", nickname="가입직후")
        self.done_user = await User.create(kakao_id="5002", nickname="입력완료", is_profile_completed=True)

    async def get(self, url: str, user: User | None = None):
        headers = {"Authorization": f"Bearer {AccessToken.for_user(user)}"} if user else {}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(url, headers=headers)

    async def test_blocks_user_before_profile(self):
        response = await self.get(INTAKES, self.new_user)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "PROFILE_REQUIRED"

    async def test_allows_user_after_profile(self):
        response = await self.get(INTAKES, self.done_user)

        assert response.status_code == status.HTTP_200_OK

    async def test_login_check_comes_first(self):
        """토큰이 없으면 추가 정보 여부와 상관없이 401(로그인 먼저)."""
        response = await self.get(INTAKES)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()["code"] == "UNAUTHORIZED"

    async def test_get_me_allowed_before_profile(self):
        """GET /users/me는 예외 API: 입력 전 회원도 200, 프론트는 is_profile_completed=false로 추가 정보 화면을 고름."""
        response = await self.get(ME, self.new_user)

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["is_profile_completed"] is False
