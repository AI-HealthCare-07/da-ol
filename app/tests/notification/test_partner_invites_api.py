"""파트너 초대·미리 보기·수락 API (명세 7-G, REQ-NOTI-006, USER-002 파트너 간단 가입). 테스트 DB 사용, 카카오는 가짜.

- `POST /partner-invites`: 24시간 링크, 카카오 동의 없으면 409, 이미 연결이면 409, 초대 중이면 토큰만 새로
- `GET /partner-invites/{token}`: 인증 없이 회원 닉네임·만료 시각, 만료·없음은 410
- `POST /partner-invites/{token}/accept`: 회원 친구 목록에서 파트너 uuid를 찾아 연결, 친구 아니면 409
"""

from datetime import datetime, timedelta

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.crypto import encrypt_text
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import ConsentType, PartnerStatus, SignupType
from app.models.notifications import PartnerLink
from app.models.users import User, UserConsent
from app.services.kakao_talk import KakaoApiError, get_kakao_talk_client
from app.tests.notification.fakes import FakeKakaoTalk

AGREE_ALL = {"agree_terms": True, "agree_privacy": True, "agree_partner_receive": True}


def now() -> datetime:
    return datetime.now(config.TIMEZONE)


class PartnerInvitesApiTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.member = await User.create(
            kakao_id="6001",
            nickname="엄마a1",
            is_profile_completed=True,
            kakao_access_token=encrypt_text("member-at"),
            kakao_access_expires_at=now() + timedelta(hours=6),
            kakao_refresh_token=encrypt_text("member-rt"),
            kakao_refresh_expires_at=now() + timedelta(days=30),
        )
        self.partner = await User.create(kakao_id="6002", nickname="딸b2")  # 링크로 처음 로그인한 새 회원
        self.kakao = FakeKakaoTalk()
        self.kakao.friends = {"member-at": {"6002": "u-partner"}}
        app.dependency_overrides[get_kakao_talk_client] = lambda: self.kakao

    async def asyncTearDown(self) -> None:
        app.dependency_overrides.pop(get_kakao_talk_client, None)
        await super().asyncTearDown()

    async def call(self, method: str, path: str, body: dict | None = None, user: User | None = None):
        headers = {"Authorization": f"Bearer {AccessToken.for_user(user)}"} if user else {}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, f"/api/v1{path}", json=body, headers=headers)

    async def invite(self, user: User | None = None, agree: bool = True):
        return await self.call("POST", "/partner-invites", {"agree_partner_share": agree}, user or self.member)

    async def invited_link(self, **kwargs) -> PartnerLink:
        defaults = {"invite_token": "a" * 32, "invite_expires_at": now() + timedelta(hours=24)}
        return await PartnerLink.create(user=self.member, **(defaults | kwargs))

    # ---- POST /partner-invites ----
    async def test_invite_creates_24h_link_and_consent(self) -> None:
        response = await self.invite()

        assert response.status_code == status.HTTP_201_CREATED
        body = response.json()
        link = await PartnerLink.get(id=body["partner_link_id"])
        assert link.status == PartnerStatus.INVITED
        assert len(link.invite_token) == 32
        assert body["invite_url"] == f"{config.FRONTEND_BASE_URL}/partner/invite/{link.invite_token}"
        expires = datetime.fromisoformat(body["invite_expires_at"])
        assert timedelta(hours=23, minutes=59) < expires - now() <= timedelta(hours=24)
        consent = await UserConsent.get(user_id=self.member.id, consent_type=ConsentType.PARTNER_SHARE)
        assert consent.agreed is True

    async def test_invite_again_replaces_token_without_new_row(self) -> None:
        first = (await self.invite()).json()

        second = (await self.invite()).json()

        assert second["partner_link_id"] == first["partner_link_id"]
        assert second["invite_url"] != first["invite_url"]
        assert await PartnerLink.filter(user=self.member).count() == 1

    async def test_invite_without_agreement_is_422(self) -> None:
        response = await self.invite(agree=False)

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "agree_partner_share" in response.json()["fields"]
        assert not await PartnerLink.exists(user=self.member)

    async def test_invite_without_kakao_token_is_409(self) -> None:
        await User.filter(id=self.member.id).update(kakao_access_token=None)

        response = await self.invite()

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "KAKAO_CONSENT_REQUIRED"

    async def test_invite_when_linked_is_409(self) -> None:
        await PartnerLink.create(user=self.member, partner_user=self.partner, status=PartnerStatus.PAUSED)

        response = await self.invite()

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "PARTNER_ALREADY_LINKED"

    async def test_invite_by_demo_is_403(self) -> None:
        demo = await User.create(
            kakao_id="demo:1", nickname="데모d1", is_profile_completed=True, signup_type=SignupType.DEMO
        )

        response = await self.invite(user=demo)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json()["code"] == "DEMO_NOT_ALLOWED"

    # ---- GET /partner-invites/{token} ----
    async def test_preview_without_login_shows_member_nickname(self) -> None:
        link = await self.invited_link()

        response = await self.call("GET", f"/partner-invites/{link.invite_token}")

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["member_nickname"] == "엄마a1"
        assert set(body) == {"member_nickname", "invite_expires_at"}  # 이름·건강 정보는 주지 않음

    async def test_preview_expired_or_unknown_is_410(self) -> None:
        link = await self.invited_link(invite_expires_at=now() - timedelta(seconds=1))

        expired = await self.call("GET", f"/partner-invites/{link.invite_token}")
        unknown = await self.call("GET", f"/partner-invites/{'z' * 32}")

        for response in (expired, unknown):
            assert response.status_code == status.HTTP_410_GONE
            assert response.json()["code"] == "INVITE_EXPIRED"
            assert response.json()["message"] == "초대가 만료되었어요. 다시 초대를 요청해 주세요"

    # ---- POST /partner-invites/{token}/accept ----
    async def accept(self, link: PartnerLink, user: User | None = None, body: dict | None = None):
        return await self.call(
            "POST", f"/partner-invites/{link.invite_token}/accept", body or AGREE_ALL, user or self.partner
        )

    async def test_accept_links_partner_without_profile(self) -> None:
        link = await self.invited_link()

        response = await self.accept(link)

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"partner_link_id": link.id, "member_nickname": "엄마a1"}
        link = await PartnerLink.get(id=link.id)
        assert link.status == PartnerStatus.ACTIVE
        assert link.partner_user_id == self.partner.id
        assert link.partner_kakao_uuid == "u-partner"
        assert link.invite_token is None
        assert link.accepted_at is not None
        partner = await User.get(id=self.partner.id)
        assert partner.signup_type == SignupType.PARTNER
        agreed = await UserConsent.filter(user_id=self.partner.id, agreed=True).values_list("consent_type", flat=True)
        assert set(agreed) == {ConsentType.TERMS, ConsentType.PRIVACY, ConsentType.PARTNER_RECEIVE}

    async def test_accept_by_general_member_keeps_signup_type(self) -> None:
        await User.filter(id=self.partner.id).update(is_profile_completed=True)
        link = await self.invited_link()

        response = await self.accept(link)

        assert response.status_code == status.HTTP_200_OK
        assert (await User.get(id=self.partner.id)).signup_type == SignupType.GENERAL

    async def test_accept_not_friend_is_409_and_stays_invited(self) -> None:
        self.kakao.friends = {"member-at": {}}
        link = await self.invited_link()

        response = await self.accept(link)

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "NOT_KAKAO_FRIEND"
        assert response.json()["message"] == "카카오톡 친구여야 파트너로 연결할 수 있어요"
        assert (await PartnerLink.get(id=link.id)).status == PartnerStatus.INVITED

    async def test_accept_own_invite_is_422(self) -> None:
        link = await self.invited_link()

        response = await self.accept(link, user=self.member)

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["code"] == "INVITE_SELF"

    async def test_accept_expired_is_410(self) -> None:
        link = await self.invited_link(invite_expires_at=now() - timedelta(minutes=1))

        response = await self.accept(link)

        assert response.status_code == status.HTTP_410_GONE
        assert response.json()["code"] == "INVITE_EXPIRED"

    async def test_accept_twice_is_410(self) -> None:
        link = await self.invited_link()
        await self.accept(link)
        other = await User.create(kakao_id="6003", nickname="아들c3")
        self.kakao.friends["member-at"]["6003"] = "u-other"

        response = await self.call("POST", f"/partner-invites/{'a' * 32}/accept", AGREE_ALL, other)

        assert response.status_code == status.HTTP_410_GONE

    async def test_accept_without_consents_is_422(self) -> None:
        link = await self.invited_link()

        response = await self.accept(link, body=AGREE_ALL | {"agree_partner_receive": False})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "agree_partner_receive" in response.json()["fields"]
        assert (await PartnerLink.get(id=link.id)).status == PartnerStatus.INVITED

    async def test_accept_when_member_token_gone_is_409(self) -> None:
        await User.filter(id=self.member.id).update(kakao_access_token=None)
        link = await self.invited_link()

        response = await self.accept(link)

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "KAKAO_CONSENT_REQUIRED"
        assert response.json()["message"] == "초대한 분께 다시 초대를 요청해 주세요"

    async def test_accept_when_kakao_down_is_502(self) -> None:
        self.kakao.friends_error = KakaoApiError()
        link = await self.invited_link()

        response = await self.accept(link)

        assert response.status_code == status.HTTP_502_BAD_GATEWAY

    async def test_accept_by_demo_is_403(self) -> None:
        demo = await User.create(
            kakao_id="demo:2", nickname="데모d2", is_profile_completed=True, signup_type=SignupType.DEMO
        )
        link = await self.invited_link()

        response = await self.accept(link, user=demo)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    async def test_accept_needs_login(self) -> None:
        link = await self.invited_link()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(f"/api/v1/partner-invites/{link.invite_token}/accept", json=AGREE_ALL)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class MeIsPartnerTest(TestCase):
    """GET /users/me의 is_partner: 파트너 간단 가입 회원이면 true (화면이 추가 정보 입력 대신 /partner로 보냄)"""

    async def me(self, user: User) -> dict:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(
                "/api/v1/users/me", headers={"Authorization": f"Bearer {AccessToken.for_user(user)}"}
            )
        return response.json()

    async def test_partner_signup_is_partner(self) -> None:
        user = await User.create(kakao_id="7001", nickname="딸p1", signup_type=SignupType.PARTNER)

        assert (await self.me(user))["is_partner"] is True

    async def test_general_member_is_not_partner(self) -> None:
        user = await User.create(kakao_id="7002", nickname="엄마g1", is_profile_completed=True)

        assert (await self.me(user))["is_partner"] is False
