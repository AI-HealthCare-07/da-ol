"""PATCH /dose-conditions/{condition_id} (명세 6장): '복용 조건 확인 필요' 회차를 회원이 고름.

처방은 create_prescription()으로 실제와 같이 만듭니다(docker compose의 db가 켜져 있어야 함).
"""

from datetime import date, datetime, time
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.dtos.dose_condition import DoseConditionUpdateRequest
from app.main import app
from app.models.enums import DayType, DoseConditionType, IntakeStatus, MealType, ParsedBy
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, PrescriptionItem
from app.models.users import DailyRoutine, User
from app.services.dose_condition_service import DoseConditionValidationError, update_dose_condition
from app.services.prescription_service import PrescriptionValidationError, create_prescription

KST = config.TIMEZONE
URL = "/api/v1/dose-conditions"
REGISTERED = datetime(2026, 11, 20, 7, 0, tzinfo=KST)
START = date(2026, 11, 20)

BEDTIME = {"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}
TIMING_UNKNOWN = {"dose_no": 1, "meal": None, "timing": None, "offset_min": None}


def meal_unknown(dose_no: int) -> dict[str, Any]:
    return {"dose_no": dose_no, "meal": None, "timing": "after_meal", "offset_min": 30}


def line(name: str, doses: list[dict[str, Any]], *, as_needed: bool = False) -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": name,
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": len(doses) or 3,
        "total_days": 3,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": as_needed,
            "doses": doses,
            "cycle": {"type": "daily", "start_date": START.isoformat()},
        },
    }


class DoseConditionTestBase(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="6101", nickname="조건고르기", is_profile_completed=True)
        self.other = await User.create(kakao_id="6102", nickname="다른회원", is_profile_completed=True)

    async def create(self, drugs: list[dict[str, Any]], user: User | None = None) -> list[PrescriptionItem]:
        async with in_transaction() as conn:
            created = await create_prescription(
                conn, (user or self.user).id, {"drugs": drugs},
                source="ocr", background_tasks=BackgroundTasks(), now=REGISTERED,
            )  # fmt: skip
        return [await PrescriptionItem.get(id=i.prescription_item_id) for i in created.items]

    async def conditions(self, item: PrescriptionItem) -> list[DoseCondition]:
        return await DoseCondition.filter(prescription_item_id=item.id).order_by("slot_no")


