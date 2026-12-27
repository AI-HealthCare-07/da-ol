"""알림 테이블 (ERD push_subscriptions·notifications, 명세 7-G): 기기별 웹 푸시 구독과 회차별 발송 이력."""

from datetime import date, time

import pytest
from tortoise.contrib.test import TestCase
from tortoise.exceptions import IntegrityError

from app.models.enums import NotificationChannel, NotificationType
from app.models.notifications import Notification, PushSubscription
from app.models.users import User

ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc"


class TestPushSubscriptionModel(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="5001", nickname="알림a1b2")

    async def test_one_row_per_endpoint(self) -> None:
        # 같은 기기·브라우저(endpoint)는 한 행. 다른 회원이 켜면 새 행이 아니라 그 행을 바꿈(명세 7-G)
        other = await User.create(kakao_id="5002", nickname="알림c3d4")
        await PushSubscription.create(user=self.user, endpoint=ENDPOINT, p256dh="p", auth="a")

        with pytest.raises(IntegrityError):
            await PushSubscription.create(user=other, endpoint=ENDPOINT, p256dh="p", auth="a")

    async def test_rows_are_deleted_with_user(self) -> None:
        await PushSubscription.create(user=self.user, endpoint=ENDPOINT, p256dh="p", auth="a")

        await self.user.delete()

        assert await PushSubscription.filter(user_id=self.user.id).count() == 0


class TestNotificationModel(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="5101", nickname="알림e5f6")

    async def make(self, user: User, subject: User, channel: NotificationChannel) -> Notification:
        return await Notification.create(
            user=user,
            subject_user=subject,
            type=NotificationType.DOSE,
            channel=channel,
            title="다올",
            body="19:30 약 드실 시간이에요 (2개)",
            log_date=date(2026, 12, 20),
            scheduled_time=time(19, 30),
        )

    async def test_same_slot_same_channel_is_sent_once(self) -> None:
        # 워커가 여러 번 돌아도 같은 회차·같은 채널은 한 번만 (NOTI-002)
        await self.make(self.user, self.user, NotificationChannel.WEB_PUSH)

        with pytest.raises(IntegrityError):
            await self.make(self.user, self.user, NotificationChannel.WEB_PUSH)

    async def test_same_slot_other_channel_is_allowed(self) -> None:
        # 같은 회차를 웹 푸시(NOTI-002)와 카카오톡 기록(NOTI-005)으로 각각 보냄 (12/19 unique 에 channel 추가)
        await self.make(self.user, self.user, NotificationChannel.WEB_PUSH)
        await self.make(self.user, self.user, NotificationChannel.KAKAO)

        assert await Notification.filter(user=self.user).count() == 2

    async def test_partner_can_get_same_slot_of_two_members(self) -> None:
        # 파트너가 두 회원을 챙기면 같은 시각 회차라도 회원마다 따로 기록 (subject_user 로 구분)
        partner = await User.create(kakao_id="5102", nickname="파트g7h8")
        other_member = await User.create(kakao_id="5103", nickname="회원i9j0")
        await self.make(partner, self.user, NotificationChannel.KAKAO)
        await self.make(partner, other_member, NotificationChannel.KAKAO)

        assert await Notification.filter(user=partner).count() == 2

    async def test_unsent_row_keeps_fail_reason(self) -> None:
        row = await self.make(self.user, self.user, NotificationChannel.WEB_PUSH)
        row.fail_reason = "api_error"
        await row.save()

        saved = await Notification.get(id=row.id)
        assert saved.sent_at is None
        assert saved.fail_reason == "api_error"
        assert saved.scheduled_time == time(19, 30)
