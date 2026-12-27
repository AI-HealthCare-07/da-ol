"""GET /intakes?date= (명세 4장). 하루치 조회 규칙 자체는 test_daily_intakes.py에서 봅니다."""

import asyncio
from datetime import datetime, timedelta
from typing import Any

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase, TruncationTestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import IntakeStatus
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.models.users import User
from app.services import intake_service
from app.services.prescription_service import create_prescription
from app.tests.clock import default_routine_today

URL = "/api/v1/intakes"


class TestGetDailyIntakesApi(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4001", nickname="복용API", is_profile_completed=True)
        self.today = default_routine_today()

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
            "dose_text", "condition_label", "status", "taken_at", "schedule_id", "is_adjusted",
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


class TestPatchIntakeApi(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4101", nickname="체크API", is_profile_completed=True)
        self.today = default_routine_today()

    # 처방 만들기는 위 GET 테스트(35~51줄) 것을 그대로 빌려 씀
    create_rx = TestGetDailyIntakesApi.create_rx

    async def patch(self, intake_id: int, body: dict[str, Any]):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.patch(f"{URL}/{intake_id}", json=body, headers={"Authorization": f"Bearer {token}"})

    async def test_check_today_log(self):
        """오늘 기록을 체크하면 taken이 되고 먹은 시각이 남는다."""
        await self.create_rx([{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}])
        log = await IntakeLog.filter(user_id=self.user.id, log_date=self.today).first()
        assert log is not None

        # 1. log.id에 {"status": "taken"} 보내기
        response = await self.patch(log.id, {"status": "taken"})
        # 2. 응답 확인 (200, status가 "taken", taken_at이 "+09:00"으로 끝남)
        assert response.status_code == 200  # 성공했는지
        body = response.json()  # 답장 내용을 꺼냄
        assert body["status"] == "taken"  # "먹음"으로 바뀌었다고 답했는지
        assert body["taken_at"].endswith("+09:00")  # 먹은 시각이 한국 시간으로 왔는지
        # 3. DB에서 다시 읽어서 status가 taken인지 확인
        saved = await IntakeLog.get(id=log.id)
        assert saved.status == IntakeStatus.TAKEN

    # ---- 아래부터 Claude 작성 (명세 4장 PATCH /intakes 표·비고 순서) ----
    BEDTIME = [{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}]  # 하루 한 칸(23:00)

    async def log_on(self, days_ago: int) -> IntakeLog:
        """그날(오늘 - days_ago) 기록 하나."""
        log = await IntakeLog.filter(user_id=self.user.id, log_date=self.today - timedelta(days=days_ago)).first()
        assert log is not None
        return log

    async def test_response_matches_spec_shape(self):
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(0)

        body = (await self.patch(log.id, {"status": "taken"})).json()

        assert set(body) == {"intake_id", "status", "taken_at", "day_summary", "flower"}
        assert body["intake_id"] == log.id
        assert body["day_summary"] == {"log_date": self.today.isoformat(), "done_count": 1, "total_count": 1}
        assert set(body["flower"]) == {"bloomed", "just_bloomed"}

    async def test_check_before_dose_time(self):
        """오늘 기록은 시각 전이어도 체크할 수 있음(미리 먹는 경우). 10:00에 23:00 칸 체크."""
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(0)
        ten = datetime.combine(self.today, datetime.min.time(), tzinfo=config.TIMEZONE).replace(hour=10)

        async with in_transaction() as conn:
            result = await intake_service.update_intake(conn, self.user.id, log.id, "taken", now=ten)

        assert result.status == "taken" and result.taken_at == ten

    async def test_check_past_missed(self):
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(1)
        await IntakeLog.filter(id=log.id).update(status=IntakeStatus.MISSED)

        response = await self.patch(log.id, {"status": "taken"})

        assert response.status_code == status.HTTP_200_OK and response.json()["status"] == "taken"

    async def test_same_status_twice_changes_nothing(self):
        """두 번 눌러도 안전: 먹은 시각은 처음 그대로, just_bloomed는 false."""
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(0)
        first = (await self.patch(log.id, {"status": "taken"})).json()

        second = await self.patch(log.id, {"status": "taken"})

        assert second.status_code == status.HTTP_200_OK
        assert second.json()["taken_at"] == first["taken_at"]
        assert second.json()["flower"] == {"bloomed": True, "just_bloomed": False}

    async def test_cancel_today_goes_back_to_pending(self):
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(0)
        await self.patch(log.id, {"status": "taken"})

        body = (await self.patch(log.id, {"status": "pending"})).json()

        assert body["status"] == "pending" and body["taken_at"] is None
        saved = await IntakeLog.get(id=log.id)
        assert saved.status == IntakeStatus.PENDING and saved.taken_at is None

    async def test_cancel_past_becomes_missed(self):
        """지난 날짜는 하루가 끝났으므로 취소하면 missed."""
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(1)
        await self.patch(log.id, {"status": "taken"})

        body = (await self.patch(log.id, {"status": "pending"})).json()

        assert body["status"] == "missed" and body["taken_at"] is None
        assert (await IntakeLog.get(id=log.id)).status == IntakeStatus.MISSED

    # ---- 꽃 (judge_flower(), 재경님) ----
    async def test_last_check_blooms(self):
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(0)

        body = (await self.patch(log.id, {"status": "taken"})).json()

        assert body["flower"] == {"bloomed": True, "just_bloomed": True}
        assert await DailyFlower.filter(user_id=self.user.id, log_date=self.today).count() == 1

    async def test_cancel_removes_flower(self):
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(0)
        await self.patch(log.id, {"status": "taken"})

        body = (await self.patch(log.id, {"status": "pending"})).json()

        assert body["flower"] == {"bloomed": False, "just_bloomed": False}
        assert not await DailyFlower.filter(user_id=self.user.id, log_date=self.today).exists()

    async def test_past_completion_blooms(self):
        """지난 날짜 수정으로 완료돼도 꽃은 심음(포인트 예외는 3차)."""
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(1)

        body = (await self.patch(log.id, {"status": "taken"})).json()

        assert body["flower"]["bloomed"] is True
        assert await DailyFlower.filter(user_id=self.user.id, log_date=log.log_date).exists()

    # ---- 에러 ----
    async def test_unknown_log_is_not_found(self):
        response = await self.patch(999999, {"status": "taken"})

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"

    async def test_other_users_log_is_not_found(self):
        """다른 회원의 기록은 403이 아니라 404(있는지조차 알리지 않음)."""
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(0)
        self.user = await User.create(kakao_id="4102", nickname="다른회원", is_profile_completed=True)

        response = await self.patch(log.id, {"status": "taken"})

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert (await IntakeLog.get(id=log.id)).status == IntakeStatus.PENDING

    async def test_older_than_3_days_is_expired(self):
        await self.create_rx(self.BEDTIME, start_days_ago=5)
        log = await self.log_on(4)

        response = await self.patch(log.id, {"status": "taken"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json() == {"code": "INTAKE_EDIT_EXPIRED", "message": "3일이 지난 기록은 수정할 수 없어요"}

    async def test_3_days_ago_is_still_editable(self):
        await self.create_rx(self.BEDTIME, start_days_ago=5)
        log = await self.log_on(3)

        response = await self.patch(log.id, {"status": "taken"})

        assert response.status_code == status.HTTP_200_OK

    async def test_tomorrow_is_future_date(self):
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(-1)

        response = await self.patch(log.id, {"status": "taken"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json() == {"code": "INTAKE_FUTURE_DATE", "message": "아직 오지 않은 날은 체크할 수 없어요"}

    async def test_missed_status_is_validation_error(self):
        """missed는 서버만 씀."""
        await self.create_rx(self.BEDTIME)
        log = await self.log_on(0)

        response = await self.patch(log.id, {"status": "missed"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        body = response.json()
        assert body["code"] == "VALIDATION_ERROR" and "status" in body["fields"]

    async def test_patch_requires_login(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.patch(f"{URL}/1", json={"status": "taken"})
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestPatchIntakeConcurrency(TruncationTestCase):
    """실제 연결 두 개로 동시 체크를 재현. TestCase는 연결 하나로 묶여서 재현이 안 됨(#177 설아님 리뷰)."""

    create_rx = TestGetDailyIntakesApi.create_rx

    async def test_last_two_checks_at_once_bloom(self):
        """마지막 두 칸을 동시에 체크해도 서로의 taken을 보고 꽃이 핀다(회원 행 잠금)."""
        self.user = await User.create(kakao_id="4199", nickname="동시체크", is_profile_completed=True)
        self.today = default_routine_today()
        await self.create_rx([
            {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
            {"dose_no": 2, "meal": None, "timing": "bedtime", "offset_min": None},
        ])  # fmt: skip
        logs = await IntakeLog.filter(user_id=self.user.id, log_date=self.today)

        async def check(log_id: int):
            async with in_transaction() as conn:
                return await intake_service.update_intake(conn, self.user.id, log_id, "taken")

        results = await asyncio.gather(*(check(log.id) for log in logs))

        assert await DailyFlower.filter(user_id=self.user.id, log_date=self.today).count() == 1
        assert sorted(r.flower.just_bloomed for r in results) == [False, True]
