"""GET·PUT /users/me/health-profile (명세 4장): 건강 프로필 조회·저장."""

from typing import Any

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import Gender
from app.models.users import User

URL = "/api/v1/users/me/health-profile"


class TestHealthProfile(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        # 준비: 테스트마다 새 회원을 만들어요 (테스트가 끝나면 DB는 자동으로 되돌아가요)
        self.user = await User.create(kakao_id="3001", nickname="건강이a1b2", gender=Gender.FEMALE)

    async def get(self, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(URL, headers={"Authorization": f"Bearer {token}"})

    async def put(self, body: dict[str, Any], user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.put(URL, json=body, headers={"Authorization": f"Bearer {token}"})

    # ---- 조회 ----
    async def test_get_before_register(self):
        response = await self.get()

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["is_registered"] is False
        assert data["conditions"] == []
        assert data["height_cm"] is None