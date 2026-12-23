"""파트너 간단 가입 회원의 탈퇴와 탈퇴 때 파트너 연결 끊기 (REQ-USER-011, REQ-NOTI-006, #356 리뷰). 테스트 DB 사용, 카카오는 가짜.

- 링크로 들어온 파트너는 추가 정보 입력 전이라도 `DELETE /users/me`로 탈퇴할 수 있음(명세 1-1 예외)
- 탈퇴하면 회원 쪽·파트너 쪽 열린 연결이 모두 `ended`가 되어 상대 화면에서도 사라짐
"""

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import PartnerStatus, SignupType, UserStatus
from app.models.notifications import PartnerLink
from app.models.users import User
from app.services.kakao_oauth import KakaoOAuthClient, get_kakao_client


class FakeKakaoOAuth(KakaoOAuthClient):
    async def unlink_user(self, kakao_id: str, encrypted_access_token: str | None = None) -> None:
        return None


class PartnerWithdrawTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.member = await User.create(kakao_id="6001", nickname="엄마a1", is_profile_completed=True)
        self.partner = await User.create(kakao_id="6002", nickname="딸b2", signup_type=SignupType.PARTNER)
        app.dependency_overrides[get_kakao_client] = lambda: FakeKakaoOAuth()

    async def asyncTearDown(self) -> None:
        app.dependency_overrides.pop(get_kakao_client, None)
        await super().asyncTearDown()

    async def call(self, method: str, path: str, user: User):
        headers = {"Authorization": f"Bearer {AccessToken.for_user(user)}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, f"/api/v1{path}", headers=headers)

    async def test_partner_without_profile_can_withdraw(self) -> None:
        response = await self.call("DELETE", "/users/me", self.partner)

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert (await User.get(id=self.partner.id)).status == UserStatus.WITHDRAWN

    async def test_partner_withdraw_ends_link_and_member_sees_none(self) -> None:
        link = await PartnerLink.create(user=self.member, partner_user=self.partner, status=PartnerStatus.ACTIVE)

        await self.call("DELETE", "/users/me", self.partner)

        link = await PartnerLink.get(id=link.id)
        assert (link.status, link.ended_by_id) == (PartnerStatus.ENDED, self.partner.id)
        assert link.ended_at is not None
        assert (await self.call("GET", "/partner-links/me", self.member)).json()["as_member"] is None

    async def test_member_withdraw_ends_links_and_partner_sees_none(self) -> None:
        link = await PartnerLink.create(user=self.member, partner_user=self.partner, status=PartnerStatus.PAUSED)

        await self.call("DELETE", "/users/me", self.member)

        assert (await PartnerLink.get(id=link.id)).status == PartnerStatus.ENDED
        assert (await self.call("GET", "/partner-links/me", self.partner)).json()["as_partner"] == []

    async def test_member_withdraw_cancels_invite(self) -> None:
        link = await PartnerLink.create(user=self.member, invite_token="a" * 32)

        await self.call("DELETE", "/users/me", self.member)

        link = await PartnerLink.get(id=link.id)
        assert (link.status, link.invite_token) == (PartnerStatus.ENDED, None)

    async def test_other_links_are_untouched(self) -> None:
        other = await User.create(kakao_id="6003", nickname="아빠c3", is_profile_completed=True)
        link = await PartnerLink.create(user=other, partner_user=self.member, status=PartnerStatus.ACTIVE)

        await self.call("DELETE", "/users/me", self.partner)

        assert (await PartnerLink.get(id=link.id)).status == PartnerStatus.ACTIVE
