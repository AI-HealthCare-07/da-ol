"""GET /prescriptions/{prescription_id} (명세 5장): 처방 상세.

처방 데이터는 재경님 공용 테스트 처방(scripts/seed_data.json)을 test_confirmed_prescription.py와 같은 함수로 넣습니다.
날짜에 따라 바뀌는 값(remaining_days·is_active)은 서비스 함수에 today를 넘겨 고정합니다.
"""

from datetime import date, datetime, time, timedelta

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import DayType, GuideStatus, GuideType
from app.models.guides import Guide
from app.models.users import DailyRoutine, User
from app.services.prescription_query import drug_reason, get_prescription_detail, remaining_days
from app.services.prescription_service import create_prescription
from app.tests.prescription.test_confirmed_prescription import create_seed_prescription

URL = "/api/v1/prescriptions"


# ---- 계산 함수 (DB 없음) ----
def test_remaining_days():
    start, end = date(2026, 11, 20), date(2026, 11, 24)  # 5일치
    assert remaining_days(start, end, 5, date(2026, 11, 19)) == 5  # 시작 전 → total_days
    assert remaining_days(start, end, 5, date(2026, 11, 20)) == 5  # 첫날
    assert remaining_days(start, end, 5, date(2026, 11, 24)) == 1  # 마지막 날
    assert remaining_days(start, end, 5, date(2026, 11, 25)) == 0  # 끝남


def test_drug_reason():
    assert drug_reason([None, None]) is None
    assert drug_reason(["meal_unknown", None]) == "meal_unknown"
    assert drug_reason(["meal_unknown", "timing_unknown"]) == "timing_unknown"  # timing이 먼저
    assert drug_reason([]) is None  # 필요시 약
    assert drug_reason(["meal_skipped", None]) == "meal_skipped"
    assert drug_reason(["meal_skipped", "meal_unknown"]) == "meal_unknown"  # 고르면 풀리는 사유가 먼저


