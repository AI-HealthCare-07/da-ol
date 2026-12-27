"""웹 푸시 발송 작업 send_dose_pushes() 중 '어느 회차에 보낼지 고르기' (명세 7-G, REQ-NOTI-002). 테스트 DB를 사용합니다."""

from datetime import date, datetime, time, timedelta

from tortoise.contrib.test import TestCase

from app.core import config
from app.jobs.dose_push import DueDose, find_due_doses
from app.models.enums import CycleType, DayType, IntakeStatus, PrescriptionSource, UserStatus
from app.models.intake import IntakeLog
from app.models.notifications import PushSubscription
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import DailyRoutine, User

TODAY = date(2026, 12, 21)  # 월요일. 일과가 없으면 기본 일과(기상 07:00, 취침 23:00, 날짜 경계 03:00)
NOW = datetime(2026, 12, 21, 19, 35, tzinfo=config.TIMEZONE)


class PickDueDosesTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="9201", nickname="발송회원a1", is_profile_completed=True)
        await PushSubscription.create(
            user=self.user, endpoint="https://fcm.googleapis.com/fcm/send/pick", p256dh="p", auth="a"
        )
        rx = await Prescription.create(user=self.user, source=PrescriptionSource.MANUAL)
        self.items = [
            await PrescriptionItem.create(
                prescription=rx,
                drug_name_raw=f"약{i}",
                dose_text="1정",
                cycle_type=CycleType.DAILY,
                start_date=TODAY,
                total_days=7,
            )
            for i in range(3)
        ]

    async def log(
        self,
        item: PrescriptionItem,
        at: time | None,
        *,
        log_date: date = TODAY,
        status: IntakeStatus = IntakeStatus.PENDING,
    ) -> IntakeLog:
        return await IntakeLog.create(
            user=self.user, prescription_item=item, log_date=log_date, scheduled_time=at, dose_text="1정", status=status
        )

    async def late_routine(self) -> None:
        """취침 01:00(자정 넘김) 일과. 날짜 경계는 04:30"""
        await DailyRoutine.create(
            user=self.user,
            day_type=DayType.WEEKDAY,
            wake_time=time(8, 0),
            breakfast_time=time(9, 0),
            lunch_time=time(13, 0),
            dinner_time=time(19, 0),
            sleep_time=time(1, 0),
        )

    async def test_picks_dose_within_last_10_minutes_with_pending_count(self) -> None:
        await self.log(self.items[0], time(19, 30))
        await self.log(self.items[1], time(19, 30))
        await self.log(self.items[2], time(19, 30), status=IntakeStatus.TAKEN)  # 이미 먹은 약은 개수에서 뺌

        due = await find_due_doses(NOW)

        assert due == [DueDose(user_id=self.user.id, log_date=TODAY, scheduled_time=time(19, 30), pending_count=2)]

    async def test_skips_withdrawn_user_but_keeps_active_user(self) -> None:
        # 탈퇴(30일 유예) 회원은 처방과 구독이 남아 있어도 알림을 받지 않음 (#331 리뷰)
        await self.log(self.items[0], time(19, 30))
        gone = await User.create(
            kakao_id="9202", nickname="탈퇴회원b1", is_profile_completed=True, status=UserStatus.WITHDRAWN
        )
        await PushSubscription.create(
            user=gone, endpoint="https://fcm.googleapis.com/fcm/send/gone-user", p256dh="p", auth="a"
        )
        rx = await Prescription.create(user=gone, source=PrescriptionSource.MANUAL)
        item = await PrescriptionItem.create(
            prescription=rx,
            drug_name_raw="탈퇴약",
            dose_text="1정",
            cycle_type=CycleType.DAILY,
            start_date=TODAY,
            total_days=7,
        )
        await IntakeLog.create(
            user=gone, prescription_item=item, log_date=TODAY, scheduled_time=time(19, 30), dose_text="1정"
        )

        due = await find_due_doses(NOW)

        assert [d.user_id for d in due] == [self.user.id]

    async def test_skips_dose_outside_window(self) -> None:
        await self.log(self.items[0], time(19, 24))  # 11분 전: 워커가 오래 멈췄던 회차는 보내지 않음
        await self.log(self.items[1], time(19, 36))  # 아직 안 됨

        assert await find_due_doses(NOW) == []

    async def test_window_edges_are_inclusive(self) -> None:
        await self.log(self.items[0], time(19, 25))  # 정확히 10분 전
        await self.log(self.items[1], time(19, 35))  # 지금

        due = await find_due_doses(NOW)

        assert [d.scheduled_time for d in due] == [time(19, 25), time(19, 35)]

    async def test_skips_when_all_checked_or_as_needed(self) -> None:
        await self.log(self.items[0], time(19, 30), status=IntakeStatus.TAKEN)
        await self.log(self.items[1], None)  # 필요시 약 기록은 scheduled_time이 NULL (MED-008)

        assert await find_due_doses(NOW) == []

    async def test_only_current_routine_day(self) -> None:
        # 어제 날짜 기록은 시각이 맞아도 오늘 회차가 아님
        await self.log(self.items[0], time(19, 30), log_date=TODAY - timedelta(days=1))

        assert await find_due_doses(NOW) == []

    async def test_after_midnight_dose_belongs_to_previous_log_date(self) -> None:
        # 새벽 0시 30분은 아직 어제 log_date(경계 전). 취침 01:00 일과라 취침 전 회차
        await self.late_routine()
        await self.log(self.items[0], time(0, 30), log_date=TODAY)
        now = datetime(2026, 12, 22, 0, 35, tzinfo=config.TIMEZONE)

        due = await find_due_doses(now)

        assert [(d.log_date, d.scheduled_time) for d in due] == [(TODAY, time(0, 30))]

    async def test_skips_dose_whose_day_just_ended_at_boundary(self) -> None:
        # 경계(03:00)가 지나 오늘이 12/22로 바뀐 직후에는, 시각이 10분 안이어도 12/21 회차(02:55)는 보내지 않음
        await self.log(self.items[0], time(2, 55), log_date=TODAY)
        now = datetime(2026, 12, 22, 3, 2, tzinfo=config.TIMEZONE)

        assert await find_due_doses(now) == []

    async def test_skips_user_without_subscription(self) -> None:
        await PushSubscription.filter(user_id=self.user.id).delete()
        await self.log(self.items[0], time(19, 30))

        assert await find_due_doses(NOW) == []

    async def test_skips_dose_after_bedtime_but_keeps_bedtime_dose_itself(self) -> None:
        # 기본 일과 취침 23:00. 취침 전 약은 취침 시각 그대로 잡히므로 23:00은 보내고, 그 뒤는 뺌
        await self.log(self.items[0], time(23, 0))
        await self.log(self.items[1], time(23, 30))

        at_bedtime = await find_due_doses(datetime(2026, 12, 21, 23, 5, tzinfo=config.TIMEZONE))
        after_bedtime = await find_due_doses(datetime(2026, 12, 21, 23, 35, tzinfo=config.TIMEZONE))

        assert [d.scheduled_time for d in at_bedtime] == [time(23, 0)]
        assert after_bedtime == []

    async def test_bedtime_after_midnight(self) -> None:
        # 취침 01:00(자정 넘김): 00:30 회차는 취침 전이라 보내고, 01:30 회차는 취침 뒤라 뺌
        await self.late_routine()
        await self.log(self.items[0], time(0, 30))
        await self.log(self.items[1], time(1, 30))

        before = await find_due_doses(datetime(2026, 12, 22, 0, 35, tzinfo=config.TIMEZONE))
        after = await find_due_doses(datetime(2026, 12, 22, 1, 35, tzinfo=config.TIMEZONE))

        assert [d.scheduled_time for d in before] == [time(0, 30)]
        assert after == []
