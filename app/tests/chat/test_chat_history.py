"""챗봇 이전 대화 API 테스트 (명세서 `7-5-1` ~ `7-5-3`, `REQ-CHAT-003`)를 수행합니다. 테스트 DB를 사용하고, LLM은 호출하지 않습니다."""

from contextlib import aclosing
from datetime import date, datetime, timedelta

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.exceptions import AppError
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.chats import ChatMessage, ChatSession
from app.models.enums import ChatMessageStatus, ChatMessageType, ChatRole
from app.models.users import User
from app.services import chat_service
from app.services.chat_guard import EMERGENCY_EVENTS, OUT_OF_SCOPE_EVENTS
from app.services.chat_history import notice_of
from app.services.chat_quota import count_daily_chat_usage

CORRECTION = "이 답변에는 처방과 다른 내용이 있을 수 있어요."


class TestChatHistory(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(
            kakao_id="history-1",
            nickname="이전대화",
            name="홍길동",
            birth_date=date(1958, 3, 1),
            is_profile_completed=True,
        )
        self.other = await User.create(
            kakao_id="history-2",
            nickname="다른회원",
            name="김철수",
            birth_date=date(1960, 5, 1),
            is_profile_completed=True,
        )
        self.now = datetime.now(config.TIMEZONE)

    async def call(self, method: str, path: str):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, f"/api/v1/chat{path}", headers={"Authorization": f"Bearer {token}"})

    async def add_turn(self, session: ChatSession, question: str, answer: str = "", **fields) -> ChatMessage:
        """질문 행과 답변 행을 저장하고 답변 행을 반환합니다."""
        await ChatMessage.create(session=session, role=ChatRole.USER, content=question)
        return await ChatMessage.create(session=session, role=ChatRole.ASSISTANT, content=answer, **fields)

    async def test_first_question_sets_title(self):
        session = await ChatSession.create(user=self.user)
        turn = await chat_service.start_message(
            session.id,
            self.user,
            "홍길동인데\n  가상정은   언제 먹어요? 아침 식후인가요",
            is_recommended_question=False,
        )
        await session.refresh_from_db()
        assert session.title == " ".join(turn.masked_content.split())[:20]
        assert "홍길동" not in session.title and "\n" not in session.title

        await ChatMessage.filter(id=turn.answer_id).update(status=ChatMessageStatus.COMPLETED)
        await chat_service.start_message(session.id, self.user, "저녁에 먹어도 돼요?", is_recommended_question=False)
        await session.refresh_from_db()
        assert session.title == " ".join(turn.masked_content.split())[:20]

    async def test_list_recent_first_without_empty_deleted_or_others(self):
        old = await ChatSession.create(user=self.user, title="첫 대화")
        new = await ChatSession.create(user=self.user, title="둘째 대화")
        await ChatSession.create(user=self.user)  # 질문 없이 열기만 한 대화방
        await ChatSession.create(user=self.user, title="지운 대화", deleted_at=self.now)
        await ChatSession.create(user=self.other, title="남의 대화")
        await ChatSession.filter(id=old.id).update(updated_at=self.now - timedelta(days=1))

        body = (await self.call("GET", "/sessions")).json()
        assert [item["session_id"] for item in body["items"]] == [new.id, old.id]
        assert (body["items"][0]["title"], body["total"]) == ("둘째 대화", 2)

        body = (await self.call("GET", "/sessions?page=2&size=1")).json()
        assert ([item["session_id"] for item in body["items"]], body["total"]) == ([old.id], 2)

    async def test_messages_with_notice_and_correction(self):
        session = await ChatSession.create(user=self.user, title="가상정 언제 먹어요?")
        await self.add_turn(session, "가상정 언제 먹어요?", "아침 식후에 드세요.", correction_note=CORRECTION)
        await self.add_turn(
            session,
            "약을 한꺼번에 많이 먹었어요",
            "지금 바로 연락해 주세요.",
            message_type=ChatMessageType.EMERGENCY_PHYSICAL,
        )
        diagnosis = OUT_OF_SCOPE_EVENTS["diagnosis"]
        await self.add_turn(session, "무슨 병이에요?", diagnosis["text"], message_type=ChatMessageType.OUT_OF_SCOPE)
        await self.add_turn(session, "다시 물어볼게요", status=ChatMessageStatus.FAILED)
        stale = await self.add_turn(session, "서버 재시작 전 질문", status=ChatMessageStatus.STREAMING)
        old = self.now - timedelta(seconds=chat_service.ANSWER_LOCK_SECONDS + 1)
        await ChatMessage.filter(id=stale.id).update(created_at=old)
        await self.add_turn(session, "답변 기다리는 중", status=ChatMessageStatus.STREAMING)

        response = await self.call("GET", f"/sessions/{session.id}/messages")
        assert response.status_code == status.HTTP_200_OK
        messages = response.json()["messages"]
        assert len(messages) == 11  # 60초 안의 답변 중(streaming) 행 제외
        assert [m["role"] for m in messages[:2]] == ["user", "assistant"]
        assert (messages[0]["notice"], messages[1]["correction_note"]) == (None, CORRECTION)
        assert messages[3]["notice"] == EMERGENCY_EVENTS["physical"]
        assert messages[5]["notice"] == diagnosis
        assert (messages[7]["status"], messages[7]["content"]) == ("failed", "")
        assert messages[9]["status"] == "failed"  # 60초가 지난 streaming 행
        assert messages[-1]["content"] == "답변 기다리는 중"

    async def test_emergency_notice_kept_after_disconnect(self):
        # 응급 안내 송출 직후 연결 종료로 답변 `failed`일 경우에도 이전 대화의 안내 카드 유지(신체 응급, 자해·자살 응급 관련 대화도 동일 적용)
        session = await ChatSession.create(user=self.user)
        for question in ("약을 한꺼번에 많이 먹었어요", "죽고 싶어요"):
            turn = await chat_service.start_message(session.id, self.user, question, is_recommended_question=False)
            async with aclosing(chat_service.stream_answer(turn, self.user, lambda: None)) as events:
                async for event, _ in events:
                    if event == "emergency":
                        break
        messages = (await self.call("GET", f"/sessions/{session.id}/messages")).json()["messages"]
        assert [(m["status"], m["notice"]) for m in messages[1::2]] == [
            ("failed", EMERGENCY_EVENTS["physical"]),
            ("failed", EMERGENCY_EVENTS["self_harm"]),
        ]

    async def test_notice_of(self):
        assert notice_of(ChatMessageType.EMERGENCY_SELF_HARM, "") == EMERGENCY_EVENTS["self_harm"]
        assert notice_of(ChatMessageType.OUT_OF_SCOPE, "바뀐 문구") == {"type": None, "text": "바뀐 문구"}
        assert notice_of(ChatMessageType.NORMAL, "가상정은 아침에 드세요.") is None

    async def test_deleted_or_others_session_is_404(self):
        deleted = await ChatSession.create(user=self.user, title="지운 대화", deleted_at=self.now)
        others = await ChatSession.create(user=self.other, title="남의 대화")
        for session in (deleted, others):
            assert (await self.call("GET", f"/sessions/{session.id}/messages")).status_code == status.HTTP_404_NOT_FOUND
            assert (await self.call("DELETE", f"/sessions/{session.id}")).status_code == status.HTTP_404_NOT_FOUND

    async def test_delete_session_keeps_quota(self):
        session = await ChatSession.create(user=self.user, title="지울 대화")
        await self.add_turn(session, "가상정 언제 먹어요?", "아침 식후에 드세요.")

        response = await self.call("DELETE", f"/sessions/{session.id}")
        assert response.status_code == status.HTTP_204_NO_CONTENT
        await session.refresh_from_db()
        assert session.deleted_at is not None
        assert (await self.call("GET", "/sessions")).json()["total"] == 0
        with self.assertRaises(AppError) as error:
            await chat_service.start_message(session.id, self.user, "또 물어볼게요", is_recommended_question=False)
        assert error.exception.status_code == status.HTTP_404_NOT_FOUND
        # 지운 대화방의 질문도 하루 사용량에 포함(CHAT-006)
        assert await count_daily_chat_usage(self.user.id) == 1
