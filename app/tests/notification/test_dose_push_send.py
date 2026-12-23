"""웹 푸시 발송 작업 send_dose_pushes() 중 '이력 남기고 보내기' (명세 7-G, REQ-NOTI-002). 테스트 DB, 가짜 보내기 함수."""

import json
from datetime import date, datetime, time

from tortoise.contrib.test import TestCase

from app.core import config
from app.jobs.dose_push import PushGoneError, send_dose_pushes
from app.models.enums import CycleType, IntakeStatus, NotificationChannel, NotificationType, PrescriptionSource
from app.models.intake import IntakeLog
from app.models.notifications import Notification, PushSubscription
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import User
from app.tests.notification.fakes import FakePushSender

TODAY = date(2026, 12, 21)
NOW = datetime(2026, 12, 21, 19, 35, tzinfo=config.TIMEZONE)
PHONE = "https://fcm.googleapis.com/fcm/send/phone"
PC = "https://fcm.googleapis.com/fcm/send/pc"


class DosePushTestBase(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="9301", nickname="발송회원b1", is_profile_completed=True)
        self.phone = await PushSubscription.create(user=self.user, endpoint=PHONE, p256dh="p1", auth="a1")
        rx = await Prescription.create(user=self.user, source=PrescriptionSource.MANUAL)
        for name in ("메트포르민", "아스피린"):
            item = await PrescriptionItem.create(
                prescription=rx,
                drug_name_raw=name,
                dose_text="1정",
                cycle_type=CycleType.DAILY,
                start_date=TODAY,
                total_days=7,
            )
            await IntakeLog.create(
                user=self.user,
                prescription_item=item,
                log_date=TODAY,
                scheduled_time=time(19, 30),
                dose_text="1정",
                status=IntakeStatus.PENDING,
            )


class SendDosePushesTest(DosePushTestBase):
    async def test_records_history_and_sends_once_without_drug_names(self) -> None:
        sender = FakePushSender()

        await send_dose_pushes(NOW, sender)

        note = await Notification.get()
        assert (note.user_id, note.subject_user_id) == (self.user.id, self.user.id)
        assert (note.type, note.channel) == (NotificationType.DOSE, NotificationChannel.WEB_PUSH)
        assert (note.log_date, note.scheduled_time) == (TODAY, time(19, 30))
        assert (note.title, note.body) == ("다올", "19:30 약 드실 시간이에요 (2개)")
        [(target, payload)] = sender.calls
        assert (target.endpoint, target.p256dh, target.auth) == (PHONE, "p1", "a1")
        message = json.loads(payload)
        assert (message["title"], message["body"]) == (note.title, note.body)
        assert message["url"] == note.link_path
        assert "메트포르민" not in payload and "아스피린" not in payload  # 잠금 화면에 보이므로 약 이름 없음

    async def test_same_dose_is_sent_only_once_across_runs(self) -> None:
        sender = FakePushSender()

        await send_dose_pushes(NOW, sender)
        await send_dose_pushes(NOW, sender)  # 워커가 1분마다 돌아도 같은 회차는 한 번만

        assert len(sender.calls) == 1
        assert await Notification.all().count() == 1

    async def test_skips_dose_already_in_history(self) -> None:
        await Notification.create(
            user=self.user,
            subject_user=self.user,
            type=NotificationType.DOSE,
            channel=NotificationChannel.WEB_PUSH,
            title="다올",
            body="이미 보냄",
            log_date=TODAY,
            scheduled_time=time(19, 30),
        )
        sender = FakePushSender()

        await send_dose_pushes(NOW, sender)

        assert sender.calls == []

    async def test_other_channel_history_does_not_block_web_push(self) -> None:
        # 카카오톡 기록(NOTI-005)을 보냈어도 웹 푸시는 따로 보냄
        await Notification.create(
            user=self.user,
            subject_user=self.user,
            type=NotificationType.DOSE,
            channel=NotificationChannel.KAKAO,
            title="다올",
            body="카톡",
            log_date=TODAY,
            scheduled_time=time(19, 30),
        )
        sender = FakePushSender()

        await send_dose_pushes(NOW, sender)

        assert len(sender.calls) == 1


class DosePushResultTest(DosePushTestBase):
    """보낸 결과를 이력에 적기: 하나라도 성공이면 sent_at, 모두 실패면 fail_reason, 404·410 구독은 지움"""

    async def test_success_records_sent_at(self) -> None:
        await send_dose_pushes(NOW, FakePushSender())

        note = await Notification.get()
        assert note.sent_at == NOW
        assert note.fail_reason is None

    async def test_one_success_among_failures_counts_as_sent_and_keeps_going(self) -> None:
        pc = await PushSubscription.create(user=self.user, endpoint=PC, p256dh="p2", auth="a2")
        sender = FakePushSender(failures={PHONE: RuntimeError("push server down")})

        await send_dose_pushes(NOW, sender)

        assert {target.endpoint for target, _ in sender.calls} == {PHONE, PC}  # 하나가 실패해도 나머지 기기로 계속 보냄
        note = await Notification.get()
        assert note.sent_at == NOW
        assert note.fail_reason is None
        assert await PushSubscription.filter(id=pc.id).exists()
        assert await PushSubscription.filter(id=self.phone.id).exists()  # 일시 실패는 구독을 지우지 않음

    async def test_all_failed_records_api_error(self) -> None:
        await send_dose_pushes(NOW, FakePushSender(failures={PHONE: RuntimeError("timeout")}))

        note = await Notification.get()
        assert note.sent_at is None
        assert note.fail_reason == "api_error"

    async def test_gone_subscription_is_deleted(self) -> None:
        pc = await PushSubscription.create(user=self.user, endpoint=PC, p256dh="p2", auth="a2")

        await send_dose_pushes(NOW, FakePushSender(failures={PHONE: PushGoneError()}))  # 404·410

        assert not await PushSubscription.filter(id=self.phone.id).exists()
        assert await PushSubscription.filter(id=pc.id).exists()
        assert (await Notification.get()).sent_at == NOW  # 다른 기기로는 보냈음

    async def test_only_gone_subscription_counts_as_failure(self) -> None:
        await send_dose_pushes(NOW, FakePushSender(failures={PHONE: PushGoneError()}))

        assert not await PushSubscription.filter(user_id=self.user.id).exists()
        note = await Notification.get()
        assert (note.sent_at, note.fail_reason) == (None, "api_error")

    async def test_subscription_outside_push_services_is_deleted_without_sending(self) -> None:
        # 허용 목록(#331 리뷰) 전에 저장된 행: 내부망 주소로 요청을 보내지 않고 지움(SSRF)
        internal = await PushSubscription.create(
            user=self.user, endpoint="https://169.254.169.254/latest/meta-data", p256dh="p2", auth="a2"
        )
        sender = FakePushSender()

        await send_dose_pushes(NOW, sender)

        assert [target.endpoint for target, _ in sender.calls] == [PHONE]
        assert not await PushSubscription.filter(id=internal.id).exists()
        assert (await Notification.get()).sent_at == NOW
