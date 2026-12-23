"""파트너 연결 조회·끊기 API (명세 7-G, REQ-NOTI-006). 테스트 DB 사용.

- `GET /partner-links/me`: 회원 쪽(as_member)·파트너 쪽(as_partner)·카카오 동의 여부. 추가 정보 입력 전 파트너도 부름
- `DELETE /partner-links/{id}`: 회원·파트너 누구든 끊음. 남의 연결·이미 끊긴 연결은 404
"""

from datetime import datetime, timedelta

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.crypto import encrypt_text
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import PartnerStatus
from app.models.notifications import PartnerLink
from app.models.users import User


def now() -> datetime:
    return datetime.now(config.TIMEZONE)


class PartnerLinksApiTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.member = await User.create(
            kakao_id="6001",
            nickname="엄마a1",
            is_profile_completed=True,
            kakao_access_token=encrypt_text("member-at"),
            kakao_access_expires_at=now() + timedelta(hours=6),
        )
        self.partner = await User.create(kakao_id="6002", nickname="딸b2")  # 추가 정보 입력 전 파트너
        self.stranger = await User.create(kakao_id="6009", nickname="남c3", is_profile_completed=True)

    async def call(self, method: str, path: str, user: User):
        headers = {"Authorization": f"Bearer {AccessToken.for_user(user)}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, f"/api/v1{path}", headers=headers)

    async def linked(self, status_: PartnerStatus = PartnerStatus.ACTIVE, **kwargs) -> PartnerLink:
        return await PartnerLink.create(
            user=self.member, partner_user=self.partner, status=status_, partner_kakao_uuid="u", **kwargs
        )

    # ---- GET /partner-links/me ----
    async def test_member_with_no_link(self) -> None:
        await User.filter(id=self.member.id).update(kakao_access_token=None)

        response = await self.call("GET", "/partner-links/me", self.member)

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"as_member": None, "as_partner": [], "kakao_consented": False}

    async def test_member_sees_invite_url_while_invited(self) -> None:
        link = await PartnerLink.create(
            user=self.member, invite_token="a" * 32, invite_expires_at=now() + timedelta(hours=3)
        )

        body = (await self.call("GET", "/partner-links/me", self.member)).json()

        assert body["kakao_consented"] is True
        assert body["as_member"]["partner_link_id"] == link.id
        assert body["as_member"]["status"] == "invited"
        assert body["as_member"]["invite_url"] == f"{config.FRONTEND_BASE_URL}/partner/invite/{'a' * 32}"
        assert body["as_member"]["partner_nickname"] is None

    async def test_expired_invite_is_shown_as_none(self) -> None:
        await PartnerLink.create(
            user=self.member, invite_token="a" * 32, invite_expires_at=now() - timedelta(seconds=1)
        )

        body = (await self.call("GET", "/partner-links/me", self.member)).json()

        assert body["as_member"] is None

    async def test_member_sees_paused_reason(self) -> None:
        await self.linked(PartnerStatus.PAUSED, paused_reason="token_expired")

        as_member = (await self.call("GET", "/partner-links/me", self.member)).json()["as_member"]

        assert as_member["status"] == "paused"
        assert as_member["paused_reason"] == "token_expired"
        assert as_member["partner_nickname"] == "딸b2"
        assert as_member["invite_url"] is None

    async def test_partner_without_profile_sees_member(self) -> None:
        link = await self.linked()

        response = await self.call("GET", "/partner-links/me", self.partner)

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["as_partner"] == [{"partner_link_id": link.id, "member_nickname": "엄마a1"}]
        assert response.json()["as_member"] is None

    async def test_ended_link_is_not_shown(self) -> None:
        await self.linked(PartnerStatus.ENDED)

        body = (await self.call("GET", "/partner-links/me", self.partner)).json()

        assert body["as_partner"] == []

    # ---- DELETE /partner-links/{id} ----
    async def test_member_can_end_link(self) -> None:
        link = await self.linked()

        response = await self.call("DELETE", f"/partner-links/{link.id}", self.member)

        assert response.status_code == status.HTTP_204_NO_CONTENT
        link = await PartnerLink.get(id=link.id)
        assert link.status == PartnerStatus.ENDED
        assert link.ended_by_id == self.member.id
        assert link.ended_at is not None

    async def test_partner_without_profile_can_end_link(self) -> None:
        link = await self.linked()

        response = await self.call("DELETE", f"/partner-links/{link.id}", self.partner)

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert (await PartnerLink.get(id=link.id)).ended_by_id == self.partner.id

    async def test_member_can_cancel_invite(self) -> None:
        link = await PartnerLink.create(user=self.member, invite_token="a" * 32, invite_expires_at=now())

        await self.call("DELETE", f"/partner-links/{link.id}", self.member)

        link = await PartnerLink.get(id=link.id)
        assert link.status == PartnerStatus.ENDED
        assert link.invite_token is None

    async def test_others_link_is_404(self) -> None:
        link = await self.linked()

        response = await self.call("DELETE", f"/partner-links/{link.id}", self.stranger)

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert (await PartnerLink.get(id=link.id)).status == PartnerStatus.ACTIVE

    async def test_already_ended_is_404(self) -> None:
        link = await self.linked(PartnerStatus.ENDED)

        response = await self.call("DELETE", f"/partner-links/{link.id}", self.member)

        assert response.status_code == status.HTTP_404_NOT_FOUND
