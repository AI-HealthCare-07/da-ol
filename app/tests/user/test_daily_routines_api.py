"""GET·PUT /users/me/daily-routines (명세 4장, REQ-USER-013): 생활 일과 조회·저장 (시간표 다시 계산은 아직 안 함)."""

from datetime import datetime, timedelta
from typing import Any

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import DayType
from app.models.users import DailyRoutine, User

URL = "/api/v1/users/me/daily-routines"

DEFAULT = {
    "wake_time": "07:00",
    "breakfast_time": "08:00",
    "lunch_time": "12:30",
    "dinner_time": "18:30",
    "sleep_time": "23:00",
}
WEEKDAY = {
    "wake_time": "06:30",
    "breakfast_time": None,
    "lunch_time": "12:00",
    "dinner_time": "19:00",
    "sleep_time": "00:30",
}
WEEKEND = {
    "wake_time": "08:00",
    "breakfast_time": "09:00",
    "lunch_time": "13:00",
    "dinner_time": "19:00",
    "sleep_time": "23:30",
}


def put_body(weekday: dict[str, Any] | None = None, weekend: dict[str, Any] | None = None) -> dict[str, Any]:
    """명세 PUT 예시. 바꿀 일과만 넘깁니다."""
    return {"routines": {"weekday": weekday or WEEKDAY, "weekend": weekend}, "use_calculated": []}


class TestDailyRoutinesApi(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4201", nickname="일과api1", is_profile_completed=True)

    async def request(self, method: str, body: dict[str, Any] | None = None):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, URL, json=body, headers={"Authorization": f"Bearer {token}"})

    async def assert_validation_error(self, body: dict[str, Any], expected_fields: dict[str, str]) -> None:
        response = await self.request("PUT", body)
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        data = response.json()
        assert data["code"] == "VALIDATION_ERROR"
        assert data["fields"] == expected_fields
        assert await DailyRoutine.filter(user_id=self.user.id).count() == 0  # 하나도 저장하지 않음

    async def test_get_before_input_returns_default_routine(self) -> None:
        response = await self.request("GET")

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {
            "uses_default_routine": True,
            "routines": {"weekday": DEFAULT, "weekend": None},
            "updated_at": None,
        }

    async def test_put_then_get_returns_saved_routines(self) -> None:
        saved = await self.request("PUT", put_body(WEEKDAY, WEEKEND))
        got = await self.request("GET")

        assert saved.status_code == status.HTTP_200_OK
        data = got.json()
        assert data["uses_default_routine"] is False
        assert data["routines"] == {"weekday": WEEKDAY, "weekend": WEEKEND}
        assert datetime.fromisoformat(data["updated_at"]).utcoffset() == timedelta(hours=9)  # KST
        assert saved.json() == {**data, "changed_count": 0}  # 처방이 없으면 일과만 저장

    async def test_put_replaces_previous_values(self) -> None:
        await self.request("PUT", put_body(WEEKDAY, WEEKEND))

        await self.request("PUT", put_body(DEFAULT, None))

        data = (await self.request("GET")).json()
        assert data["routines"] == {"weekday": DEFAULT, "weekend": None}
        assert data["uses_default_routine"] is False  # 기본값과 같은 값이어도 회원이 저장한 일과
        assert await DailyRoutine.filter(user_id=self.user.id, day_type=DayType.WEEKEND).count() == 0

    async def test_order_error_reports_field(self) -> None:
        wrong = {**WEEKEND, "breakfast_time": "09:00", "lunch_time": "08:30"}

        await self.assert_validation_error(
            put_body(WEEKDAY, wrong), {"routines.weekend.lunch_time": "점심은 아침보다 늦게 입력해 주세요"}
        )

    async def test_time_must_be_hh_mm(self) -> None:
        await self.assert_validation_error(
            put_body({**WEEKDAY, "wake_time": "6:30"}),
            {"routines.weekday.wake_time": "시각은 07:00처럼 입력해 주세요"},
        )
        await self.assert_validation_error(
            put_body({**WEEKDAY, "lunch_time": "24:00"}),
            {"routines.weekday.lunch_time": "시각은 07:00처럼 입력해 주세요"},
        )

    async def test_wake_and_sleep_are_required(self) -> None:
        weekday = {k: v for k, v in WEEKDAY.items() if k != "sleep_time"}

        response = await self.request("PUT", put_body(weekday))

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert list(response.json()["fields"]) == ["routines.weekday.sleep_time"]

    async def test_weekday_is_required(self) -> None:
        response = await self.request("PUT", {"routines": {"weekday": None, "weekend": WEEKEND}})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert list(response.json()["fields"]) == ["routines.weekday"]
