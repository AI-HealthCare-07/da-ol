"""GET /prescription-items/{prescription_item_id} (명세 5장): 약 상세."""

from datetime import date

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.drugs import Drug
from app.models.enums import DrugDataSource
from app.models.users import User
from app.tests.prescription.test_confirmed_prescription import create_seed_prescription

URL = "/api/v1/prescription-items"


class TestPrescriptionItemDetail(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="5001", nickname="약상세a1b2", is_profile_completed=True)
        self.other = await User.create(kakao_id="5002", nickname="다른회원c3d4", is_profile_completed=True)
        self.amozaltan = await Drug.create(
            item_seq="TEST_5001",
            item_name="아모잘탄정5/50밀리그램",
            item_name_norm="아모잘탄정5/50mg",
            ingredient_name="암로디핀·로사르탄",
            company="한미약품",
            efficacy="고혈압",
            usage_text=None,  # 빈 칸은 null 그대로
            data_fetched_at=date(2026, 11, 20),
            data_source=DrugDataSource.EASY_DRUG,
            is_oral=True,
        )
        # Case 01: 첫 약(아모잘탄)은 공공데이터와 매칭, 둘째 약(리바로)은 매칭 안 됨
        self.rx = await create_seed_prescription(self.user, 1, {"SEED_1001": self.amozaltan})
        await self.rx.fetch_related("items")
        self.matched_id, self.unmatched_id = sorted(i.id for i in self.rx.items)

    async def get(self, item_id: int, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(f"{URL}/{item_id}", headers={"Authorization": f"Bearer {token}"})

    async def test_matched_drug(self):
        response = await self.get(self.matched_id)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["prescription_item_id"] == self.matched_id
        assert data["prescription"]["prescription_id"] == self.rx.id
        assert data["prescription"]["hospital_name"] == "다올내과의원"
        assert data["prescription"]["created_at"].endswith("+09:00")
        assert data["drug_name"] == "아모잘탄정5/50밀리그램"  # 공공데이터 이름
        assert data["drug_name_raw"] == "아모잘탄정 5/50mg"
        assert data["company"] == "한미약품"
        assert data["has_public_data"] is True
        assert data["doses"][0]["condition_label"] == "아침 식후 30분"  # 처방 상세와 같은 함수
        assert data["drug_info"] == {
            "efficacy": "고혈압",
            "usage_text": None,
            "precautions": None,
            "side_effects": None,
            "storage_method": None,
            "source_name": "식품의약품안전처 의약품개요정보(e약은요)",
            "data_fetched_at": "2026-11-20",
        }

    async def test_permit_source_name(self):
        self.amozaltan.data_source = DrugDataSource.PERMIT
        await self.amozaltan.save()

        data = (await self.get(self.matched_id)).json()

        assert data["drug_info"]["source_name"] == "식품의약품안전처 의약품 허가정보"

    async def test_permit_side_effects_from_precautions(self):
        """허가정보 약은 부작용 칸이 비어 있어서 주의사항의 '이상반응' 문단을 부작용 칸으로 옮김 (12/3 회의 안건 6)."""
        self.amozaltan.data_source = DrugDataSource.PERMIT
        self.amozaltan.precautions = "1. 경고\n1) 어지러움이 나타날 수 있다.\n2. 이상반응\n1) 구역, 속쓰림\n3. 저장상의 주의사항\n1) 습기를 피할 것."
        self.amozaltan.side_effects = None
        await self.amozaltan.save()

        info = (await self.get(self.matched_id)).json()["drug_info"]

        assert info["side_effects"] == "2. 이상반응\n1) 구역, 속쓰림"
        assert info["precautions"] == "1. 경고\n1) 어지러움이 나타날 수 있다.\n3. 저장상의 주의사항\n1) 습기를 피할 것."

    async def test_permit_without_side_effect_section_is_null(self):
        self.amozaltan.data_source = DrugDataSource.PERMIT
        self.amozaltan.precautions = "1. 경고\n1) 어지러움이 나타날 수 있다."
        await self.amozaltan.save()

        info = (await self.get(self.matched_id)).json()["drug_info"]

        assert info["side_effects"] is None  # 화면은 부작용 섹션을 숨김
        assert info["precautions"] == "1. 경고\n1) 어지러움이 나타날 수 있다."

    async def test_easy_drug_side_effects_as_is(self):
        self.amozaltan.precautions = "3. 이상반응 문단처럼 보여도 그대로"
        self.amozaltan.side_effects = "발진이 나타나면 상의하십시오."
        await self.amozaltan.save()

        info = (await self.get(self.matched_id)).json()["drug_info"]

        assert info["precautions"] == "3. 이상반응 문단처럼 보여도 그대로"
        assert info["side_effects"] == "발진이 나타나면 상의하십시오."

    async def test_drowsiness_badge(self):
        """주의사항에 졸음·어지러움 줄이 있으면 배지 문구와 근거 줄을 내려줌 (이슈 #77)."""
        self.amozaltan.precautions = (
            "복용 후 졸음이 나타날 수 있으므로 운전 및 기계조작 시 주의하십시오.\n식후에 드십시오."
        )
        await self.amozaltan.save()

        data = (await self.get(self.matched_id)).json()

        assert data["drowsiness_label"] == "졸릴 수 있어요"
        assert data["drowsiness_lines"] == ["복용 후 졸음이 나타날 수 있으므로 운전 및 기계조작 시 주의하십시오."]

    async def test_no_drowsiness_badge(self):
        data = (await self.get(self.matched_id)).json()  # 주의사항이 비어 있음

        assert data["drowsiness_label"] is None
        assert data["drowsiness_lines"] == []

    async def test_unmatched_drug(self):
        """공공데이터에 없는 약: has_public_data false, 공공데이터 칸은 모두 null."""
        data = (await self.get(self.unmatched_id)).json()

        assert data["drug_id"] is None
        assert data["drug_name"] == "리바로정 2mg"
        assert data["has_public_data"] is False
        assert data["ingredient_name"] is None
        assert data["company"] is None
        assert data["image_url"] is None
        assert data["drug_info"] is None
        assert data["drowsiness_label"] is None
        assert data["drowsiness_lines"] == []

    # ---- 404 ----
    async def test_other_users_item_is_404(self):
        response = await self.get(self.matched_id, user=self.other)

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"
        assert response.json()["message"] == "약 정보를 찾을 수 없어요"

    async def test_missing_item_is_404(self):
        response = await self.get(999999)

        assert response.status_code == status.HTTP_404_NOT_FOUND
