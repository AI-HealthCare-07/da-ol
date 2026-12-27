"""챗봇 일일 사용량 제한 및 차감 규칙 (명세 7-6, REQ-CHAT-006). 담당: 재경

- 회원 1인당 하루(KST 00:00 초기화) 최대 50회까지 질문할 수 있습니다(추천 질문 버튼 클릭 포함).
- 응급 안내(emergency_physical, emergency_self_harm), 범위 밖 안내(out_of_scope),
  답변 생성 실패(status=failed)는 하루 사용량에서 차감하지 않습니다(counts_toward_quota=False).
- 대화방을 삭제(deleted_at)해도 이미 사용한 오늘 횟수는 그대로 유지됩니다.
"""

from datetime import datetime

from fastapi import status
from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.core.exceptions import AppError, ErrorCode
from app.core.utils.kst import kst_day_start
from app.models.chats import ChatMessage
from app.models.enums import ChatMessageStatus, ChatMessageType, ChatRole

DAILY_CHAT_LIMIT = 50
CHAT_RATE_LIMIT_MESSAGE = "오늘 사용량을 모두 사용했어요. 내일 다시 이용해 주세요"

NON_QUOTA_MESSAGE_TYPES: frozenset[ChatMessageType] = frozenset(
    {
        ChatMessageType.EMERGENCY_PHYSICAL,
        ChatMessageType.EMERGENCY_SELF_HARM,
        ChatMessageType.OUT_OF_SCOPE,
    }
)


def should_count_toward_quota(message_type: ChatMessageType, msg_status: ChatMessageStatus) -> bool:
    """응답 유형·상태를 기준으로 해당 질문이 하루 50회 사용량에 포함되는지 판별합니다."""
    if msg_status == ChatMessageStatus.FAILED:
        return False
    return message_type not in NON_QUOTA_MESSAGE_TYPES


async def count_daily_chat_usage(
    user_id: int,
    *,
    now: datetime | None = None,
    conn: BaseDBAsyncClient | None = None,
) -> int:
    """오늘(KST 00:00 이후) 회원이 사용한 챗봇 질문 횟수(차감 대상만)를 반환합니다."""
    current = (now or datetime.now(config.TIMEZONE)).astimezone(config.TIMEZONE)
    day_start = kst_day_start(current)
    query = ChatMessage.filter(
        session__user_id=user_id,
        role=ChatRole.USER,
        counts_toward_quota=True,
        created_at__gte=day_start,
    )
    if conn is not None:
        query = query.using_db(conn)
    return await query.count()


async def ensure_daily_chat_quota(
    user_id: int,
    *,
    limit: int = DAILY_CHAT_LIMIT,
    now: datetime | None = None,
    conn: BaseDBAsyncClient | None = None,
) -> int:
    """오늘 사용량이 `limit`(기본 50회, 데모 회원 10회) 이상이면 429 RATE_LIMITED를 발생시키고, 아니면 남은 횟수를 반환합니다."""
    # 잠금 없이 세므로 여러 대화방에서 동시에 보내면 한도를 몇 개 넘을 수 있음(비용 제한용이라 허용, #261 리뷰)
    used = await count_daily_chat_usage(user_id, now=now, conn=conn)
    if used >= limit:
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            ErrorCode.RATE_LIMITED,
            CHAT_RATE_LIMIT_MESSAGE,
        )
    return limit - used


async def exclude_message_from_quota(
    message_id: int,
    *,
    conn: BaseDBAsyncClient | None = None,
) -> None:
    """응급·범위 밖·답변 실패로 끝난 회원 질문 행의 counts_toward_quota를 False로 내립니다."""
    query = ChatMessage.filter(id=message_id)
    if conn is not None:
        query = query.using_db(conn)
    await query.update(counts_toward_quota=False)
