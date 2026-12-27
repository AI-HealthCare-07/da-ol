"""GET /prescriptions?tab= (명세 5장): 내 약 목록.

공용 테스트 처방 기간: Case 01 11/20~12/19, Case 03 11/20~12/3, Case 06 11/24~11/30(타이레놀은 11/26까지).
날짜에 따라 탭이 바뀌므로 서비스 함수에 today를 넘겨 고정합니다.
"""

from datetime import date, datetime, timedelta
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.drugs import Drug
from app.models.enums import DrugDataSource, GuideStatus, GuideType
from app.models.guides import Guide
from app.models.users import User
from app.services.prescription_query import list_prescriptions
from app.tests.prescription.test_confirmed_prescription import create_seed_prescription

URL = "/api/v1/prescriptions"
TODAY = date(2026, 12, 2)


class TestPrescriptionList(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="6001", nickname="약목록a1b2", is_profile_completed=True)
        self.other = await User.create(kakao_id="6002", nickname="다른회원c3d4", is_profile_completed=True)
        self.case01 = await create_seed_prescription(self.user, 1)
        self.case03 = await create_seed_prescription(self.user, 3)
        self.case06 = await create_seed_prescription(self.user, 6)

    async def test_active_tab(self):
        result = await list_prescriptions(self.user.id, tab="active", today=TODAY)

        # 둘 다 처방일 11/20이면 나중에 등록한 것이 먼저
        assert [p.prescription_id for p in result.items] == [self.case03.id, self.case01.id]
        assert (result.page, result.size, result.total) == (1, 20, 2)

        case03 = result.items[0]
        assert case03.start_date == date(2026, 11, 20)
        assert case03.end_date == date(2026, 12, 3)
        assert case03.drug_count == 2
        assert case03.needs_check_count == 1  # 넥시움(끼니 확인 필요)
        assert case03.guide_status is None
        assert [(i.drug_name, i.remaining_days, i.reason) for i in case03.items] == [
            ("넥시움정 20mg", 2, "timing_unknown"),  # 12/3 - 12/2 + 1
            ("무코스타정", 2, None),
        ]

    async def test_ended_tab(self):
        result = await list_prescriptions(self.user.id, tab="ended", today=TODAY)

        assert [p.prescription_id for p in result.items] == [self.case06.id]
        case06 = result.items[0]
        assert case06.end_date == date(2026, 11, 30)
        assert [i.remaining_days for i in case06.items] == [0, 0]
        assert case06.items[1].is_as_needed is True
        assert case06.items[1].schedule_status is None

    async def test_active_tab_shows_ended_drug_with_zero_days(self):
        """처방 안에 끝난 약이 섞여 있어도 복용 중 탭에 남고, 끝난 약은 remaining_days 0."""
        result = await list_prescriptions(self.user.id, tab="active", today=date(2026, 11, 28))

        case06 = next(p for p in result.items if p.prescription_id == self.case06.id)
        celebrex, tylenol = case06.items
        assert celebrex.remaining_days == 3  # 11/30 - 11/28 + 1
        assert tylenol.remaining_days == 0  # 11/26에 끝남

    async def test_item_start_date_for_not_started_drug(self):
        """시작 전인 약은 remaining_days가 총 일수라서, 화면이 "○월 ○일부터"로 보이도록 약 카드에 start_date를 내려줌."""
        result = await list_prescriptions(self.user.id, tab="active", today=date(2026, 11, 19))

        case03 = next(p for p in result.items if p.prescription_id == self.case03.id)
        assert [i.start_date for i in case03.items] == [date(2026, 11, 20), date(2026, 11, 20)]

    async def test_sorted_by_prescribed_date(self):
        """처방일이 늦은 Case 06(11/24)이 Case 01·03(11/20)보다 먼저."""
        result = await list_prescriptions(self.user.id, tab="active", today=date(2026, 11, 25))

        assert result.items[0].prescription_id == self.case06.id

    async def test_paging(self):
        first = await list_prescriptions(self.user.id, tab="active", page=1, size=1, today=TODAY)
        second = await list_prescriptions(self.user.id, tab="active", page=2, size=1, today=TODAY)

        assert [p.prescription_id for p in first.items] == [self.case03.id]
        assert [p.prescription_id for p in second.items] == [self.case01.id]
        assert first.total == second.total == 2

    async def test_guide_status_is_medication_guide(self):
        await Guide.create(
            user=self.user, prescription=self.case01, guide_type=GuideType.MEDICATION, status=GuideStatus.COMPLETED
        )
        await Guide.create(
            user=self.user, prescription=self.case01, guide_type=GuideType.LIFESTYLE, status=GuideStatus.FAILED
        )

        result = await list_prescriptions(self.user.id, tab="active", today=TODAY)

        case01 = next(p for p in result.items if p.prescription_id == self.case01.id)
        assert case01.guide_status == "completed"

    async def test_stuck_guide_is_shown_as_failed(self):
        guide = await Guide.create(
            user=self.user, prescription=self.case01, guide_type=GuideType.MEDICATION, status=GuideStatus.VERIFYING
        )
        await Guide.filter(id=guide.id).update(updated_at=datetime.now(config.TIMEZONE) - timedelta(seconds=301))

        result = await list_prescriptions(self.user.id, tab="active", today=TODAY)

        case01 = next(p for p in result.items if p.prescription_id == self.case01.id)
        assert case01.guide_status == "failed"

    async def test_drowsiness_label_on_card(self):
        """약 카드에 졸음·어지러움 주의 배지 문구 (이슈 #77). 매칭 안 된 약은 null."""
        drug = await Drug.create(
            item_seq="TEST_6001",
            item_name="가상정",
            item_name_norm="가상정",
            precautions="1. 일반적 주의\n1) 어지러움이 나타날 수 있으므로 자동차 운전 등은 주의한다.",
            data_fetched_at=date(2026, 11, 20),
            data_source=DrugDataSource.PERMIT,
        )
        rx = await create_seed_prescription(self.user, 1, {"SEED_1001": drug})

        result = await list_prescriptions(self.user.id, tab="active", today=TODAY)

        cards = next(p for p in result.items if p.prescription_id == rx.id).items
        assert [c.drowsiness_label for c in cards] == ["어지러울 수 있어요", None]

    # ---- API ----
    async def get(self, params: dict, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(URL, params=params, headers={"Authorization": f"Bearer {token}"})

    async def test_api_shape(self):
        """공용 처방 기간이 고정이라, 서버가 보는 '지금'을 TODAY 낮 12시로 고정해 실행 날짜와 무관하게 합니다."""

        class AtNoon(datetime):
            @classmethod
            def now(cls, tz=None):  # type: ignore[override]
                return datetime(TODAY.year, TODAY.month, TODAY.day, 12, 0, tzinfo=config.TIMEZONE).astimezone(tz)

        with patch("app.services.prescription_query.datetime", AtNoon):
            response = await self.get({})  # 기본 tab=active, page=1, size=20

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert set(data) == {"items", "page", "size", "total"}
        assert (data["page"], data["size"]) == (1, 20)
        assert set(data["items"][0]["items"][0]) == {
            "prescription_item_id",
            "drug_id",
            "drug_name",
            "ingredient_name",
            "has_public_data",
            "condition_summary",
            "start_date",
            "remaining_days",
            "is_as_needed",
            "schedule_status",
            "reason",
            "drowsiness_label",
            "missed_doses",
        }

    async def test_other_user_sees_empty_list(self):
        data = (await self.get({}, user=self.other)).json()

        assert data == {"items": [], "page": 1, "size": 20, "total": 0}

    async def test_invalid_query_is_422(self):
        for params in ({"tab": "all"}, {"page": 0}, {"size": 101}):
            response = await self.get(params)
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, params
            assert response.json()["code"] == "VALIDATION_ERROR"
