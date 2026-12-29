"""카카오 추가 동의 API `POST /kakao-consents` (명세 7-G, REQ-NOTI-006). 테스트 DB 사용, 카카오는 가짜.

인가 코드를 토큰으로 바꿔 같은 카카오 계정·필요한 동의를 확인하고 암호화해 저장합니다. 잠시 꺼진 연결은 다시 켭니다.
"""

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.crypto import decrypt_text
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import ConsentType, PartnerStatus, SignupType
from app.models.notifications import PartnerLink
from app.models.users import User, UserConsent
from app.services.kakao_talk import KakaoApiError, KakaoCodeInvalidError, get_kakao_talk_client
from app.tests.notification.fakes import FakeKakaoTalk


class KakaoConsentsApiTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="6001", nickname="회원a1b2", is_profile_completed=True)
        self.partner = await User.create(kakao_id="6002", nickname="파트너c3")
        self.kakao = FakeKakaoTalk(kakao_id="6001")
        app.dependency_overrides[get_kakao_talk_client] = lambda: self.kakao

    async def asyncTearDown(self) -> None:
        app.dependency_overrides.pop(get_kakao_talk_client, None)
        await super().asyncTearDown()

    async def post(self, code: str = "c1", user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(
                "/api/v1/kakao-consents", json={"code": code}, headers={"Authorization": f"Bearer {token}"}
            )

    async def test_saves_encrypted_tokens_and_consent(self) -> None:
        response = await self.post("c1")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        user = await User.get(id=self.user.id)
        assert user.kakao_access_token != "at-c1"  # 평문으로 저장하지 않음
        assert decrypt_text(user.kakao_access_token) == "at-c1"
        assert decrypt_text(user.kakao_refresh_token) == "rt-c1"
        consent = await UserConsent.get(user_id=self.user.id, consent_type=ConsentType.KAKAO_MESSAGE)
        assert consent.agreed is True

    async def test_other_kakao_account_is_409_and_saves_nothing(self) -> None:
        self.kakao.kakao_id = "9999"

        response = await self.post()

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "KAKAO_ACCOUNT_MISMATCH"
        assert (await User.get(id=self.user.id)).kakao_access_token is None

    async def test_missing_scope_is_422_and_saves_nothing(self) -> None:
        self.kakao.scopes = frozenset({"profile_nickname", "friends"})

        response = await self.post()

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["code"] == "KAKAO_SCOPE_MISSING"
        assert (await User.get(id=self.user.id)).kakao_access_token is None
        assert not await UserConsent.exists(user_id=self.user.id, consent_type=ConsentType.KAKAO_MESSAGE)

    async def test_bad_code_is_validation_error_on_code(self) -> None:
        self.kakao.exchange_error = KakaoCodeInvalidError()

        response = await self.post("expired")

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        body = response.json()
        assert body["code"] == "VALIDATION_ERROR"
        assert "code" in body["fields"]

    async def test_kakao_down_is_502(self) -> None:
        self.kakao.exchange_error = KakaoApiError()

        response = await self.post()

        assert response.status_code == status.HTTP_502_BAD_GATEWAY
        assert response.json()["code"] == "EXTERNAL_API_ERROR"

    async def test_demo_user_is_403(self) -> None:
        demo = await User.create(
            kakao_id="demo:1", nickname="데모d1", is_profile_completed=True, signup_type=SignupType.DEMO
        )

        response = await self.post(user=demo)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "DEMO_NOT_ALLOWED"

    async def test_profile_not_completed_is_403(self) -> None:
        response = await self.post(user=self.partner)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "PROFILE_REQUIRED"

    async def test_paused_link_becomes_active_when_partner_is_still_friend(self) -> None:
        link = await PartnerLink.create(
            user=self.user,
            partner_user=self.partner,
            status=PartnerStatus.PAUSED,
            paused_reason="token_expired",
            partner_kakao_uuid="u-old",
        )
        self.kakao.friends = {"at-c2": {"6002": "u-new"}}

        response = await self.post("c2")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        link = await PartnerLink.get(id=link.id)
        assert link.status == PartnerStatus.ACTIVE
        assert link.paused_reason is None
        assert link.partner_kakao_uuid == "u-new"

    async def test_paused_link_stays_paused_when_not_friend(self) -> None:
        link = await PartnerLink.create(
            user=self.user, partner_user=self.partner, status=PartnerStatus.PAUSED, paused_reason="token_expired"
        )

        response = await self.post("c3")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert (await PartnerLink.get(id=link.id)).status == PartnerStatus.PAUSED
