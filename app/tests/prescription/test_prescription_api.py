"""POST /prescriptions (명세 4장): 처방 직접 입력. 저장 로직 자체는 test_create_prescription.py에서 봅니다."""

from datetime import date, time, timedelta
from typing import Any

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.drugs import Drug
from app.models.enums import DayType, DrugDataSource, GuideType
from app.models.guides import Guide
from app.models.prescriptions import Prescription
from app.models.users import DailyRoutine, User
from app.tests.clock import default_routine_today

URL = "/api/v1/prescriptions"


def drug_line(start: date, **kw: Any) -> dict[str, Any]:
    line: dict[str, Any] = {
        "drug_id": None,
        "drug_name": "다올정 10mg",
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": 3,
        "total_days": 30,
        "dosage": {
            "parsed_by": "user",
            "as_needed": False,
            "doses": [
                {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
                {"dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30},
                {"dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
            ],
            "cycle": {"type": "daily", "start_date": start.isoformat()},
        },
    }
    line.update(kw)
    return line


class TestCreateManualPrescription(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="3001", nickname="처방API", is_profile_completed=True)
        self.drug = await Drug.create(
            item_seq="300000001", item_name="다올정 10밀리그램", item_name_norm="다올정10밀리그램", is_oral=True,
            data_fetched_at=date(2026, 11, 1), data_source=DrugDataSource.EASY_DRUG,
        )  # fmt: skip
        self.today = default_routine_today()

    async def post(self, body: dict[str, Any]):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(URL, json=body, headers={"Authorization": f"Bearer {token}"})

    async def assert_nothing_saved(self) -> None:
        assert not await Prescription.filter(user_id=self.user.id).exists()
        assert not await Guide.filter(user_id=self.user.id).exists()

    # ---- 성공 ----
    async def test_created_matches_spec_shape(self):
        bedtime = drug_line(self.today, drug_name="새싹캡슐", times_per_day=1)
        bedtime["dosage"]["doses"] = [{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}]
        as_needed = drug_line(self.today, drug_name="햇살시럽", total_days=5)
        as_needed["dosage"].update(as_needed=True, doses=[])

        response = await self.post({"drugs": [drug_line(self.today, drug_id=self.drug.id), bedtime, as_needed]})

        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert set(data) == {
            "prescription_id", "source", "status", "items", "conditions_to_confirm",
            "uses_default_routine", "first_intake_at",
        }  # fmt: skip
        assert data["source"] == "manual" and data["status"] == "active"
        assert data["conditions_to_confirm"] == [] and data["uses_default_routine"] is True
        assert data["first_intake_at"] is not None

        first, second, third = data["items"]
        assert first["drug_name"] == "다올정 10밀리그램"  # drug_id가 있으면 검색 결과 이름
        assert first["end_date"] == (self.today + timedelta(days=29)).isoformat()
        assert first["schedule_status"] == "ok"
        assert [(s["dose_time"], s["condition_label"]) for s in first["schedules"]] == [
            ("08:30", "아침 식후 30분"),
            ("13:00", "점심 식후 30분"),
            ("19:00", "저녁 식후 30분"),
        ]
        assert set(first["schedules"][0]) == {"condition_id", "dose_no", "dose_time", "condition_label"}
        assert [(s["dose_time"], s["condition_label"]) for s in second["schedules"]] == [("23:00", "취침 전")]
        assert third["is_as_needed"] is True and third["schedule_status"] is None and third["schedules"] == []

    async def test_uses_default_routine_false_after_saving_routine(self):
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=time(8, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip

        response = await self.post({"drugs": [drug_line(self.today, drug_id=self.drug.id)]})

        assert response.json()["uses_default_routine"] is False

    async def test_guides_created_with_prescription(self):
        response = await self.post({"drugs": [drug_line(self.today)]})

        guides = await Guide.filter(prescription_id=response.json()["prescription_id"]).order_by("id")
        assert [g.guide_type for g in guides] == [GuideType.MEDICATION, GuideType.LIFESTYLE]

    async def test_ocr_only_fields_are_ignored(self):
        line = drug_line(self.today, line_no=3, raw_text="다올정 1정 3회", instruction_text="식후 30분")

        response = await self.post({"drugs": [line]})

        assert response.status_code == status.HTTP_201_CREATED
        rx = await Prescription.get(id=response.json()["prescription_id"]).prefetch_related("items__conditions")
        item = rx.items[0]
        assert item.source_text is None
        assert all(c.source_phrase is None for c in item.conditions)

    async def test_drug_id_can_be_omitted(self):
        line = drug_line(self.today)
        del line["drug_id"]  # 명세 4장: drug_id는 선택

        response = await self.post({"drugs": [line]})

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["items"][0]["drug_id"] is None

    # ---- 에러 ----
    async def test_rule_error_becomes_validation_error_with_fields(self):
        response = await self.post({"drugs": [drug_line(self.today), drug_line(self.today, total_days=0)]})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        data = response.json()
        assert data["code"] == "VALIDATION_ERROR"
        assert data["message"] == "입력한 내용을 확인해 주세요"
        assert data["fields"] == {"drugs[1].total_days": "복용 일수는 1~365일로 입력해 주세요"}
        await self.assert_nothing_saved()

    async def test_missing_drugs_is_validation_error(self):
        response = await self.post({})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert "drugs" in response.json()["fields"]

    async def test_drug_not_found(self):
        response = await self.post({"drugs": [drug_line(self.today, drug_id=999_999)]})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["code"] == "DRUG_NOT_FOUND"
        await self.assert_nothing_saved()

    async def test_already_ended(self):
        line = drug_line(self.today - timedelta(days=10), total_days=3)

        response = await self.post({"drugs": [line]})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["code"] == "PRESCRIPTION_ALREADY_ENDED"
        await self.assert_nothing_saved()

    async def test_requires_login(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(URL, json={"drugs": [drug_line(self.today)]})
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
