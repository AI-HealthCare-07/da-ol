"""POST /users/me/daily-routines/preview (명세 4장, REQ-MED-011): 저장 전에 바뀌는 회차만, DB는 그대로."""

from datetime import time, timedelta
from typing import Any

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import DayType
from app.models.prescriptions import DoseCondition, DoseSchedule
from app.models.users import DailyRoutine, User
from app.services.prescription_service import create_prescription
from app.tests.clock import default_routine_today

URL = "/api/v1/users/me/daily-routines/preview"

DEFAULT = {
    "wake_time": "07:00",
    "breakfast_time": "08:00",
    "lunch_time": "12:30",
    "dinner_time": "18:30",
    "sleep_time": "23:00",
}
NO_BREAKFAST = {**DEFAULT, "breakfast_time": None}
BREAKFAST_1 = {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}
DINNER_2 = {"dose_no": 2, "meal": "dinner", "timing": "after_meal", "offset_min": 30}


def line(name: str, *, start_days_ago: int = 0, total_days: int = 7, as_needed: bool = False) -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": name,
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": 2,
        "total_days": total_days,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": as_needed,
            "doses": [] if as_needed else [BREAKFAST_1, DINNER_2],
            "cycle": {
                "type": "daily",
                "start_date": (default_routine_today() - timedelta(days=start_days_ago)).isoformat(),
            },
        },
    }


def body(weekday: dict[str, Any], weekend: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"routines": {"weekday": weekday, "weekend": weekend}}


class TestDailyRoutinesPreview(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4301", nickname="미리보기1", is_profile_completed=True)

    async def create(self, *drugs: dict[str, Any], user: User | None = None) -> None:
        async with in_transaction() as conn:
            await create_prescription(
                conn, (user or self.user).id, {"drugs": list(drugs)}, source="ocr", background_tasks=BackgroundTasks()
            )

    async def row(self, meal_slot: int, day_type: DayType = DayType.WEEKDAY) -> DoseSchedule:
        return await DoseSchedule.get(
            dose_condition__prescription_item__prescription__user_id=self.user.id,
            dose_condition__slot_no=meal_slot,
            day_type=day_type,
        )

    async def preview(self, payload: dict[str, Any]):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(URL, json=payload, headers={"Authorization": f"Bearer {token}"})

    async def changes(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        response = await self.preview(payload)
        assert response.status_code == status.HTTP_200_OK, response.text
        return response.json()["changes"]

    async def test_same_routine_has_no_changes(self) -> None:
        await self.create(line("아침저녁약"))

        assert await self.changes(body(DEFAULT)) == []

    async def test_skipped_meal_dose_becomes_needs_check(self) -> None:
        await self.create(line("아침저녁약"))
        breakfast = await self.row(1)
        condition = await DoseCondition.get(id=breakfast.dose_condition_id)  # type: ignore[attr-defined]

        changes = await self.changes(body(NO_BREAKFAST))

        assert changes == [
            {
                "schedule_id": breakfast.id,
                "prescription_item_id": condition.prescription_item_id,  # type: ignore[attr-defined]
                "drug_name": "아침저녁약",
                "dose_no": 1,
                "day_type": "weekday",
                "timing": "after_meal",
                "meal": "breakfast",
                "offset_min": 30,
                "before_time": "08:30",
                "after_time": None,
                "after_status": "needs_check",
                "reason": "meal_skipped",
                "adjusted_time": None,
                "use_calculated_id": breakfast.id,
            }
        ]
        # DB는 그대로
        assert (await self.row(1)).calculated_time == time(8, 30)
        assert await DailyRoutine.filter(user_id=self.user.id).count() == 0

    async def test_adjusted_dose_shows_both_times(self) -> None:
        await self.create(line("아침저녁약"))
        await DoseSchedule.filter(id=(await self.row(2)).id).update(adjusted_time=time(20, 0))

        [change] = await self.changes(body({**DEFAULT, "dinner_time": "19:00"}))

        assert (change["dose_no"], change["before_time"], change["after_time"], change["adjusted_time"]) == (
            2,
            "20:00",
            "19:30",
            "20:00",
        )

    async def test_first_weekend_routine_has_no_schedule_id(self) -> None:
        await self.create(line("아침저녁약"))

        [change] = await self.changes(body(DEFAULT, {**DEFAULT, "breakfast_time": "10:00"}))

        assert (change["schedule_id"], change["day_type"], change["dose_no"]) == (None, "weekend", 1)
        assert (change["before_time"], change["after_time"], change["after_status"]) == ("08:30", "10:30", "ok")

    async def test_first_weekend_routine_carries_weekday_adjustment(self) -> None:
        await self.create(line("아침저녁약"))
        await DoseSchedule.filter(id=(await self.row(1)).id).update(adjusted_time=time(8, 0))

        [change] = await self.changes(body(DEFAULT, {**DEFAULT, "breakfast_time": "10:00"}))

        assert (change["before_time"], change["after_time"], change["adjusted_time"]) == ("08:00", "10:30", "08:00")
        assert change["use_calculated_id"] == (await self.row(1)).id  # 새 주말 행은 평일 행 id로 고름

    async def test_ended_as_needed_and_other_members_drugs_are_skipped(self) -> None:
        other = await User.create(kakao_id="4302", nickname="남의약1", is_profile_completed=True)
        await self.create(line("끝난약", start_days_ago=10, total_days=3), line("필요시약", as_needed=True))
        await self.create(line("남의약"), user=other)

        assert await self.changes(body(NO_BREAKFAST)) == []

    async def test_wrong_order_is_validation_error(self) -> None:
        response = await self.preview(body({**DEFAULT, "lunch_time": "07:30"}))

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["fields"] == {"routines.weekday.lunch_time": "점심은 아침보다 늦게 입력해 주세요"}

    async def test_removing_weekend_routine_compares_weekend_row_with_weekday(self) -> None:
        # 주말 일과를 지우면 weekend 행이 없어지고 주말에도 평일 시각을 씀
        await self.create(line("아침저녁약"))
        weekend = await DoseSchedule.create(
            dose_condition_id=(await self.row(1)).dose_condition_id,  # type: ignore[attr-defined]
            day_type=DayType.WEEKEND,
            calculated_time=time(10, 30),
        )

        [change] = await self.changes(body(DEFAULT))

        assert (change["schedule_id"], change["day_type"], change["before_time"], change["after_time"]) == (
            weekend.id,
            "weekend",
            "10:30",
            "08:30",
        )
        assert change["use_calculated_id"] == (await self.row(1)).id  # 지워질 주말 행도 평일 행을 따름
