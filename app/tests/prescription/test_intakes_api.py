"""GET /intakes?date= (명세 4장). 하루치 조회 규칙 자체는 test_daily_intakes.py에서 봅니다."""

from datetime import datetime, timedelta
from typing import Any

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.dtos.users import kst_today
from app.main import app
from app.models.enums import IntakeStatus
from app.models.intake import IntakeLog
from app.models.users import User
from app.services.prescription_service import create_prescription

URL = "/api/v1/intakes"


class TestGetDailyIntakesApi(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4001", nickname="복용API")
        self.today = kst_today()

    async def call(self, params: dict[str, Any] | None = None):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(URL, params=params, headers={"Authorization": f"Bearer {token}"})

    async def create_rx(self, doses: list[dict[str, Any]], *, start_days_ago: int = 2) -> None:
        start = self.today - timedelta(days=start_days_ago)
        line = {
            "drug_id": None,
            "drug_name": "다올정",
            "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
            "times_per_day": len(doses),
            "total_days": 10,
            "dosage": {"parsed_by": "rule", "as_needed": False, "doses": doses,
                       "cycle": {"type": "daily", "start_date": start.isoformat()}},
        }  # fmt: skip
        registered = datetime.combine(start, datetime.min.time(), tzinfo=config.TIMEZONE)
        async with in_transaction() as conn:
            await create_prescription(
                conn, self.user.id, {"drugs": [line]},
                source="ocr", background_tasks=BackgroundTasks(), now=registered,
            )  # fmt: skip

    async def test_default_is_today_and_matches_spec_shape(self):
        await self.create_rx([{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}])

        response = await self.call()

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["log_date"] == self.today.isoformat()
        assert body["is_editable"] is True and body["uses_default_routine"] is True
        assert [s["scheduled_time"] for s in body["slots"]] == ["23:00"]
        item = body["slots"][0]["items"][0]
        assert set(item) == {
            "intake_id", "prescription_id", "prescription_item_id", "drug_name",
            "dose_text", "condition_label", "status", "taken_at",
        }  # fmt: skip
        assert item["condition_label"] == "취침 전" and item["taken_at"] is None
        assert body["as_needed_items"] == [] and body["schedule_check_items"] == []
        assert body["day_summary"] == {"log_date": self.today.isoformat(), "done_count": 0, "total_count": 1}
        assert body["flower"] == {"bloomed": False}

    async def test_past_pending_to_missed_is_committed(self):
        await self.create_rx([{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}])

        yesterday = self.today - timedelta(days=1)
        response = await self.call({"date": yesterday.isoformat()})

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["slots"][0]["items"][0]["status"] == "missed"
        saved = await IntakeLog.filter(user_id=self.user.id, log_date=yesterday).values_list("status", flat=True)
        assert list(saved) == [IntakeStatus.MISSED]  # 조회 API지만 커밋됨

    async def test_timing_unknown_has_no_conditions_key(self):
        await self.create_rx([{"dose_no": 1, "meal": None, "timing": None, "offset_min": None}])

        body = (await self.call()).json()

        [item] = body["schedule_check_items"]
        assert item["reason"] == "timing_unknown" and "conditions" not in item

    async def test_out_of_range_is_validation_error(self):
        for day in (self.today - timedelta(days=7), self.today + timedelta(days=1)):
            response = await self.call({"date": day.isoformat()})
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            body = response.json()
            assert body["code"] == "VALIDATION_ERROR" and "date" in body["fields"]

    async def test_bad_date_format_is_validation_error(self):
        response = await self.call({"date": "2026/11/20"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["code"] == "VALIDATION_ERROR"

    async def test_requires_login(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(URL)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
