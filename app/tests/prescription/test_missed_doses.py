"""약 상세·내 약 목록의 시각 수정 칸과 놓친 약 수 (명세 5장, REQ-MED-010).

- doses[].schedule_id·is_adjusted: dose_time과 같은 시간표 행
- missed_doses: 끝난 약(종료일 < 오늘)에서 체크하지 않은 기록(pending·missed) 수. 안 끝난 약·필요시 약은 0

공용 테스트 처방 기간: Case 01 11/20~12/19, Case 06 11/24~11/30(타이레놀은 필요시, 11/26까지).
"""

from datetime import date, time

from tortoise.contrib.test import TestCase

from app.models.enums import DayType, IntakeStatus, ScheduleStatus
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseSchedule, PrescriptionItem
from app.models.users import User
from app.services.prescription_query import (
    get_prescription_detail,
    get_prescription_item_detail,
    list_prescriptions,
)
from app.tests.prescription.test_confirmed_prescription import create_seed_prescription

AFTER_CASE06 = date(2026, 12, 2)  # Case 06은 끝났고 Case 01은 복용 중


class TestMissedDoses(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="7101", nickname="놓친약a1b2", is_profile_completed=True)
        self.case01 = await create_seed_prescription(self.user, 1)
        self.case06 = await create_seed_prescription(self.user, 6)
        self.celebrex, self.tylenol = await PrescriptionItem.filter(prescription=self.case06).order_by("id")
        self.case01_item = await PrescriptionItem.filter(prescription=self.case01).order_by("id").first()

    async def log(self, item: PrescriptionItem, day: int, status: IntakeStatus, at: str = "08:30") -> None:
        await IntakeLog.create(
            user=self.user,
            prescription_item=item,
            log_date=date(2026, 11, day),
            scheduled_time=time.fromisoformat(at),
            dose_text="1정",
            status=status,
        )

    async def test_ended_drug_counts_untaken_logs(self):
        """끝난 약: missed와 아직 missed로 안 바뀐 지난 pending을 같이 세고, taken은 세지 않음."""
        await self.log(self.celebrex, 24, IntakeStatus.TAKEN)
        await self.log(self.celebrex, 25, IntakeStatus.MISSED)
        await self.log(self.celebrex, 30, IntakeStatus.PENDING)

        detail = await get_prescription_item_detail(self.celebrex.id, user_id=self.user.id, today=AFTER_CASE06)

        assert detail.missed_doses == 2

    async def test_not_ended_drug_is_zero(self):
        """아직 복용 중인 약은 지난 날 놓친 기록이 있어도 0 (끝난 뒤에만 남은 약 안내)."""
        await self.log(self.case01_item, 21, IntakeStatus.MISSED)

        detail = await get_prescription_item_detail(self.case01_item.id, user_id=self.user.id, today=AFTER_CASE06)

        assert detail.missed_doses == 0

    async def test_last_day_is_not_ended(self):
        """종료일 당일은 아직 복용 중이라 0."""
        await self.log(self.celebrex, 25, IntakeStatus.MISSED)

        detail = await get_prescription_item_detail(self.celebrex.id, user_id=self.user.id, today=date(2026, 11, 30))

        assert detail.missed_doses == 0

    async def test_as_needed_drug_is_zero(self):
        """필요시 약은 예정 회차가 없어 안내에서 빠짐."""
        await IntakeLog.create(
            user=self.user,
            prescription_item=self.tylenol,
            log_date=date(2026, 11, 25),
            scheduled_time=None,
            dose_text="1정",
            is_as_needed=True,
            status=IntakeStatus.PENDING,
        )

        detail = await get_prescription_item_detail(self.tylenol.id, user_id=self.user.id, today=AFTER_CASE06)

        assert detail.missed_doses == 0

    async def test_list_cards_have_same_count(self):
        await self.log(self.celebrex, 25, IntakeStatus.MISSED)
        await self.log(self.celebrex, 26, IntakeStatus.MISSED, at="20:30")

        ended = await list_prescriptions(self.user.id, tab="ended", today=AFTER_CASE06)
        active = await list_prescriptions(self.user.id, tab="active", today=AFTER_CASE06)

        assert [i.missed_doses for i in ended.items[0].items] == [2, 0]
        assert all(i.missed_doses == 0 for p in active.items for i in p.items)

    async def test_prescription_detail_has_same_count(self):
        await self.log(self.celebrex, 25, IntakeStatus.MISSED)

        detail = await get_prescription_detail(self.case06.id, user_id=self.user.id, today=AFTER_CASE06)

        assert [i.missed_doses for i in detail.items] == [1, 0]


class TestDoseScheduleFields(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="7102", nickname="시각수정a1b2", is_profile_completed=True)
        self.case01 = await create_seed_prescription(self.user, 1)
        self.item = await PrescriptionItem.filter(prescription=self.case01).order_by("id").first()

    async def test_schedule_id_and_is_adjusted(self):
        schedule = await DoseSchedule.filter(dose_condition__prescription_item=self.item).first()
        schedule.adjusted_time = time(7, 50)
        await schedule.save()

        detail = await get_prescription_item_detail(self.item.id, user_id=self.user.id, today=date(2026, 12, 2))

        dose = detail.doses[0]
        assert dose.schedule_id == schedule.id
        assert dose.is_adjusted is True
        assert dose.dose_time == "07:50"

    async def test_not_adjusted(self):
        detail = await get_prescription_item_detail(self.item.id, user_id=self.user.id, today=date(2026, 12, 2))

        assert all(d.schedule_id is not None and d.is_adjusted is False for d in detail.doses)

    async def test_schedules_lists_weekday_and_weekend_rows(self):
        """주말 행이 있으면 평일에 열어도 두 행을 모두 내려줌(C-2에서 둘 다 고침, #341 리뷰 질문 1)."""
        weekday = await DoseSchedule.filter(dose_condition__prescription_item=self.item).first()
        weekend = await DoseSchedule.create(
            dose_condition_id=weekday.dose_condition_id,  # type: ignore[attr-defined]
            day_type=DayType.WEEKEND,
            calculated_time=time(9, 30),
            adjusted_time=time(10, 0),
            status=ScheduleStatus.OK,
        )

        detail = await get_prescription_item_detail(self.item.id, user_id=self.user.id, today=date(2026, 12, 2))

        dose = detail.doses[0]
        assert [(s.schedule_id, s.day_type, s.dose_time, s.is_adjusted) for s in dose.schedules] == [
            (weekday.id, "weekday", "08:30", False),
            (weekend.id, "weekend", "10:00", True),
        ]
        assert dose.schedule_id == weekday.id  # 오늘(평일) 쓰는 행은 그대로

    async def test_schedules_needs_check_row_has_no_time(self):
        weekday = await DoseSchedule.filter(dose_condition__prescription_item=self.item).first()
        weekday.status = ScheduleStatus.NEEDS_CHECK
        await weekday.save()

        detail = await get_prescription_item_detail(self.item.id, user_id=self.user.id, today=date(2026, 12, 2))

        assert [(s.day_type, s.dose_time) for s in detail.doses[0].schedules] == [("weekday", None)]
