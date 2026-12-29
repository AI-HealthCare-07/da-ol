"""파트너 연결 테이블 (ERD partner_links, 명세 7-G, REQ-NOTI-006): 회원당 열린 연결 1개, 알림 이력과의 연결."""

from datetime import date, time

import pytest
from tortoise.contrib.test import TestCase
from tortoise.exceptions import IntegrityError

from app.models.enums import NotificationChannel, NotificationType, PartnerStatus
from app.models.notifications import Notification, PartnerLink
from app.models.users import User


class TestPartnerLinkModel(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.member = await User.create(kakao_id="6001", nickname="회원a1b2", is_profile_completed=True)
        self.partner = await User.create(kakao_id="6002", nickname="파트너c3")

    async def test_defaults_invited_and_30_minutes(self) -> None:
        link = await PartnerLink.create(user=self.member, invite_token="t" * 32)

        assert link.status == PartnerStatus.INVITED
        assert link.wait_minutes == 30
        assert link.partner_user_id is None

    async def test_one_open_link_per_member(self) -> None:
        # 회원당 invited·active·paused 행은 1개 = 파트너 1명 (부분 unique 인덱스)
        await PartnerLink.create(user=self.member, status=PartnerStatus.ACTIVE, partner_user=self.partner)

        with pytest.raises(IntegrityError):
            await PartnerLink.create(user=self.member, invite_token="t" * 32)

    async def test_ended_links_do_not_block_new_invite(self) -> None:
        await PartnerLink.create(user=self.member, status=PartnerStatus.ENDED)
        await PartnerLink.create(user=self.member, status=PartnerStatus.ENDED)

        await PartnerLink.create(user=self.member, invite_token="t" * 32)

        assert await PartnerLink.filter(user=self.member).count() == 3

    async def test_partner_can_have_many_members(self) -> None:
        other = await User.create(kakao_id="6003", nickname="회원d4e5", is_profile_completed=True)
        await PartnerLink.create(user=self.member, status=PartnerStatus.ACTIVE, partner_user=self.partner)

        await PartnerLink.create(user=other, status=PartnerStatus.ACTIVE, partner_user=self.partner)

        assert await PartnerLink.filter(partner_user=self.partner).count() == 2

    async def test_invite_token_is_unique(self) -> None:
        other = await User.create(kakao_id="6004", nickname="회원f6g7", is_profile_completed=True)
        await PartnerLink.create(user=self.member, invite_token="same" * 8)

        with pytest.raises(IntegrityError):
            await PartnerLink.create(user=other, invite_token="same" * 8)

    async def test_notification_keeps_link(self) -> None:
        link = await PartnerLink.create(user=self.member, status=PartnerStatus.ACTIVE, partner_user=self.partner)

        note = await Notification.create(
            user=self.partner,
            subject_user=self.member,
            type=NotificationType.PARTNER_MISSED,
            channel=NotificationChannel.KAKAO,
            title="다올",
            body="회원a1b2님이 아직 저녁 약을 체크하지 않았어요. 한번 챙겨 주세요.",
            log_date=date(2026, 12, 22),
            scheduled_time=time(19, 0),
            partner_link=link,
        )

        assert (await Notification.get(id=note.id)).partner_link_id == link.id
