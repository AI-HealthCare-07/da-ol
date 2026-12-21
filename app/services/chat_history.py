"""챗봇 이전 대화 조회·삭제(`API` 명세서 `7-5-1`~`7-5-3`, `REQ-CHAT-003`)를 처리합니다.

- `list_sessions(user_id, ...)`: `7-5-1` 제목이 있는(질문을 `1`회 이상 전송한) 대화방을 최근 대화순으로 반환합니다.
- `get_messages(user_id, session_id)`: `7-5-2` 질문·답변을 오래된 순서로 반환하며, 응답 진행 중(`streaming`) 레코드는 제외합니다.
  `60`초가 지난 `streaming` 레코드(서버 재시작 등)는 `failed`로 반환합니다.
- `delete_session(user_id, session_id)`: `7-5-3` `deleted_at`만 기록하고 메시지 레코드는 유지하여 일일 사용량(`REQ-CHAT-006`) 집계에 포함합니다.
- 응급·범위 밖 안내(`notice`)는 `message_type`과 `chat_guard` 고정 문구로 구성하며, 출처(`sources`)는 저장하지 않으므로 반환하지 않습니다.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import status

from app.core import config
from app.core.exceptions import AppError, ErrorCode
from app.models.chats import ChatMessage, ChatSession
from app.models.enums import ChatMessageStatus, ChatMessageType
from app.services.chat_guard import EMERGENCY_EVENTS, OUT_OF_SCOPE_EVENTS
from app.services.chat_service import ANSWER_LOCK_SECONDS, EMERGENCY_TYPES, SESSION_NOT_FOUND_MESSAGE

# 응급 안내 행의 message_type → 7-6 emergency 이벤트 종류
EMERGENCY_KINDS = {message_type: kind for kind, message_type in EMERGENCY_TYPES.items()}


async def list_sessions(user_id: int, *, page: int, size: int) -> dict[str, Any]:
    """7-5-1 이전 대화 목록. 질문 없이 열기만 한 대화방(제목 없음)과 삭제한 대화방은 제외합니다."""
    query = ChatSession.filter(user_id=user_id, deleted_at__isnull=True, title__isnull=False)
    total = await query.count()
    sessions = await query.order_by("-updated_at", "-id").offset((page - 1) * size).limit(size)
    items = [
        {"session_id": s.id, "title": s.title, "updated_at": s.updated_at.astimezone(config.TIMEZONE)} for s in sessions
    ]
    return {"items": items, "page": page, "size": size, "total": total}


async def get_messages(user_id: int, session_id: int) -> dict[str, Any]:
    """7-5-2 이전 대화 내용. 없는 대화방·다른 회원의 대화방·삭제한 대화방이면 404 `NOT_FOUND`."""
    session = await _own_session(user_id, session_id)
    expired = datetime.now(config.TIMEZONE) - timedelta(seconds=ANSWER_LOCK_SECONDS)
    rows = await ChatMessage.filter(session_id=session.id).order_by("id")
    rows = [row for row in rows if row.status != ChatMessageStatus.STREAMING or row.created_at <= expired]
    return {"session_id": session.id, "title": session.title, "messages": [_message(row) for row in rows]}


async def delete_session(user_id: int, session_id: int, *, now: datetime | None = None) -> None:
    """7-5-3 대화 삭제. 이미 삭제한 대화방도 404 `NOT_FOUND`."""
    deleted = await ChatSession.filter(id=session_id, user_id=user_id, deleted_at__isnull=True).update(
        deleted_at=now or datetime.now(config.TIMEZONE)
    )
    if not deleted:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, SESSION_NOT_FOUND_MESSAGE)


def notice_of(message_type: ChatMessageType, content: str) -> dict[str, str | None] | None:
    """응급·범위 밖 안내 카드를 7-6 이벤트 data 형식으로 반환합니다. 그 밖의 행은 None.

    범위 밖 종류는 저장된 문구로 판별합니다. 문구 변경으로 판별하지 못하면 `type`은 None으로 처리합니다.
    """
    if message_type in EMERGENCY_KINDS:
        return dict(EMERGENCY_EVENTS[EMERGENCY_KINDS[message_type]])
    if message_type == ChatMessageType.OUT_OF_SCOPE:
        kind = next((k for k, event in OUT_OF_SCOPE_EVENTS.items() if event["text"] == content), None)
        return {"type": kind, "text": content}
    return None


async def _own_session(user_id: int, session_id: int) -> ChatSession:
    session = await ChatSession.get_or_none(id=session_id, user_id=user_id, deleted_at__isnull=True)
    if session is None:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, SESSION_NOT_FOUND_MESSAGE)
    return session


def _message(row: ChatMessage) -> dict[str, Any]:
    return {
        "message_id": row.id,
        "role": row.role,
        "message_type": row.message_type,
        "status": ChatMessageStatus.FAILED if row.status == ChatMessageStatus.STREAMING else row.status,
        "content": row.content,
        "notice": notice_of(row.message_type, row.content),
        "correction_note": row.correction_note,
        "created_at": row.created_at.astimezone(config.TIMEZONE),
    }
