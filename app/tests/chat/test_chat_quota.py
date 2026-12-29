"""챗봇 하루 50회 사용량 제한(REQ-CHAT-006) 테스트."""

from datetime import datetime, timedelta

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.exceptions import AppError, ErrorCode
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.chats import ChatMessage, ChatSession
from app.models.enums import ChatMessageStatus, ChatMessageType, ChatRole
from app.models.users import User
from app.services.chat_quota import (
    CHAT_RATE_LIMIT_MESSAGE,
    DAILY_CHAT_LIMIT,
    count_daily_chat_usage,
    ensure_daily_chat_quota,
    exclude_message_from_quota,
    should_count_toward_quota,
)

KST = config.TIMEZONE
NOW = datetime(2026, 12, 11, 14, 0, tzinfo=KST)


def test_should_count_toward_quota_rules() -> None:
    """정상 답변만 차감되고, 응급·범위 밖·실패는 차감하지 않습니다."""
    assert should_count_toward_quota(ChatMessageType.NORMAL, ChatMessageStatus.COMPLETED) is True
    assert should_count_toward_quota(ChatMessageType.EMERGENCY_PHYSICAL, ChatMessageStatus.COMPLETED) is False
    assert should_count_toward_quota(ChatMessageType.EMERGENCY_SELF_HARM, ChatMessageStatus.COMPLETED) is False
    assert should_count_toward_quota(ChatMessageType.OUT_OF_SCOPE, ChatMessageStatus.COMPLETED) is False
    assert should_count_toward_quota(ChatMessageType.NORMAL, ChatMessageStatus.FAILED) is False


class ChatQuotaTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-chat-quota", nickname="챗봇테스터", is_profile_completed=True)
        self.other = await User.create(kakao_id="kakao-chat-other", nickname="다른회원", is_profile_completed=True)
        self.session = await ChatSession.create(user=self.user)
        self.other_session = await ChatSession.create(user=self.other)

    async def add_user_messages(
        self,
        count: int,
        *,
        session: ChatSession | None = None,
        created_at: datetime = NOW,
        counts_toward_quota: bool = True,
        is_recommended_question: bool = False,
        role: ChatRole = ChatRole.USER,
    ) -> list[ChatMessage]:
        target = session or self.session
        created: list[ChatMessage] = []
        for i in range(count):
            msg = await ChatMessage.create(
                session=target,
                role=role,
                content=f"질문 {i}",
                counts_toward_quota=counts_toward_quota,
                is_recommended_question=is_recommended_question,
            )
            await ChatMessage.filter(id=msg.id).update(created_at=created_at)
            created.append(msg)
        return created

    async def test_counts_only_today_user_quota_messages(self) -> None:
        """오늘(KST) 사용자 질문 중 차감 대상(추천 질문 포함)만 세고, 어제·어시스턴트·미차감은 제외합니다."""
        await self.add_user_messages(3, created_at=NOW)
        await self.add_user_messages(2, created_at=NOW, is_recommended_question=True)
        await self.add_user_messages(4, created_at=NOW, counts_toward_quota=False)  # 응급·범위 밖·실패
        await self.add_user_messages(5, created_at=NOW, role=ChatRole.ASSISTANT)  # AI 답변
        await self.add_user_messages(6, created_at=NOW - timedelta(days=1))  # 어제 기록
        await self.add_user_messages(7, session=self.other_session, created_at=NOW)  # 다른 회원

        assert await count_daily_chat_usage(self.user.id, now=NOW) == 5

    async def test_soft_deleted_session_still_counts_toward_quota(self) -> None:
        """대화방을 삭제해도 오늘 이미 보낸 질문 횟수는 그대로 유지됩니다."""
        deleted_session = await ChatSession.create(user=self.user, deleted_at=NOW)
        await self.add_user_messages(10, session=deleted_session, created_at=NOW)

        assert await count_daily_chat_usage(self.user.id, now=NOW) == 10

    async def test_exclude_message_from_quota_updates_flag(self) -> None:
        """생성 실패나 범위 밖 판정 시 해당 질문 행을 사용량에서 제외할 수 있습니다."""
        [msg] = await self.add_user_messages(1, created_at=NOW)
        assert await count_daily_chat_usage(self.user.id, now=NOW) == 1

        await exclude_message_from_quota(msg.id)
        assert await count_daily_chat_usage(self.user.id, now=NOW) == 0

    async def test_ensure_quota_allows_49_and_blocks_50(self) -> None:
        """49회까지는 허용하고, 50회째부터 429 RATE_LIMITED를 발생시킵니다."""
        await self.add_user_messages(DAILY_CHAT_LIMIT - 1, created_at=NOW)
        assert await ensure_daily_chat_quota(self.user.id, now=NOW) == 1

        await self.add_user_messages(1, created_at=NOW)
        with self.assertRaises(AppError) as ctx:
            await ensure_daily_chat_quota(self.user.id, now=NOW)

        assert ctx.exception.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert ctx.exception.code == ErrorCode.RATE_LIMITED
        assert ctx.exception.message == CHAT_RATE_LIMIT_MESSAGE

    async def test_api_returns_429_before_opening_stream_when_limit_reached(self) -> None:
        """실제 API 호출 시 오늘 50회를 채운 회원은 SSE 스트림 대신 429 JSON을 받습니다."""
        token = AccessToken.for_user(self.user)
        headers = {"Authorization": f"Bearer {token}"}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await self.add_user_messages(DAILY_CHAT_LIMIT - 1, created_at=datetime.now(KST))
            ok_resp = await client.post(
                f"/api/v1/chat/sessions/{self.session.id}/messages",
                json={"content": "50번째 질문"},
                headers=headers,
            )
            assert ok_resp.status_code == status.HTTP_200_OK

            await self.add_user_messages(1, created_at=datetime.now(KST))
            blocked_resp = await client.post(
                f"/api/v1/chat/sessions/{self.session.id}/messages",
                json={"content": "51번째 질문"},
                headers=headers,
            )

        assert blocked_resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert blocked_resp.json() == {
            "code": "RATE_LIMITED",
            "message": CHAT_RATE_LIMIT_MESSAGE,
        }