class TestPatchDoseConditionApi(DoseConditionTestBase):
    async def patch(self, condition_id: int, body: Any, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.patch(f"{URL}/{condition_id}", json=body, headers={"Authorization": f"Bearer {token}"})

    # ---- 고르기 ----------------------------------------------------------------------
    async def test_home_picks_meal_only(self):
        """홈(meal_unknown): 끼니만 보내면 저장된 식후 30분과 합쳐 확인이 끝남."""
        [item] = await self.create([line("두번약", [meal_unknown(1), meal_unknown(2)])])
        first, second = await self.conditions(item)

        response = await self.patch(first.id, {"meal": "breakfast"})

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {
            "condition_id": first.id,
            "prescription_item_id": item.id,
            "dose_no": 1,
            "meal": "breakfast",
            "timing": "after_meal",
            "offset_min": 30,
            "parsed_by": "user",
            "needs_confirm": False,
            "dose_time": "08:30",
            "remaining_to_confirm": 1,  # 2회차가 아직 남음
            "reason": None,
        }
        saved = await DoseCondition.get(id=first.id)
        assert saved.meal == MealType.BREAKFAST and saved.parsed_by == ParsedBy.USER and saved.user_confirmed

    async def test_b2_picks_all(self):
        [item] = await self.create([line("모름약", [TIMING_UNKNOWN])])
        [condition] = await self.conditions(item)

        data = (await self.patch(condition.id, {"meal": "dinner", "timing": "before_meal", "offset_min": 30})).json()

        assert data["needs_confirm"] is False and data["dose_time"] == "18:00"  # 저녁 18:30 - 30분
        assert data["remaining_to_confirm"] == 0
        saved = await DoseCondition.get(id=condition.id)
        assert saved.condition_type == DoseConditionType.BEFORE_MEAL and saved.offset_minutes == 30

    async def test_meal_only_when_timing_unknown_stays_needs_confirm(self):
        """홈에서 끼니만 골랐는데 식전·식후도 모르면 needs_confirm true, dose_time null."""
        [item] = await self.create([line("모름약", [TIMING_UNKNOWN])])
        [condition] = await self.conditions(item)

        data = (await self.patch(condition.id, {"meal": "breakfast"})).json()

        assert data["needs_confirm"] is True and data["dose_time"] is None
        assert data["meal"] == "breakfast" and data["timing"] is None
        assert data["remaining_to_confirm"] == 1
        assert data["reason"] == "timing_unknown"
        assert not (await DoseCondition.get(id=condition.id)).user_confirmed

    async def test_meal_skipped_pick_is_confirmed_with_reason(self):
        """점심을 안 먹는 일과에서 점심 식후를 고름: 조건은 확인 끝(needs_confirm false), 시각만 없음(설아 디코 답 [5])."""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(6, 0), breakfast_time=time(7, 0),
            lunch_time=None, dinner_time=time(18, 0), sleep_time=time(23, 0),
        )  # fmt: skip
        [item] = await self.create([line("모름약", [TIMING_UNKNOWN])])
        [condition] = await self.conditions(item)

        data = (await self.patch(condition.id, {"meal": "lunch", "timing": "after_meal", "offset_min": 30})).json()

        assert data["needs_confirm"] is False and data["dose_time"] is None
        assert data["reason"] == "meal_skipped"
        assert data["remaining_to_confirm"] == 0  # 확인 화면에서 더 고를 회차가 없음
        assert (await DoseCondition.get(id=condition.id)).user_confirmed

    async def test_bedtime(self):
        [item] = await self.create([line("모름약", [TIMING_UNKNOWN])])
        [condition] = await self.conditions(item)

        data = (await self.patch(condition.id, {"timing": "bedtime", "meal": None, "offset_min": None})).json()

        assert data["needs_confirm"] is False and data["dose_time"] == "23:00"
        assert data["meal"] is None and data["offset_min"] is None

    async def test_change_to_bedtime_clears_stored_meal(self):
        """확인된 '아침 식후 30분'을 취침 전으로 다시 고르면 저장된 끼니·분은 지움."""
        [item] = await self.create([line("아침약", [{**meal_unknown(1), "meal": "breakfast"}])])
        [condition] = await self.conditions(item)

        data = (await self.patch(condition.id, {"timing": "bedtime"})).json()

        assert data["meal"] is None and data["offset_min"] is None and data["dose_time"] == "23:00"
        saved = await DoseCondition.get(id=condition.id)
        assert saved.meal is None and saved.offset_minutes is None

    async def test_can_change_confirmed_condition_again(self):
        [item] = await self.create([line("취침약", [BEDTIME])])
        [condition] = await self.conditions(item)

        data = (await self.patch(condition.id, {"timing": "after_meal", "meal": "lunch", "offset_min": 0})).json()

        assert data["needs_confirm"] is False and data["dose_time"] == "12:30"  # 점심 12:30 + 0분

    async def test_meal_without_offset_is_confirmed(self):
        """식전·식후는 분이 비어도 끼니만 있으면 확인 완료, 끼니 시각 그대로(4장 시간표 규칙, 12/3 결정)."""
        [item] = await self.create([line("모름약", [TIMING_UNKNOWN])])
        [condition] = await self.conditions(item)

        data = (await self.patch(condition.id, {"timing": "after_meal", "meal": "lunch"})).json()

        assert data["needs_confirm"] is False and data["offset_min"] is None and data["dose_time"] == "12:30"
        assert (await DoseCondition.get(id=condition.id)).user_confirmed

    # ---- 에러 ------------------------------------------------------------------------
    async def test_other_users_condition_is_404(self):
        [item] = await self.create([line("두번약", [meal_unknown(1), meal_unknown(2)])], user=self.other)
        first, _ = await self.conditions(item)

        response = await self.patch(first.id, {"meal": "breakfast"})

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"
        assert (await DoseCondition.get(id=first.id)).meal is None  # 바뀌지 않음

    async def test_missing_condition_is_404(self):
        response = await self.patch(999_999, {"meal": "breakfast"})

        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_empty_body_is_422(self):
        [item] = await self.create([line("모름약", [TIMING_UNKNOWN])])
        [condition] = await self.conditions(item)

        for body in ({}, {"unknown": 1}):
            response = await self.patch(condition.id, body)
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            assert response.json()["code"] == "VALIDATION_ERROR"
            assert "body" in response.json()["fields"]

    async def test_invalid_values_are_422(self):
        [item] = await self.create([line("모름약", [TIMING_UNKNOWN])])
        [condition] = await self.conditions(item)
        cases = [
            ({"timing": "between_meals"}, "timing"),  # 2차 조건
            ({"timing": "as_needed"}, "timing"),
            ({"timing": None}, "timing"),  # 다시 '모름'으로 돌릴 수 없음
            ({"meal": "snack"}, "meal"),
            ({"offset_min": 121}, "offset_min"),
            ({"offset_min": -1}, "offset_min"),
            ({"timing": "bedtime", "meal": "dinner"}, "meal"),
            ({"timing": "bedtime", "offset_min": 30}, "offset_min"),
        ]
        for body, key in cases:
            response = await self.patch(condition.id, body)
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, body
            assert key in response.json()["fields"], body

    async def test_same_time_as_other_dose_is_422(self):
        [item] = await self.create([line("두번약", [meal_unknown(1), meal_unknown(2)])])
        first, second = await self.conditions(item)
        await self.patch(first.id, {"meal": "breakfast"})

        response = await self.patch(second.id, {"meal": "breakfast"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["fields"] == {"timing": "같은 복용 조건이 두 번 있어요"}

    async def test_same_time_found_by_recalculate_is_422(self):
        """두 회차를 거의 동시에 같은 시각으로 고르면 앞쪽 검사를 둘 다 통과하고, 약 행 잠금 뒤
        recalculate_schedule()이 막음 → 500이 아니라 422, 조건 저장도 되돌림(#166 리뷰)."""
        [item] = await self.create([line("두번약", [meal_unknown(1), meal_unknown(2)])])
        first, _ = await self.conditions(item)
        duplicate = PrescriptionValidationError({"timing": "같은 복용 조건이 두 번 있어요"})

        with patch("app.services.dose_condition_service.recalculate_schedule", AsyncMock(side_effect=duplicate)):
            response = await self.patch(first.id, {"meal": "breakfast"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["fields"] == {"timing": "같은 복용 조건이 두 번 있어요"}
        assert (await DoseCondition.get(id=first.id)).meal is None

    async def test_as_needed_condition_is_422(self):
        """'필요시'는 약 단위 조건이라 이 API로 바꾸지 않음(6장 비고)."""
        [item] = await self.create([line("필요시약", [], as_needed=True)])
        [condition] = await self.conditions(item)

        response = await self.patch(condition.id, {"timing": "bedtime"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "timing" in response.json()["fields"]
        assert (await DoseCondition.get(id=condition.id)).condition_type == DoseConditionType.AS_NEEDED


class TestUpdateDoseConditionService(DoseConditionTestBase):
    """복용 기록은 지금 시각에 따라 달라서 now를 넣어 서비스 함수로 확인합니다."""

    NOW = datetime(2026, 11, 21, 10, 0, tzinfo=KST)

    async def update(self, condition_id: int, body: dict[str, Any]):
        req = DoseConditionUpdateRequest.model_validate(body)
        return await update_dose_condition(condition_id, self.user.id, req, now=self.NOW)

    async def logs(self, item: PrescriptionItem) -> list[tuple[date, time]]:
        rows = await IntakeLog.filter(prescription_item_id=item.id).order_by("log_date", "scheduled_time")
        return [(r.log_date, r.scheduled_time) for r in rows if r.status == IntakeStatus.PENDING]

    async def test_same_time_as_other_dose_is_rejected(self):
        """같은 약에서 시각이 같은 회차가 생기면 복용 기록을 하나만 만들 수 있어 422로 막음(#166 리뷰)."""
        [item] = await self.create([line("두번약", [meal_unknown(1), meal_unknown(2)])])
        first, second = await self.conditions(item)
        await self.update(first.id, {"meal": "breakfast"})

        with self.assertRaises(DoseConditionValidationError) as caught:
            await self.update(second.id, {"meal": "breakfast"})

        assert caught.exception.fields == {"timing": "같은 복용 조건이 두 번 있어요"}
        assert (await DoseCondition.get(id=second.id)).meal is None  # 저장하지 않음

    async def test_swapping_meals_needs_a_free_meal_first(self):
        """아침↔저녁 바꾸기는 1차에는 한 회차를 빈 끼니로 먼저 옮긴 뒤 바꿈(#166 리뷰)."""
        [item] = await self.create([line("두번약", [meal_unknown(1), meal_unknown(2)])])
        first, second = await self.conditions(item)
        await self.update(first.id, {"meal": "breakfast"})
        await self.update(second.id, {"meal": "dinner"})

        with self.assertRaises(DoseConditionValidationError):
            await self.update(first.id, {"meal": "dinner"})
        await self.update(first.id, {"meal": "lunch"})
        await self.update(second.id, {"meal": "breakfast"})
        result = await self.update(first.id, {"meal": "dinner"})

        assert result.dose_time == "19:00" and result.remaining_to_confirm == 0

    async def test_logs_made_only_after_last_dose_is_picked(self):
        [item] = await self.create([line("두번약", [meal_unknown(1), meal_unknown(2)])])
        first, second = await self.conditions(item)

        await self.update(first.id, {"meal": "breakfast"})
        assert await self.logs(item) == []  # 2회차가 남아 아직 만들지 않음

        result = await self.update(second.id, {"meal": "dinner"})

        assert result.remaining_to_confirm == 0
        assert await self.logs(item) == [
            (date(2026, 11, 21), time(19, 0)),  # 11/21 10:00 이후만
            (date(2026, 11, 22), time(8, 30)),
            (date(2026, 11, 22), time(19, 0)),
        ]