# ---- API ----
class TestPrescriptionDetail(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="4001", nickname="처방상세a1b2", is_profile_completed=True)
        self.other = await User.create(kakao_id="4002", nickname="다른회원c3d4", is_profile_completed=True)

    async def get(self, prescription_id: int, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(f"{URL}/{prescription_id}", headers={"Authorization": f"Bearer {token}"})

    async def test_case01_detail(self):
        """Case 01 (11/20, 30일치 두 약): 처방 헤더 값과 회차 condition_label."""
        rx = await create_seed_prescription(self.user, 1)

        response = await self.get(rx.id)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["prescription_id"] == rx.id
        assert data["source"] == "ocr"
        assert data["hospital_name"] == "다올내과의원"
        assert data["prescribed_date"] == "2026-11-20"
        assert data["memo"] is None
        assert data["created_at"].endswith("+09:00")
        assert data["start_date"] == "2026-11-20"
        assert data["end_date"] == "2026-12-19"
        assert data["uses_default_routine"] is True
        assert data["guide"] == {"medication_status": None, "lifestyle_status": None}  # 가이드 행 없음

        first = data["items"][0]
        assert first["drug_name"] == "아모잘탄정 5/50mg"  # 매칭 안 된 약은 처방전 이름
        assert first["condition_summary"] == "1일 1회 아침 식후 30분"
        assert first["reason"] is None
        assert first["doses"] == [
            {
                "condition_id": first["doses"][0]["condition_id"],
                "dose_no": 1,
                "timing": "after_meal",
                "meal": "breakfast",
                "offset_min": 30,
                "condition_label": "아침 식후 30분",
                "dose_time": "08:30",
                "schedule_status": "ok",
                "reason": None,
                "schedule_id": first["doses"][0]["schedule_id"],  # 시각 수정에 씀(REQ-MED-010)
                "is_adjusted": False,
                "schedules": [  # 평일·주말 행 전부(주말 일과가 없으면 평일 하나, #341 리뷰 질문 1)
                    {
                        "schedule_id": first["doses"][0]["schedule_id"],
                        "day_type": "weekday",
                        "dose_time": "08:30",
                        "is_adjusted": False,
                    }
                ],
            }
        ]

    async def test_remaining_days_and_is_active(self):
        rx = await create_seed_prescription(self.user, 1)  # 11/20 ~ 12/19

        during = await get_prescription_detail(rx.id, user_id=self.user.id, today=date(2026, 12, 2))
        before = await get_prescription_detail(rx.id, user_id=self.user.id, today=date(2026, 11, 19))
        ended = await get_prescription_detail(rx.id, user_id=self.user.id, today=date(2026, 12, 20))

        assert (during.is_active, during.items[0].remaining_days) == (True, 18)  # 12/19 - 12/2 + 1
        assert (before.is_active, before.items[0].remaining_days) == (True, 30)
        assert (ended.is_active, ended.items[0].remaining_days) == (False, 0)

    async def test_uses_default_routine_false_after_saving_routine(self):
        """명세 4-10: 일과를 저장한 회원이면 false."""
        rx = await create_seed_prescription(self.user, 1)
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=time(8, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip

        assert (await self.get(rx.id)).json()["uses_default_routine"] is False

    async def test_meal_skipped_follows_today_routine(self):
        """평일엔 아침을 안 먹고 주말엔 먹는 회원: 평일 상세는 meal_skipped, 주말 상세는 weekend 행 시각(4-10)."""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=None,
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKEND, wake_time=time(8, 0), breakfast_time=time(9, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip
        line = {
            "drug_id": None, "drug_name": "아침약", "times_per_day": 1, "total_days": 10,
            "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
            "dosage": {
                "parsed_by": "rule", "as_needed": False,
                "doses": [{"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}],
                "cycle": {"type": "daily", "start_date": "2026-11-20"},
            },
        }  # fmt: skip
        async with in_transaction() as conn:
            created = await create_prescription(
                conn, self.user.id, {"drugs": [line]}, source="ocr", background_tasks=BackgroundTasks(),
                now=datetime(2026, 11, 20, 6, 0, tzinfo=config.TIMEZONE),
            )  # fmt: skip

        friday = await get_prescription_detail(created.prescription_id, user_id=self.user.id, today=date(2026, 11, 20))
        saturday = await get_prescription_detail(
            created.prescription_id, user_id=self.user.id, today=date(2026, 11, 21)
        )

        assert friday.items[0].reason == "meal_skipped"
        assert (friday.items[0].doses[0].reason, friday.items[0].doses[0].dose_time) == ("meal_skipped", None)
        assert saturday.items[0].reason is None
        assert (saturday.items[0].doses[0].reason, saturday.items[0].doses[0].dose_time) == (None, "09:30")

    async def test_case03_needs_check(self):
        """Case 03: 끼니가 안 적힌 약은 약 reason·회차 문구 모두 확인 필요."""
        rx = await create_seed_prescription(self.user, 3)

        nexium = (await self.get(rx.id)).json()["items"][0]

        assert nexium["schedule_status"] == "needs_check"
        assert nexium["reason"] == "timing_unknown"
        assert [(d["condition_label"], d["dose_time"]) for d in nexium["doses"]] == [
            ("복용 조건 확인 필요", None),
            ("복용 조건 확인 필요", None),
        ]

    async def test_case06_as_needed(self):
        """Case 06: 필요시 약은 doses [], schedule_status·reason 모두 null."""
        rx = await create_seed_prescription(self.user, 6)

        tylenol = (await self.get(rx.id)).json()["items"][1]

        assert tylenol["is_as_needed"] is True
        assert tylenol["doses"] == []
        assert tylenol["schedule_status"] is None
        assert tylenol["reason"] is None
        assert tylenol["times_per_day"] is None

    async def test_guide_statuses(self):
        rx = await create_seed_prescription(self.user, 1)
        await Guide.create(
            user=self.user, prescription=rx, guide_type=GuideType.MEDICATION, status=GuideStatus.COMPLETED
        )
        await Guide.create(
            user=self.user, prescription=rx, guide_type=GuideType.LIFESTYLE, status=GuideStatus.GENERATING
        )

        data = (await self.get(rx.id)).json()

        assert data["guide"] == {"medication_status": "completed", "lifestyle_status": "generating"}

    async def test_stuck_guide_is_shown_as_failed(self):
        """만드는 중으로 5분 넘게 멈춘 가이드는 failed로 내려줍니다(7-1과 같음). DB 값은 그대로."""
        rx = await create_seed_prescription(self.user, 1)
        guide = await Guide.create(
            user=self.user, prescription=rx, guide_type=GuideType.MEDICATION, status=GuideStatus.GENERATING
        )
        await Guide.filter(id=guide.id).update(updated_at=datetime.now(config.TIMEZONE) - timedelta(seconds=301))

        data = (await self.get(rx.id)).json()

        assert data["guide"]["medication_status"] == "failed"
        assert (await Guide.get(id=guide.id)).status == GuideStatus.GENERATING

    # ---- 404 ----
    async def test_other_users_prescription_is_404(self):
        rx = await create_seed_prescription(self.user, 1)

        response = await self.get(rx.id, user=self.other)

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"
        assert response.json()["message"] == "처방을 찾을 수 없어요"

    async def test_missing_prescription_is_404(self):
        response = await self.get(999999)

        assert response.status_code == status.HTTP_404_NOT_FOUND
