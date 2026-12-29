"""GET·PUT /users/me/health-profile (명세 4장): 건강 프로필 조회·저장."""

from typing import Any

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import Gender
from app.models.users import HealthProfile, User, UserCondition

URL = "/api/v1/users/me/health-profile"


def health_body(**overrides: Any) -> dict[str, Any]:
    """명세 4장 예시 그대로. 테스트마다 바꿀 칸만 넘깁니다. 예: health_body(height_cm=170.0)"""
    body: dict[str, Any] = {
        "height_cm": 162.5,
        "weight_kg": 58.0,
        "conditions": [
            {"condition_code": "hypertension"},
            {"condition_code": "other", "condition_text": "갑상선 질환"},
        ],
        "allergies": "페니실린, 땅콩",
        "is_pregnant_or_nursing": None,
        "is_smoker": False,
        "drinks_per_week": 1,
        "exercise_per_week": 3,
    }
    body.update(overrides)
    return body


class TestHealthProfile(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        # 준비: 테스트마다 새 회원을 만듦 (테스트가 끝나면 DB는 자동으로 되돌아감)
        self.user = await User.create(
            kakao_id="3001", nickname="건강이a1b2", gender=Gender.FEMALE, is_profile_completed=True
        )

    async def get(self, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(URL, headers={"Authorization": f"Bearer {token}"})

    async def put(self, body: dict[str, Any], user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.put(URL, json=body, headers={"Authorization": f"Bearer {token}"})

    async def assert_validation_error(
        self, body: dict[str, Any], expected_fields: dict[str, str], user: User | None = None
    ) -> None:
        response = await self.put(body, user)
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        data = response.json()
        assert data["code"] == "VALIDATION_ERROR"
        assert data["fields"] == expected_fields
        assert await HealthProfile.filter(user_id=(user or self.user).id).count() == 0  # 아무것도 저장되지 않음

    # ---- 조회 ----
    async def test_get_before_register(self):
        response = await self.get()

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["is_registered"] is False
        assert data["conditions"] == []
        assert data["height_cm"] is None
        assert data["allergies"] is None

    # ---- 저장 ----
    async def test_put_then_get(self):
        # 실행 1: 저장
        response = await self.put(health_body())

        # 확인 1: 저장 응답
        assert response.status_code == status.HTTP_200_OK
        saved = response.json()
        assert saved["is_registered"] is True
        assert saved["height_cm"] == 162.5
        assert saved["allergies"] == "페니실린, 땅콩"  # DB에는 암호문이지만, 응답은 원래 글자
        assert saved["conditions"] == [
            {"condition_code": "hypertension", "condition_text": None},
            {"condition_code": "other", "condition_text": "갑상선 질환"},
        ]
        assert saved["updated_at"].endswith("+09:00")

        # 실행 2 + 확인 2: 다시 조회하면 저장 응답과 똑같아야 함
        fetched = (await self.get()).json()
        assert fetched == saved

    # ---- 422: 검사 실패하면 아무것도 저장되지 않아야 함 ----
    async def test_male_cannot_set_pregnant(self):
        male = await User.create(kakao_id="3002", nickname="건강이c3d4", gender=Gender.MALE, is_profile_completed=True)

        await self.assert_validation_error(
            health_body(is_pregnant_or_nursing=False),
            {"is_pregnant_or_nursing": "여성 회원만 입력할 수 있어요"},
            user=male,
        )

    async def test_height_one_decimal_place(self):
        await self.assert_validation_error(
            health_body(height_cm=162.55),
            {"height_cm": "소수 1자리까지 입력해 주세요"},
        )

    async def test_drinks_over_7(self):
        await self.assert_validation_error(
            health_body(drinks_per_week=8),
            {"drinks_per_week": "7 이하로 입력해 주세요"},
        )

    async def test_other_needs_text(self):
        await self.assert_validation_error(
            health_body(conditions=[{"condition_code": "other"}]),
            {"conditions": "기타 질환 이름을 입력해 주세요"},
        )

    async def test_duplicate_condition(self):
        await self.assert_validation_error(
            health_body(conditions=[{"condition_code": "diabetes"}, {"condition_code": "diabetes"}]),
            {"conditions": "같은 질환이 두 번 들어 있어요"},
        )

    # ---- 전체 교체 ----
    async def test_put_replaces_conditions(self):
        # 실행: 두 번 저장
        await self.put(health_body())
        response = await self.put(health_body(conditions=[{"condition_code": "diabetes"}]))

        # 확인 1: 응답에는 당뇨 하나만 남아야 함
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["conditions"] == [
            {"condition_code": "diabetes", "condition_text": None},
        ]
        # 확인 2: DB에도 한 줄만 남아야 함 (지우고 다시 넣기가 제대로 됐는지)
        assert await UserCondition.filter(user_id=self.user.id).count() == 1

    # ---- 암호화 ----
    async def test_allergies_encrypted_in_db(self):
        await self.put(health_body())

        profile = await HealthProfile.get(user_id=self.user.id)
        assert profile.allergies.startswith("v1:")  # 암호문 표시
        assert "페니실린" not in profile.allergies  # 원래 글자가 그대로 들어 있으면 안 됨

        condition = await UserCondition.get(user_id=self.user.id, condition_code="other")
        assert condition.condition_text.startswith("v1:")

    # ---- GET /users/me ----
    async def test_get_me(self):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["user_id"] == self.user.id
        assert data["nickname"] == "건강이a1b2"
        assert data["gender"] == "female"
