"""파트너 알림 발송 작업 send_partner_alerts() (명세 7-G [내부], REQ-NOTI-006). 테스트 DB 사용, 카카오는 가짜.

- 미복용: 복용 시각 + 30분(wait_minutes)이 지금부터 10분 전 사이, 그 회차에 pending, 알림 시각이 취침 전, 연결·동의가 살아 있음
- 체크: 미복용 알림을 보낸 회차의 약이 모두 taken이면 한 번
- 실패: 토큰 → token_expired·paused, 동의 빠짐 → consent_withdrawn·paused, 그 밖 → api_error(연결 그대로)
"""

from datetime import date, datetime, time, timedelta

from tortoise.contrib.test import TestCase

from app.core import config
from app.core.crypto import encrypt_text
from app.jobs.partner_alert import send_partner_alerts
from app.models.enums import (
    ConsentType,
    CycleType,
    IntakeStatus,
    NotificationChannel,
    NotificationType,
    PartnerStatus,
    PrescriptionSource,
    UserStatus,
)
from app.models.intake import IntakeLog
from app.models.notifications import Notification, PartnerLink
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import User, UserConsent
from app.services.kakao_talk import KakaoApiError, KakaoScopeMissingError, KakaoTokenInvalidError
from app.tests.notification.fakes import FakeKakaoTalk

TODAY = date(2026, 12, 21)  # 월요일. 일과가 없으면 기본 일과(아침 08:00, 점심 12:30, 저녁 18:30, 취침 23:00)
DINNER_DOSE = time(19, 30)
ALERT_AT = datetime(2026, 12, 21, 20, 0, tzinfo=config.TIMEZONE)  # 19:30 + 30분


class PartnerAlertJobTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.member = await User.create(
            kakao_id="6001",
            nickname="엄마a1",
            is_profile_completed=True,
            kakao_access_token=encrypt_text("member-at"),
            kakao_access_expires_at=ALERT_AT + timedelta(hours=6),
            kakao_refresh_token=encrypt_text("member-rt"),
            kakao_refresh_expires_at=ALERT_AT + timedelta(days=30),
        )
        self.partner = await User.create(kakao_id="6002", nickname="딸b2")
        self.link = await PartnerLink.create(
            user=self.member, partner_user=self.partner, status=PartnerStatus.ACTIVE, partner_kakao_uuid="u-partner"
        )
        await UserConsent.create(user=self.member, consent_type=ConsentType.PARTNER_SHARE, agreed=True)
        await UserConsent.create(user=self.partner, consent_type=ConsentType.PARTNER_RECEIVE, agreed=True)
        rx = await Prescription.create(user=self.member, source=PrescriptionSource.MANUAL)
        self.items = [
            await PrescriptionItem.create(
                prescription=rx,
                drug_name_raw=f"약{i}",
                dose_text="1정",
                cycle_type=CycleType.DAILY,
                start_date=TODAY,
                total_days=7,
            )
            for i in range(2)
        ]
        self.kakao = FakeKakaoTalk()

    async def log(
        self, item: PrescriptionItem, at: time | None = DINNER_DOSE, status=IntakeStatus.PENDING
    ) -> IntakeLog:
        return await IntakeLog.create(
            user=self.member, prescription_item=item, log_date=TODAY, scheduled_time=at, dose_text="1정", status=status
        )

    async def tick(self, now: datetime = ALERT_AT) -> None:
        await send_partner_alerts(now, self.kakao)

    async def notes(self, type_: NotificationType = NotificationType.PARTNER_MISSED) -> list[Notification]:
        return await Notification.filter(type=type_)

    # ---- 미복용 알림 ----
    async def test_sends_missed_alert_30_minutes_after_dose(self) -> None:
        await self.log(self.items[0])
        await self.log(self.items[1], status=IntakeStatus.TAKEN)

        await self.tick()

        assert self.kakao.sent == [
            {
                "access_token": "member-at",
                "uuid": "u-partner",
                "text": "엄마a1님이 아직 저녁 약을 체크하지 않았어요. 한번 챙겨 주세요.",
                "link_url": f"{config.FRONTEND_BASE_URL}/partner",
            }
        ]
        [note] = await self.notes()
        assert (note.user_id, note.subject_user_id, note.partner_link_id) == (
            self.partner.id,
            self.member.id,
            self.link.id,
        )
        assert note.channel == NotificationChannel.KAKAO
        assert (note.log_date, note.scheduled_time) == (TODAY, DINNER_DOSE)
        assert note.sent_at == ALERT_AT
        assert note.link_path == "/partner"

    async def test_slot_label_follows_dose_time(self) -> None:
        await self.log(self.items[0], at=time(8, 0))

        await self.tick(datetime(2026, 12, 21, 8, 30, tzinfo=config.TIMEZONE))

        assert "아직 아침 약을" in self.kakao.sent[0]["text"]

    async def test_bedtime_dose_is_called_before_sleep(self) -> None:
        await self.log(self.items[0], at=time(22, 0))

        await self.tick(datetime(2026, 12, 21, 22, 30, tzinfo=config.TIMEZONE))

        assert "아직 자기 전 약을" in self.kakao.sent[0]["text"]

    async def test_not_before_wait_or_after_window(self) -> None:
        await self.log(self.items[0])

        await self.tick(ALERT_AT - timedelta(minutes=1))
        await self.tick(ALERT_AT + timedelta(minutes=11))

        assert self.kakao.sent == []
        assert await self.notes() == []

    async def test_uses_link_wait_minutes(self) -> None:
        await PartnerLink.filter(id=self.link.id).update(wait_minutes=60)
        await self.log(self.items[0])

        await self.tick()
        assert self.kakao.sent == []
        await self.tick(ALERT_AT + timedelta(minutes=30))

        assert len(self.kakao.sent) == 1

    async def test_sends_once_per_dose(self) -> None:
        await self.log(self.items[0])

        await self.tick()
        await self.tick(ALERT_AT + timedelta(minutes=1))

        assert len(self.kakao.sent) == 1

    async def test_all_taken_sends_nothing(self) -> None:
        await self.log(self.items[0], status=IntakeStatus.TAKEN)

        await self.tick()

        assert self.kakao.sent == []

    async def test_alert_after_bedtime_is_skipped(self) -> None:
        await self.log(self.items[0], at=time(22, 45))  # 알림 시각 23:15 > 취침 23:00

        await self.tick(datetime(2026, 12, 21, 23, 15, tzinfo=config.TIMEZONE))

        assert self.kakao.sent == []

    async def test_skips_when_link_not_active(self) -> None:
        await self.log(self.items[0])
        for status_ in (PartnerStatus.PAUSED, PartnerStatus.ENDED):
            await PartnerLink.filter(id=self.link.id).update(status=status_)

            await self.tick()

        assert self.kakao.sent == []

    async def test_skips_without_member_share_consent(self) -> None:
        await self.log(self.items[0])
        await UserConsent.filter(user=self.member).update(agreed=False)

        await self.tick()

        assert self.kakao.sent == []

    async def test_skips_without_partner_receive_consent(self) -> None:
        await self.log(self.items[0])
        await UserConsent.filter(user=self.partner).delete()

        await self.tick()

        assert self.kakao.sent == []

    async def test_skips_withdrawn_partner(self) -> None:
        await self.log(self.items[0])
        await User.filter(id=self.partner.id).update(status=UserStatus.WITHDRAWN)

        await self.tick()

        assert self.kakao.sent == []

    # ---- 실패 ----
    async def test_member_token_gone_pauses_link(self) -> None:
        await User.filter(id=self.member.id).update(kakao_access_token=None)
        await self.log(self.items[0])

        await self.tick()

        [note] = await self.notes()
        assert (note.sent_at, note.fail_reason) == (None, "token_expired")
        link = await PartnerLink.get(id=self.link.id)
        assert (link.status, link.paused_reason) == (PartnerStatus.PAUSED, "token_expired")

    async def test_send_401_pauses_link(self) -> None:
        self.kakao.send_error = KakaoTokenInvalidError()
        await self.log(self.items[0])

        await self.tick()

        assert (await self.notes())[0].fail_reason == "token_expired"
        assert (await PartnerLink.get(id=self.link.id)).status == PartnerStatus.PAUSED

    async def test_scope_withdrawn_pauses_link(self) -> None:
        self.kakao.send_error = KakaoScopeMissingError()
        await self.log(self.items[0])

        await self.tick()

        assert (await self.notes())[0].fail_reason == "consent_withdrawn"
        link = await PartnerLink.get(id=self.link.id)
        assert (link.status, link.paused_reason) == (PartnerStatus.PAUSED, "consent_withdrawn")

    async def test_api_error_keeps_link_active(self) -> None:
        self.kakao.send_error = KakaoApiError()
        await self.log(self.items[0])

        await self.tick()

        assert (await self.notes())[0].fail_reason == "api_error"
        assert (await PartnerLink.get(id=self.link.id)).status == PartnerStatus.ACTIVE

    # ---- 체크 알림 ----
    async def test_checked_alert_once_after_all_taken(self) -> None:
        logs = [await self.log(self.items[0]), await self.log(self.items[1])]
        await self.tick()
        for log in logs:
            await IntakeLog.filter(id=log.id).update(status=IntakeStatus.TAKEN)

        await self.tick(ALERT_AT + timedelta(minutes=20))
        await self.tick(ALERT_AT + timedelta(minutes=21))

        assert [s["text"] for s in self.kakao.sent] == [
            "엄마a1님이 아직 저녁 약을 체크하지 않았어요. 한번 챙겨 주세요.",
            "엄마a1님이 약을 체크했어요.",
        ]
        [note] = await self.notes(NotificationType.PARTNER_CHECKED)
        assert (note.log_date, note.scheduled_time, note.sent_at) == (
            TODAY,
            DINNER_DOSE,
            ALERT_AT + timedelta(minutes=20),
        )

    async def test_no_checked_alert_while_some_not_taken(self) -> None:
        logs = [await self.log(self.items[0]), await self.log(self.items[1])]
        await self.tick()
        await IntakeLog.filter(id=logs[0].id).update(status=IntakeStatus.TAKEN)
        await IntakeLog.filter(id=logs[1].id).update(status=IntakeStatus.MISSED)  # 조회 때 바뀐 지난 pending

        await self.tick(ALERT_AT + timedelta(minutes=20))

        assert len(self.kakao.sent) == 1

    async def test_no_checked_alert_when_missed_alert_failed(self) -> None:
        self.kakao.send_error = KakaoApiError()
        log = await self.log(self.items[0])
        await self.tick()
        self.kakao.send_error = None
        await IntakeLog.filter(id=log.id).update(status=IntakeStatus.TAKEN)

        await self.tick(ALERT_AT + timedelta(minutes=20))

        assert self.kakao.sent == []

    async def test_no_checked_alert_on_next_day(self) -> None:
        log = await self.log(self.items[0])
        await self.tick()
        await IntakeLog.filter(id=log.id).update(status=IntakeStatus.TAKEN)

        await self.tick(datetime(2026, 12, 22, 8, 0, tzinfo=config.TIMEZONE))  # 날짜 경계 03:00 지남

        assert len(self.kakao.sent) == 1


# ---- 워커 등록 ----
def test_worker_runs_partner_alerts_every_minute_apart_from_dose_push() -> None:
    from app import worker

    (job,) = [j for j in worker.WorkerSettings.cron_jobs if j.coroutine is worker.send_partner_alerts_job]
    assert (job.second, job.minute, job.hour) == (30, None, None)  # 웹 푸시(매분 0초)와 겹치지 않게


async def test_run_partner_alerts_swallows_errors() -> None:
    from unittest.mock import AsyncMock, patch

    from app.jobs import partner_alert

    failing = AsyncMock(side_effect=RuntimeError("token at-secret"))
    with patch.object(partner_alert, "send_partner_alerts", failing):
        await partner_alert.run_partner_alerts()  # 예외가 밖으로 나오지 않음

    failing.assert_awaited_once()
