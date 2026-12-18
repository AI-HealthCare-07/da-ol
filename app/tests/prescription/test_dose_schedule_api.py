"""PATCH /dose-schedules/{schedule_id} (명세 4-10, REQ-MED-010): 계산된 복용 시각을 회원이 직접 바꿈.

동작은 서비스 함수에 now를 넘겨 확인하고, API 테스트는 응답 모양·에러 코드만 봅니다.
처방은 create_prescription()으로 실제와 같이 만듭니다(docker compose의 db가 켜져 있어야 함).
기본 일과: 아침 08:00 · 점심 12:30 · 저녁 18:30 → 식후 30분 약은 08:30 · 13:00 · 19:00.
"""

from datetime import date, datetime, time, timedelta
from typing import Any

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import DayType, IntakeStatus, QuestionReason
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule
from app.models.users import DailyRoutine, User
from app.models.visit_questions import VisitQuestion
from app.services.dose_schedule_service import (
    DoseScheduleNotFoundError,
    DoseScheduleValidationError,
    adjust_dose_schedule,
)
from app.services.prescription_service import create_prescription

KST = config.TIMEZONE
URL = "/api/v1/dose-schedules"
START = date(2026, 11, 20)  # 금요일
REGISTERED = datetime(2026, 11, 20, 6, 0, tzinfo=KST)
MORNING = datetime(2026, 11, 20, 7, 0, tzinfo=KST)  # 아침 회차(08:30) 전
LATE_MORNING = datetime(2026, 11, 20, 10, 0, tzinfo=KST)  # 아침 회차가 지난 뒤

