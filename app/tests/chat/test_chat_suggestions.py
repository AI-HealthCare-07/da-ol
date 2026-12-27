"""7-4 추천 질문 테스트 (REQ-CHAT-001)를 수행합니다. 테스트 DB를 사용하며 LLM은 호출하지 않습니다."""

from datetime import date, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.drugs import Drug
from app.models.enums import DrugDataSource, PrescriptionSource
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import User
from app.services.chat_guard import detect_emergency, detect_out_of_scope
from app.services.chat_suggestions import COMMON_QUESTION, DEFAULT_QUESTIONS, DRUG_QUESTIONS
from app.tests.clock import default_routine_today


@pytest.mark.parametrize(
    "text", [*(q.format(name="가상정") for q in DRUG_QUESTIONS), COMMON_QUESTION, *DEFAULT_QUESTIONS]
)
def test_questions_pass_guard(text: str) -> None:
    # 추천 질문을 눌렀을 때 응급·범위 밖 안내가 나오지 않는지
    assert detect_emergency(text) is None
    assert detect_out_of_scope(text) is None


class TestChatSuggestions(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await self.create_user("suggestion-1")

    async def create_user(self, kakao_id: str) -> User:
        return await User.create(
            kakao_id=kakao_id, nickname=kakao_id, name="홍길동", birth_date=date(1958, 3, 1), is_profile_completed=True
        )

    async def add_item(
        self,
        name: str,
        *,
        linked: bool = True,
        is_oral: bool | None = True,
        start_offset: int = 0,
        total_days: int = 30,
        user: User | None = None,
    ) -> None:
        """약 1개를 처방 1건으로 저장합니다. linked=False면 공공데이터와 연결되지 않은 약입니다."""
        drug = None
        if linked:
            drug = await Drug.create(
                item_seq=str(200000001 + await Drug.all().count()), item_name=name, item_name_norm=name, is_oral=is_oral,
                data_fetched_at=date(2026, 12, 1), data_source=DrugDataSource.EASY_DRUG,
            )  # fmt: skip
        prescription = await Prescription.create(user=user or self.user, source=PrescriptionSource.MANUAL)
        await PrescriptionItem.create(
            prescription=prescription, drug=drug, drug_name_raw=name, dose_text="1정", times_per_day=1,
            start_date=default_routine_today() + timedelta(days=start_offset), total_days=total_days,
        )  # fmt: skip

    async def questions(self) -> list[tuple[str, str | None]]:
        """7-4를 호출하고 (질문, 약 이름) 목록을 반환합니다."""
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/chat/suggestions", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == status.HTTP_200_OK
        return [(q["text"], q["drug_name"]) for q in response.json()["questions"]]

    async def test_two_drugs(self):
        await self.add_item("가상정5밀리그램(가상성분염산염)")
        await self.add_item("다올캡슐[수출명:다올캅셀]")
        await self.add_item("셋째정")
        assert await self.questions() == [
            ("가상정5밀리그램 먹고 술 마셔도 되나요?", "가상정5밀리그램"),
            ("다올캡슐 식전에 먹어도 되나요?", "다올캡슐"),
            (COMMON_QUESTION, None),
        ]

    async def test_same_drug_twice_uses_one_name(self):
        await self.add_item("가상정")
        await self.add_item("가상정")
        assert [name for _, name in await self.questions()] == ["가상정", "가상정", None]
        await self.add_item("다올캡슐")
        assert [name for _, name in await self.questions()] == ["가상정", "다올캡슐", None]

    async def test_no_drug_returns_default(self):
        assert await self.questions() == [(text, None) for text in DEFAULT_QUESTIONS]

    async def test_excluded_drugs_return_default(self):
        await self.add_item("끝난정", start_offset=-30, total_days=30)  # 종료일 어제
        await self.add_item("미연결정", linked=False)
        await self.add_item("가상점안액")  # is_oral이 True여도 이름으로 제외
        await self.add_item("가상질정", is_oral=None)  # 먹는 약인지 분명하지 않음 (#375 리뷰)
        await self.add_item("남의정", user=await self.create_user("suggestion-2"))
        assert await self.questions() == [(text, None) for text in DEFAULT_QUESTIONS]

    async def test_last_day_and_future_drugs_are_included(self):
        await self.add_item("오늘끝정", start_offset=-29, total_days=30)  # 종료일 오늘
        await self.add_item("내일시작정", start_offset=1)
        assert [name for _, name in await self.questions()] == ["오늘끝정", "내일시작정", None]
