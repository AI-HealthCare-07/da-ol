import asyncio
from datetime import datetime, timedelta

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase, TruncationTestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.models.enums import DoseConditionType, MealType, ParsedBy, TimeBasis
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, PrescriptionItem
from app.models.users import User
from app.services import intake_service
from app.services.prescription_service import create_prescription, recalculate_schedule
from app.tests.clock import default_routine_today


class _SlowBulkCreate:
    """기록을 넣기 직전에 잠깐 멈춰, 두 요청이 반드시 겹치게 만든다(교착 재현용)."""

    def __enter__(self):
        self._orig = IntakeLog.bulk_create

        async def slow(*args, **kwargs):
            await asyncio.sleep(0.5)
            return await self._orig(*args, **kwargs)

        IntakeLog.bulk_create = slow  # type: ignore[method-assign]
        return self

    def __exit__(self, *exc):
        IntakeLog.bulk_create = self._orig  # type: ignore[method-assign]


def _drug_payload(
    *,
    start_date: str,
    timing: str | None = "after_meal",
    meal: str | None = "breakfast",
    offset_min: int | None = 30,
) -> dict:
    return {
        "drug_id": None,
        "drug_name": "다올정",
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": 1,
        "total_days": 3,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": False,
            "doses": [{"dose_no": 1, "meal": meal, "timing": timing, "offset_min": offset_min}],
            "cycle": {"type": "daily", "start_date": start_date},
        },
    }


class TestJudgeFlowerHooks(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4291", nickname="꽃연결")
        self.today = default_routine_today()
        self.seven_am = datetime.combine(self.today, datetime.min.time(), tzinfo=config.TIMEZONE).replace(hour=7)
        self.nine_am = self.seven_am.replace(hour=9)

    async def _bloom_today(self) -> PrescriptionItem:
        """아침(08:30) 1회 처방을 만들고 복용 체크해 오늘 꽃을 피운다."""
        async with in_transaction() as conn:
            created = await create_prescription(
                conn,
                self.user.id,
                {"drugs": [_drug_payload(start_date=self.today.isoformat())]},
                source="ocr",
                background_tasks=BackgroundTasks(),
                now=self.seven_am,
            )
            log = await IntakeLog.filter(user_id=self.user.id, log_date=self.today).get()
            await intake_service.update_intake(conn, self.user.id, log.id, "taken", now=self.nine_am)
        assert await DailyFlower.filter(user_id=self.user.id, log_date=self.today).exists()
        return await PrescriptionItem.get(prescription_id=created.prescription_id)

    async def test_recalculate_schedule_removes_flower_when_new_today_pending_added(self) -> None:
        """오늘 꽃이 핀 상태에서 조건 추가로 오늘 새 pending 칸이 생기면 꽃이 지워진다."""
        item = await self._bloom_today()
        await DoseCondition.create(
            prescription_item_id=item.id,
            slot_no=2,
            condition_type=DoseConditionType.BEDTIME,
            time_basis=TimeBasis.PRESCRIPTION,
            parsed_by=ParsedBy.USER,
            user_confirmed=True,
        )
        async with in_transaction() as conn:
            await recalculate_schedule(conn, item.id, now=self.nine_am)

        assert not await DailyFlower.filter(user_id=self.user.id, log_date=self.today).exists()

    async def test_create_prescription_removes_flower_only_when_today_logs_created(self) -> None:
        """내일 시작 처방은 꽃을 유지하고, 오늘 시작 처방이 생기면 꽃이 지워진다."""
        await self._bloom_today()
        tomorrow = (self.today + timedelta(days=1)).isoformat()

        async with in_transaction() as conn:
            await create_prescription(
                conn,
                self.user.id,
                {"drugs": [_drug_payload(start_date=tomorrow)]},
                source="ocr",
                background_tasks=BackgroundTasks(),
                now=self.nine_am,
            )
        assert await DailyFlower.filter(user_id=self.user.id, log_date=self.today).exists()

        async with in_transaction() as conn:
            await create_prescription(
                conn,
                self.user.id,
                {
                    "drugs": [
                        _drug_payload(start_date=self.today.isoformat(), timing="bedtime", meal=None, offset_min=None)
                    ]
                },
                source="ocr",
                background_tasks=BackgroundTasks(),
                now=self.nine_am,
            )
        assert not await DailyFlower.filter(user_id=self.user.id, log_date=self.today).exists()


class TestPrescriptionConcurrency(TruncationTestCase):
    async def test_recalculate_and_update_intake_at_once_no_deadlock(self) -> None:
        """조건 재계산과 복용 체크를 동시에 실행해도 교착 없이 끝난다."""
        user = await User.create(kakao_id="4298", nickname="재계산동시")
        today = default_routine_today()
        nine_am = datetime.combine(today, datetime.min.time(), tzinfo=config.TIMEZONE).replace(hour=9)
        eight_pm = nine_am.replace(hour=20)

        async with in_transaction() as conn:
            created = await create_prescription(
                conn,
                user.id,
                {"drugs": [_drug_payload(start_date=today.isoformat(), timing="bedtime", meal=None, offset_min=None)]},
                source="ocr",
                background_tasks=BackgroundTasks(),
                now=nine_am,
            )
        item = await PrescriptionItem.get(prescription_id=created.prescription_id)
        log = await IntakeLog.filter(user_id=user.id, log_date=today).get()
        await DoseCondition.filter(prescription_item_id=item.id).update(
            condition_type=DoseConditionType.AFTER_MEAL,
            meal=MealType.DINNER,
            offset_minutes=30,
        )

        async def run_recalc():
            async with in_transaction() as conn:
                await recalculate_schedule(conn, item.id, now=eight_pm)

        async def run_check():
            await asyncio.sleep(0.1)
            async with in_transaction() as conn:
                await intake_service.update_intake(conn, user.id, log.id, "taken", now=eight_pm)

        with _SlowBulkCreate():
            results = await asyncio.gather(run_recalc(), run_check(), return_exceptions=True)
        for res in results:
            assert res is None or isinstance(res, intake_service.IntakeNotFoundError)

    async def test_two_saves_at_once_no_deadlock(self) -> None:
        """같은 회원이 처방을 동시에 두 번 저장해도 교착 없이 둘 다 저장된다(회원 행을 맨 앞에서 잠금)."""
        user = await User.create(kakao_id="4299", nickname="동시저장")
        today = default_routine_today()
        line = _drug_payload(start_date=today.isoformat(), timing="bedtime", meal=None, offset_min=None)
        now = datetime.combine(today, datetime.min.time(), tzinfo=config.TIMEZONE) + timedelta(hours=9)

        async def save():
            async with in_transaction() as conn:
                await create_prescription(
                    conn,
                    user.id,
                    {"drugs": [line]},
                    source="ocr",
                    background_tasks=BackgroundTasks(),
                    now=now,
                )

        with _SlowBulkCreate():
            results = await asyncio.gather(save(), save(), return_exceptions=True)
        assert results == [None, None]
