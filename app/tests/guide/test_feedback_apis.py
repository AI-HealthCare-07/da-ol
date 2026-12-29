"""만족도 평가 API (명세 7-B, REQ-GUIDE-008) 테스트. 테스트 DB를 사용합니다.

가이드: GET·PUT /guides/{guide_id}/feedback, 챗봇 답변: GET·PUT /chat/messages/{message_id}/feedback.
회원 1명이 대상 하나에 1행이고, 다시 누르면 덮어씁니다.
"""

from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.dtos.feedback import FeedbackRequest
from app.main import app
from app.models.chats import ChatMessage, ChatSession
from app.models.enums import (
    ChatMessageStatus,
    ChatRole,
    FeedbackTarget,
    GuideStatus,
    GuideType,
    PromptKind,
)
from app.models.feedbacks import Feedback
from app.models.guides import Guide, PromptVersion
from app.models.users import User
from app.tests.prescription.test_confirmed_prescription import create_seed_prescription

EMPTY = {"rating": None, "reason": None, "reason_text": None, "updated_at": None}


# ---- 요청 본문 검사 (DB 없음) ----
def test_reason_text_is_stripped_and_blank_becomes_none():
    assert FeedbackRequest(rating="not_helpful", reason="etc", reason_text="  작아요  ").reason_text == "작아요"
    assert FeedbackRequest(rating="not_helpful", reason="etc", reason_text="   ").reason_text is None


def test_helpful_cannot_have_reason():
    with pytest.raises(ValidationError):
        FeedbackRequest(rating="helpful", reason="hard_terms")


def test_reason_text_only_with_etc():
    with pytest.raises(ValidationError):
        FeedbackRequest(rating="not_helpful", reason="lack_info", reason_text="더 알려 주세요")


def test_reason_text_max_100():
    assert FeedbackRequest(rating="not_helpful", reason="etc", reason_text="가" * 100).reason_text == "가" * 100
    with pytest.raises(ValidationError):
        FeedbackRequest(rating="not_helpful", reason="etc", reason_text="가" * 101)


class FeedbackApiTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="8101", nickname="평가회원a1", is_profile_completed=True)
        self.other = await User.create(kakao_id="8102", nickname="다른회원b2", is_profile_completed=True)
        self.prompt = await PromptVersion.create(
            kind=PromptKind.GUIDE_MEDICATION, version="v-test", content="테스트", model="test"
        )
        rx = await create_seed_prescription(self.user, 1)
        self.guide = await Guide.create(
            user=self.user,
            prescription=rx,
            guide_type=GuideType.MEDICATION,
            status=GuideStatus.COMPLETED,
            prompt_version=self.prompt,
        )
        self.generating = await Guide.create(
            user=self.user, prescription=rx, guide_type=GuideType.LIFESTYLE, status=GuideStatus.GENERATING
        )
        self.session = await ChatSession.create(user=self.user)
        self.answer = await ChatMessage.create(
            session=self.session, role=ChatRole.ASSISTANT, content="답변", prompt_version=self.prompt
        )

    async def call(self, method: str, path: str, body: dict | None = None, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(
                method, f"/api/v1{path}", json=body, headers={"Authorization": f"Bearer {token}"}
            )

    def guide_url(self, guide: Guide | None = None) -> str:
        return f"/guides/{(guide or self.guide).id}/feedback"

    def chat_url(self, message: ChatMessage | None = None) -> str:
        return f"/chat/messages/{(message or self.answer).id}/feedback"

    # ---- 가이드 ----
    async def test_get_without_feedback_is_all_null(self):
        response = await self.call("GET", self.guide_url())

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == EMPTY

    async def test_put_saves_with_prompt_version_and_get_returns_it(self):
        response = await self.call("PUT", self.guide_url(), {"rating": "helpful"})

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert (body["rating"], body["reason"], body["reason_text"]) == ("helpful", None, None)
        assert body["updated_at"].endswith("+09:00")  # KST
        row = await Feedback.get(user_id=self.user.id, guide_id=self.guide.id)
        assert row.target_type == FeedbackTarget.GUIDE and row.chat_message_id is None
        assert row.prompt_version_id == self.prompt.id
        assert (await self.call("GET", self.guide_url())).json() == body

    async def test_put_again_overwrites_one_row(self):
        first = (await self.call("PUT", self.guide_url(), {"rating": "helpful"})).json()
        # 첫 평가를 하루 전으로 돌려 두고 다시 보냄 → updated_at이 새로 찍혀야 함 (update()는 auto_now를 안 채움, #260 리뷰)
        day_before = datetime.fromisoformat(first["updated_at"]) - timedelta(days=1)
        await Feedback.filter(user_id=self.user.id, guide_id=self.guide.id).update(updated_at=day_before)
        response = await self.call(
            "PUT", self.guide_url(), {"rating": "not_helpful", "reason": "etc", "reason_text": "글씨가 작아요"}
        )

        assert response.json()["rating"] == "not_helpful"
        assert datetime.fromisoformat(response.json()["updated_at"]) > datetime.fromisoformat(first["updated_at"])
        assert await Feedback.filter(user_id=self.user.id, guide_id=self.guide.id).count() == 1
        row = await Feedback.get(user_id=self.user.id, guide_id=self.guide.id)
        assert (row.reason, row.reason_text) == ("etc", "글씨가 작아요")

    async def test_reason_text_is_masked_before_saving(self):
        text = "주민번호 900101-1234567 적어요"
        response = await self.call(
            "PUT", self.guide_url(), {"rating": "not_helpful", "reason": "etc", "reason_text": text}
        )

        saved = (await Feedback.get(user_id=self.user.id, guide_id=self.guide.id)).reason_text
        assert "1234567" not in saved and "[주민번호]" in saved
        assert response.json()["reason_text"] == saved

    async def test_reason_text_masks_user_name(self):
        # 회원 이름은 이름표가 없어도 가림 (#299 후속)
        await User.filter(id=self.user.id).update(name="홍길동")
        response = await self.call(
            "PUT", self.chat_url(), {"rating": "not_helpful", "reason": "etc", "reason_text": "홍길동인데 답이 짧아요"}
        )

        assert response.json()["reason_text"] == "[이름]인데 답이 짧아요"

    async def test_other_users_guide_is_404(self):
        for method, body in (("GET", None), ("PUT", {"rating": "helpful"})):
            response = await self.call(method, self.guide_url(), body, user=self.other)
            assert response.status_code == status.HTTP_404_NOT_FOUND
            assert response.json()["code"] == "NOT_FOUND"
        assert await Feedback.all().count() == 0

    async def test_missing_guide_is_404(self):
        response = await self.call("PUT", "/guides/999999/feedback", {"rating": "helpful"})

        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_unfinished_guide_cannot_be_rated(self):
        for guide_status in (GuideStatus.GENERATING, GuideStatus.VERIFYING, GuideStatus.FAILED):
            await Guide.filter(id=self.generating.id).update(status=guide_status)
            response = await self.call("PUT", self.guide_url(self.generating), {"rating": "helpful"})
            assert response.status_code == status.HTTP_409_CONFLICT
            assert response.json()["code"] == "FEEDBACK_NOT_ALLOWED"
        # 조회는 상태와 상관없이 됨
        assert (await self.call("GET", self.guide_url(self.generating))).json() == EMPTY

    async def test_completed_with_replacements_can_be_rated(self):
        await Guide.filter(id=self.generating.id).update(status=GuideStatus.COMPLETED_WITH_REPLACEMENTS)

        response = await self.call("PUT", self.guide_url(self.generating), {"rating": "helpful"})

        assert response.status_code == status.HTTP_200_OK

    async def test_validation_error_names_the_field(self):
        response = await self.call("PUT", self.guide_url(), {"rating": "helpful", "reason": "hard_terms"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        body: dict[str, Any] = response.json()
        assert body["code"] == "VALIDATION_ERROR"
        assert body["fields"] == {"reason": "'아쉬움'을 골랐을 때만 사유를 고를 수 있어요"}

    # ---- 챗봇 답변 ----
    async def test_chat_answer_feedback_saved_separately_from_guide(self):
        await self.call("PUT", self.guide_url(), {"rating": "helpful"})
        response = await self.call("PUT", self.chat_url(), {"rating": "not_helpful", "reason": "inaccurate"})

        assert response.status_code == status.HTTP_200_OK
        row = await Feedback.get(user_id=self.user.id, chat_message_id=self.answer.id)
        assert row.target_type == FeedbackTarget.CHAT_MESSAGE and row.guide_id is None
        assert row.prompt_version_id == self.prompt.id
        assert (await self.call("GET", self.chat_url())).json()["reason"] == "inaccurate"
        assert await Feedback.all().count() == 2

    async def test_chat_question_row_other_user_and_deleted_session_are_404(self):
        question = await ChatMessage.create(session=self.session, role=ChatRole.USER, content="질문")
        assert (await self.call("PUT", self.chat_url(question), {"rating": "helpful"})).status_code == 404
        assert (await self.call("GET", self.chat_url(), user=self.other)).status_code == 404

        await ChatSession.filter(id=self.session.id).update(deleted_at=self.session.created_at)
        assert (await self.call("GET", self.chat_url())).status_code == 404

    async def test_unfinished_chat_answer_cannot_be_rated(self):
        for message_status in (ChatMessageStatus.STREAMING, ChatMessageStatus.FAILED):
            await ChatMessage.filter(id=self.answer.id).update(status=message_status)
            response = await self.call("PUT", self.chat_url(), {"rating": "helpful"})
            assert response.status_code == status.HTTP_409_CONFLICT
            assert response.json()["code"] == "FEEDBACK_NOT_ALLOWED"