THREE_MEALS = [
    {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
    {"dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30},
    {"dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
]
BEDTIME = [{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}]
MEAL_UNKNOWN = [{"dose_no": 1, "meal": None, "timing": "after_meal", "offset_min": 30}]


def line(doses: list[dict[str, Any]], *, start: date = START, total_days: int = 5) -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": "조정약",
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": len(doses),
        "total_days": total_days,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": False,
            "doses": doses,
            "cycle": {"type": "daily", "start_date": start.isoformat()},
        },
    }


class DoseScheduleTestBase(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="7101", nickname="직접조정", is_profile_completed=True)
        self.other = await User.create(kakao_id="7102", nickname="다른회원", is_profile_completed=True)

    async def create(self, doses: list[dict[str, Any]], *, now: datetime = REGISTERED, **kw: Any) -> int:
        """처방을 만들고 약 id를 돌려줍니다."""
        async with in_transaction() as conn:
            created = await create_prescription(
                conn, self.user.id, {"drugs": [line(doses, **kw)]},
                source="ocr", background_tasks=BackgroundTasks(), now=now,
            )  # fmt: skip
        return created.items[0].prescription_item_id

    async def row(self, item_id: int, slot_no: int, day_type: DayType = DayType.WEEKDAY) -> DoseSchedule:
        return await DoseSchedule.get(
            dose_condition__prescription_item_id=item_id, dose_condition__slot_no=slot_no, day_type=day_type
        )

    async def logs(self, item_id: int, slot_no: int) -> list[tuple[date, time, IntakeStatus]]:
        condition = await DoseCondition.get(prescription_item_id=item_id, slot_no=slot_no)
        rows = await IntakeLog.filter(dose_condition_id=condition.id).order_by("log_date", "scheduled_time")
        return [(r.log_date, r.scheduled_time, r.status) for r in rows]

    async def adjust(self, schedule_id: int, at: time | None, *, now: datetime = MORNING, user: User | None = None):
        return await adjust_dose_schedule((user or self.user).id, schedule_id, at, now=now)


class TestAdjustDoseSchedule(DoseScheduleTestBase):
    # ---- 저장 ----------------------------------------------------------------------
    async def test_saves_adjusted_time_and_moves_logs_from_today(self):
        item_id = await self.create(THREE_MEALS)
        breakfast = await self.row(item_id, 1)

        result = await self.adjust(breakfast.id, time(8, 45))

        assert result.schedule_id == breakfast.id
        assert result.prescription_item_id == item_id
        assert result.dose_no == 1
        assert result.day_type == "weekday"
        assert result.applies_to == ["weekday", "weekend"]  # 주말 일과가 없으면 평일 행이 주말에도 쓰임
        assert (result.adjusted_time, result.dose_time) == ("08:45", "08:45")
        assert result.warning is None and result.visit_question_added is False
        assert result.applies_from == START  # 옛 시각 08:30이 아직 안 지남
        saved = await DoseSchedule.get(id=breakfast.id)
        assert saved.adjusted_time == time(8, 45) and saved.calculated_time == time(8, 30)
        assert [at for _, at, _ in await self.logs(item_id, 1)] == [time(8, 45)] * 5  # 11/20~11/24 모두

    async def test_null_removes_adjustment(self):
        item_id = await self.create(THREE_MEALS)
        breakfast = await self.row(item_id, 1)
        await self.adjust(breakfast.id, time(7, 30))  # 경고가 남는 조정

        result = await self.adjust(breakfast.id, None)

        assert (result.adjusted_time, result.dose_time, result.warning) == (None, "08:30", None)
        saved = await DoseSchedule.get(id=breakfast.id)
        assert saved.adjusted_time is None and saved.adjust_warning is None
        assert [at for _, at, _ in await self.logs(item_id, 1)] == [time(8, 30)] * 5

    async def test_old_time_passed_applies_from_tomorrow(self):
        """옛 시각(08:30)이 지난 뒤 바꾸면 오늘 칸은 그대로, 내일부터 새 시각(12/7 결정)."""
        item_id = await self.create(THREE_MEALS)
        breakfast = await self.row(item_id, 1)

        result = await self.adjust(breakfast.id, time(9, 0), now=LATE_MORNING)

        assert result.applies_from == START + timedelta(days=1)
        logs = await self.logs(item_id, 1)
        assert logs[0][:2] == (START, time(8, 30))
        assert [at for _, at, _ in logs[1:]] == [time(9, 0)] * 4

    async def test_swap_keeps_todays_slot_when_new_time_is_taken_today(self):
        """시각 맞바꾸기(#310 설아 리뷰 1): 새 시각이 오늘 남은 다른 회차 칸과 같으면 오늘은 옛 시각 그대로, 내일부터."""
        item_id = await self.create(THREE_MEALS)
        breakfast, lunch = await self.row(item_id, 1), await self.row(item_id, 2)
        await self.adjust(breakfast.id, time(20, 0), now=LATE_MORNING)  # 지난 아침 08:30 칸은 오늘 그대로

        result = await self.adjust(lunch.id, time(8, 30), now=LATE_MORNING)  # 오늘 08:30은 아침 칸이 차지

        assert result.applies_from == START + timedelta(days=1)  # 응답도 실제 기록과 같이 내일(#310 설아 리뷰 2)
        lunch_logs = await self.logs(item_id, 2)
        assert (START, time(13, 0), IntakeStatus.PENDING) in lunch_logs  # 오늘 점심 칸이 사라지지 않음
        assert [at for d, at, _ in lunch_logs if d > START] == [time(8, 30)] * 4  # 내일부터 새 시각
        today = await IntakeLog.filter(prescription_item_id=item_id, log_date=START).count()
        assert today == 3  # 오늘 회차 수 유지

    async def test_last_day_after_old_time_applies_from_is_null(self):
        # 마지막 날 10:00에 아침(08:30, 지남)을 바꾸면 새 시각이 쓰이는 날이 없음(#310 설아 리뷰 2)
        item_id = await self.create(THREE_MEALS, total_days=1)
        breakfast = await self.row(item_id, 1)

        result = await self.adjust(breakfast.id, time(9, 0), now=LATE_MORNING)

        assert result.applies_from is None

    async def test_not_started_yet_applies_from_first_log_day(self):
        # 3일 뒤 시작하는 처방: 새 시각의 첫 기록 날짜(#310 설아 리뷰 2)
        item_id = await self.create(THREE_MEALS, start=START + timedelta(days=3))
        breakfast = await self.row(item_id, 1)

        result = await self.adjust(breakfast.id, time(9, 0), now=LATE_MORNING)

        assert result.applies_from == START + timedelta(days=3)
        assert (await self.logs(item_id, 1))[0][:2] == (START + timedelta(days=3), time(9, 0))

    async def test_taken_log_is_kept(self):
        item_id = await self.create(THREE_MEALS)
        breakfast = await self.row(item_id, 1)
        condition = await DoseCondition.get(prescription_item_id=item_id, slot_no=1)
        await IntakeLog.filter(dose_condition_id=condition.id, log_date=START).update(
            status=IntakeStatus.TAKEN, taken_at=MORNING
        )

        result = await self.adjust(breakfast.id, time(8, 45))

        logs = await self.logs(item_id, 1)
        assert logs[0] == (START, time(8, 30), IntakeStatus.TAKEN)  # 먹은 칸은 그대로, 오늘 칸을 하나 더 만들지 않음
        assert [at for _, at, _ in logs[1:]] == [time(8, 45)] * 4
        assert result.applies_from == START + timedelta(days=1)

    async def test_weekend_routine_applies_to_its_row_only(self):
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKEND, wake_time=time(8, 0), breakfast_time=time(9, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        item_id = await self.create(THREE_MEALS)
        weekday_breakfast = await self.row(item_id, 1, DayType.WEEKDAY)

        result = await self.adjust(weekday_breakfast.id, time(8, 45))

        assert result.applies_to == ["weekday"]
        by_date = {d: at for d, at, _ in await self.logs(item_id, 1)}
        assert by_date[date(2026, 11, 20)] == time(8, 45)  # 금
        assert by_date[date(2026, 11, 21)] == time(9, 30)  # 토: 주말 행 그대로
        assert by_date[date(2026, 11, 23)] == time(8, 45)  # 월

    # ---- 경고·진료 준비 질문 ---------------------------------------------------------
    async def test_warning_adds_time_adjusted_question(self):
        item_id = await self.create(THREE_MEALS)
        breakfast = await self.row(item_id, 1)

        result = await self.adjust(breakfast.id, time(7, 30))  # 식후 약을 아침 08:00 전으로

        assert result.warning == "after_meal_moved_before" and result.visit_question_added is True
        assert (await DoseSchedule.get(id=breakfast.id)).adjust_warning == "after_meal_moved_before"
        question = await VisitQuestion.get(prescription_item_id=item_id, reason=QuestionReason.TIME_ADJUSTED)
        assert question.resolved_at is None

    async def test_order_changed_warning(self):
        item_id = await self.create(THREE_MEALS)
        lunch = await self.row(item_id, 2)

        result = await self.adjust(lunch.id, time(20, 0))  # 저녁 19:00보다 늦음

        assert result.warning == "order_changed"

    async def test_warning_gone_resolves_question(self):
        item_id = await self.create(THREE_MEALS)
        breakfast = await self.row(item_id, 1)
        await self.adjust(breakfast.id, time(7, 30))

        result = await self.adjust(breakfast.id, time(8, 45))

        assert result.warning is None and result.visit_question_added is False
        question = await VisitQuestion.get(prescription_item_id=item_id, reason=QuestionReason.TIME_ADJUSTED)
        assert question.resolved_at is not None

    async def test_question_stays_while_other_dose_has_warning(self):
        item_id = await self.create(THREE_MEALS)
        breakfast, lunch = await self.row(item_id, 1), await self.row(item_id, 2)
        await self.adjust(breakfast.id, time(7, 30))
        await self.adjust(lunch.id, time(12, 0))  # 점심 식후를 12:30 전으로

        await self.adjust(breakfast.id, None)

        question = await VisitQuestion.get(prescription_item_id=item_id, reason=QuestionReason.TIME_ADJUSTED)
        assert question.resolved_at is None  # 점심 회차 경고가 남음

    # ---- 에러 ----------------------------------------------------------------------
    async def test_other_users_schedule_is_not_found(self):
        item_id = await self.create(THREE_MEALS)
        breakfast = await self.row(item_id, 1)

        with self.assertRaises(DoseScheduleNotFoundError):
            await self.adjust(breakfast.id, time(8, 45), user=self.other)

    async def test_same_time_as_other_dose_is_422_and_nothing_changes(self):
        item_id = await self.create(THREE_MEALS)
        breakfast = await self.row(item_id, 1)

        with self.assertRaises(DoseScheduleValidationError) as ctx:
            await self.adjust(breakfast.id, time(13, 0))  # 점심 회차 시각

        assert ctx.exception.fields == {"adjusted_time": "다른 회차와 같은 시각이에요"}
        assert (await DoseSchedule.get(id=breakfast.id)).adjusted_time is None

    async def test_needs_check_row_is_422(self):
        item_id = await self.create(MEAL_UNKNOWN)
        row = await self.row(item_id, 1)

        with self.assertRaises(DoseScheduleValidationError) as ctx:
            await self.adjust(row.id, time(8, 45))

        assert ctx.exception.fields == {"adjusted_time": "복용 조건을 먼저 골라 주세요"}

    async def test_ended_drug_is_422(self):
        item_id = await self.create(THREE_MEALS, total_days=1)  # 11/20 하루
        breakfast = await self.row(item_id, 1)

        with self.assertRaises(DoseScheduleValidationError) as ctx:
            await self.adjust(breakfast.id, time(8, 45), now=datetime(2026, 11, 22, 10, 0, tzinfo=KST))

        assert ctx.exception.fields == {"adjusted_time": "복용이 끝난 약이에요"}


class TestAfterMidnightBedtime(DoseScheduleTestBase):
    """01:00에 자는 회원: 취침 전 회차(01:00)는 그날(log_date) 마지막 칸. 적용 날짜·꽃 판정을 일과 기준으로(#304 리뷰 1~3 반영)"""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(9, 0), breakfast_time=time(10, 0),
            lunch_time=time(13, 0), dinner_time=time(19, 0), sleep_time=time(1, 0),
        )  # fmt: skip
        self.item_id = await self.create(BEDTIME)
        self.bedtime = await self.row(self.item_id, 1)

    async def test_before_midnight_applies_from_today(self):
        # 11/20 23:00: 오늘(11/20) 01:00 칸은 실제로 11/21 01:00이라 아직 안 지남
        result = await self.adjust(self.bedtime.id, time(1, 30), now=datetime(2026, 11, 20, 23, 0, tzinfo=KST))

        assert result.applies_from == START
        assert (START, time(1, 30), IntakeStatus.PENDING) in await self.logs(self.item_id, 1)

    async def test_after_midnight_is_still_yesterday(self):
        # 11/21 00:30은 일과로 아직 11/20. 11/20 칸(01:00)이 아직 안 지나 11/20부터 적용
        result = await self.adjust(self.bedtime.id, time(1, 30), now=datetime(2026, 11, 21, 0, 30, tzinfo=KST))

        assert result.applies_from == START
        assert [(d, at) for d, at, _ in await self.logs(self.item_id, 1)][0] == (START, time(1, 30))

    async def test_flower_of_routine_today_is_judged(self):
        # 11/20 꽃이 피어 있어도 11/20 칸이 아직 pending이면 다시 판정해 지움(달력 날짜 11/21이 아니라)
        await DailyFlower.create(user=self.user, log_date=START)

        await self.adjust(self.bedtime.id, time(1, 30), now=datetime(2026, 11, 21, 0, 30, tzinfo=KST))

        assert not await DailyFlower.filter(user_id=self.user.id, log_date=START).exists()


class TestPatchDoseScheduleApi(DoseScheduleTestBase):
    async def patch(self, schedule_id: int, body: Any, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.patch(f"{URL}/{schedule_id}", json=body, headers={"Authorization": f"Bearer {token}"})

    async def create_today(self) -> int:
        """실제 오늘 기준으로 복용 중인 약(API는 지금 시각을 씀)."""
        now = datetime.now(tz=KST)
        return await self.create(THREE_MEALS, start=now.date() - timedelta(days=1), total_days=10, now=now)

    async def test_200_response_shape(self):
        item_id = await self.create_today()
        breakfast = await self.row(item_id, 1)

        response = await self.patch(breakfast.id, {"adjusted_time": "08:45"})

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert set(data) == {
            "schedule_id", "prescription_item_id", "dose_no", "day_type", "applies_to",
            "adjusted_time", "dose_time", "warning", "applies_from", "visit_question_added",
        }  # fmt: skip
        assert (data["adjusted_time"], data["dose_time"], data["warning"]) == ("08:45", "08:45", None)

    async def test_404_other_user_and_missing(self):
        item_id = await self.create_today()
        breakfast = await self.row(item_id, 1)

        assert (await self.patch(breakfast.id, {"adjusted_time": "08:45"}, user=self.other)).status_code == 404
        missing = await self.patch(999999, {"adjusted_time": "08:45"})
        assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"

    async def test_422_bad_time_and_missing_field(self):
        item_id = await self.create_today()
        breakfast = await self.row(item_id, 1)

        bad = await self.patch(breakfast.id, {"adjusted_time": "25:00"})
        missing = await self.patch(breakfast.id, {})

        assert bad.status_code == 422 and "adjusted_time" in bad.json()["fields"]
        assert missing.status_code == 422 and "adjusted_time" in missing.json()["fields"]

    async def test_422_time_must_be_hh_mm(self):
        """생활 일과와 같은 "HH:MM"만 받음. 초·시간대·한 자리 시는 422이고 아무것도 안 바뀜(#310 재경 리뷰 3)."""
        item_id = await self.create_today()
        breakfast = await self.row(item_id, 1)

        for value in ("08:45:30", "08:45:00Z", "08:45+09:00", "8:45"):
            response = await self.patch(breakfast.id, {"adjusted_time": value})
            assert response.status_code == 422, value
            assert response.json()["fields"] == {"adjusted_time": "시각은 07:00처럼 입력해 주세요"}, value
        assert (await DoseSchedule.get(id=breakfast.id)).adjusted_time is None

    async def test_422_same_time_fields(self):
        item_id = await self.create_today()
        breakfast = await self.row(item_id, 1)

        response = await self.patch(breakfast.id, {"adjusted_time": "13:00"})

        assert response.status_code == 422
        assert response.json()["fields"] == {"adjusted_time": "다른 회차와 같은 시각이에요"}
