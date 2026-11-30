"""POST /users/me/profile (명세 4장): 추가 정보 + 필수 약관 3종 동의."""

from datetime import timedelta
from typing import Any

from dateutil.relativedelta import relativedelta
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.dtos.users import kst_today
from app.main import app
from app.models.enums import ConsentType, Gender
from app.models.users import User, UserConsent

URL = "/api/v1/users/me/profile"
CONSENTS = [
    {"consent_type": "terms", "agreed": True},
    {"consent_type": "privacy", "agreed": True},
    {"consent_type": "sensitive_health", "agreed": True},
]


def profile_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"name": "김다올", "birth_date": "1958-03-14", "gender": "female", "consents": CONSENTS}
    body.update(overrides)
    return body


class TestCompleteProfile(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="2001", nickname="다올이a3f9", email="daol@example.com")

    async def post(self, body: dict[str, Any], user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(URL, json=body, headers={"Authorization": f"Bearer {token}"})

    async def assert_validation_error(self, body: dict[str, Any], expected_fields: dict[str, str]) -> None:
        response = await self.post(body)
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        data = response.json()
        assert data["code"] == "VALIDATION_ERROR"
        assert data["fields"] == expected_fields
        await self.user.refresh_from_db()
        assert self.user.is_profile_completed is False
        assert await UserConsent.filter(user_id=self.user.id).count() == 0

    # ---- 성공 ----
    async def test_success_saves_profile_and_consents(self):
        response = await self.post(profile_body(name="  김다올  "))

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["user_id"] == self.user.id
        assert data["nickname"] == "다올이a3f9"
        assert data["email"] == "daol@example.com"
        assert data["name"] == "김다올"  # 앞뒤 공백 제거
        assert data["birth_date"] == "1958-03-14"
        assert data["gender"] == "female"
        assert data["is_profile_completed"] is True
        assert data["created_at"].endswith("+09:00")

        user = await User.get(id=self.user.id)
        assert (user.name, str(user.birth_date), user.gender, user.is_profile_completed) == (
            "김다올", "1958-03-14", Gender.FEMALE, True,
        )  # fmt: skip
        consents = await UserConsent.filter(user_id=self.user.id).order_by("id")
        assert {c.consent_type for c in consents} == {
            ConsentType.TERMS, ConsentType.PRIVACY, ConsentType.SENSITIVE_HEALTH,
        }  # fmt: skip
        assert all(c.agreed for c in consents)

    async def test_existing_consent_row_is_updated_not_duplicated(self):
        await UserConsent.create(user=self.user, consent_type=ConsentType.TERMS, agreed=False)
        response = await self.post(profile_body())
        assert response.status_code == status.HTTP_200_OK
        assert await UserConsent.filter(user_id=self.user.id).count() == 3
        assert (await UserConsent.get(user_id=self.user.id, consent_type=ConsentType.TERMS)).agreed is True

    async def test_exactly_14th_birthday_is_allowed(self):
        birthday = kst_today() - relativedelta(years=14)
        response = await self.post(profile_body(birth_date=birthday.isoformat()))
        assert response.status_code == status.HTTP_200_OK

    # ---- 409 ----
    async def test_second_call_is_conflict(self):
        assert (await self.post(profile_body())).status_code == status.HTTP_200_OK

        response = await self.post(profile_body(name="다른이름", gender="male"))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "PROFILE_ALREADY_COMPLETED"
        user = await User.get(id=self.user.id)
        assert (user.name, user.gender) == ("김다올", Gender.FEMALE)  # 처음 값 그대로

    # ---- 422 ----
    async def test_under_14_is_rejected(self):
        birthday = kst_today() - relativedelta(years=14) + timedelta(days=1)  # 내일이 14번째 생일
        await self.assert_validation_error(
            profile_body(birth_date=birthday.isoformat()), {"birth_date": "만 14세 이상만 가입할 수 있어요"}
        )

    async def test_future_birth_date(self):
        tomorrow = kst_today() + timedelta(days=1)
        await self.assert_validation_error(
            profile_body(birth_date=tomorrow.isoformat()), {"birth_date": "오늘 이전 날짜를 입력해 주세요"}
        )

    async def test_birth_date_before_1900(self):
        await self.assert_validation_error(
            profile_body(birth_date="1899-12-31"), {"birth_date": "1900년 1월 1일 이후 날짜를 입력해 주세요"}
        )

    async def test_blank_and_too_long_name(self):
        await self.assert_validation_error(profile_body(name="   "), {"name": "1자 이상 입력해 주세요"})
        await self.assert_validation_error(profile_body(name="가" * 21), {"name": "20자 이하로 입력해 주세요"})

    async def test_wrong_gender(self):
        await self.assert_validation_error(profile_body(gender="other"), {"gender": "선택할 수 있는 값이 아니에요"})

    async def test_missing_fields(self):
        await self.assert_validation_error(
            {},
            {
                "name": "필수 항목이에요",
                "birth_date": "필수 항목이에요",
                "gender": "필수 항목이에요",
                "consents": "필수 항목이에요",
            },
        )

    async def test_consent_missing_or_not_agreed(self):
        message = {"consents": "필수 약관에 모두 동의해 주세요"}
        await self.assert_validation_error(profile_body(consents=CONSENTS[:2]), message)
        not_agreed = [*CONSENTS[:2], {"consent_type": "sensitive_health", "agreed": False}]
        await self.assert_validation_error(profile_body(consents=not_agreed), message)

    async def test_duplicate_consent(self):
        await self.assert_validation_error(
            profile_body(consents=[*CONSENTS, {"consent_type": "terms", "agreed": True}]),
            {"consents": "같은 약관이 두 번 들어 있어요"},
        )

    async def test_unknown_consent_type(self):
        # 1차는 필수 3종만 받음. 선택 동의(kakao_message)는 2차
        await self.assert_validation_error(
            profile_body(consents=[*CONSENTS, {"consent_type": "kakao_message", "agreed": True}]),
            {"consents[3].consent_type": "선택할 수 있는 값이 아니에요"},
        )

    async def test_several_errors_at_once(self):
        birthday = kst_today() - relativedelta(years=10)
        await self.assert_validation_error(
            profile_body(name="", birth_date=birthday.isoformat()),
            {"name": "1자 이상 입력해 주세요", "birth_date": "만 14세 이상만 가입할 수 있어요"},
        )

    # ---- 401 ----
    async def test_requires_login(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(URL, json=profile_body())
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()["code"] == "UNAUTHORIZED"
