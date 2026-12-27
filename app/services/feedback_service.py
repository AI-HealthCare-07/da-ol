"""만족도 평가 (명세 7-B, REQ-GUIDE-008). 담당: 채민

가이드·챗봇 답변 하나에 회원 1명이 평가 1행을 남기고, 다시 누르면 덮어씁니다.
저장할 때 대상의 prompt_version_id를 같이 적어 프롬프트 버전별 만족도를 볼 수 있게 합니다.
'기타' 글은 저장 전에 mask_text()로 개인정보를 가립니다(NFR-004). 회원 이름(User.name)은 이름표가 없어도 마스킹합니다(2차).
"""

from __future__ import annotations

from datetime import datetime

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.core import config
from app.dtos.feedback import REASON_TEXT_MAX, FeedbackRequest, FeedbackResponse
from app.models.chats import ChatMessage
from app.models.enums import ChatMessageStatus, ChatRole, FeedbackTarget, GuideStatus
from app.models.feedbacks import Feedback
from app.models.guides import Guide
from app.services.text_rules import mask_text

RATABLE_GUIDE_STATUSES = (GuideStatus.COMPLETED, GuideStatus.COMPLETED_WITH_REPLACEMENTS)


class FeedbackTargetNotFoundError(Exception):
    """없는 대상이거나 다른 회원의 대상 → 404"""


class FeedbackNotAllowedError(Exception):
    """아직 평가할 수 없는 상태(만드는 중·실패) → 409"""


def to_response(row: Feedback | None) -> FeedbackResponse:
    if row is None:
        return FeedbackResponse()
    return FeedbackResponse(
        rating=row.rating,
        reason=row.reason,
        reason_text=row.reason_text,
        updated_at=row.updated_at.astimezone(config.TIMEZONE),
    )


def masked_reason_text(text: str | None, user_name: str | None = None) -> str | None:
    """가리면 '[이름]'처럼 글자가 늘 수 있어 칸 길이에 맞춰 자릅니다."""
    return mask_text(text, user_name)[:REASON_TEXT_MAX] if text else None


# ---- 대상 찾기 ----
async def _own_guide(user_id: int, guide_id: int) -> Guide:
    guide = await Guide.get_or_none(id=guide_id, user_id=user_id)
    if guide is None:
        raise FeedbackTargetNotFoundError
    return guide


async def _own_answer(user_id: int, message_id: int) -> ChatMessage:
    message = await ChatMessage.get_or_none(
        id=message_id,
        role=ChatRole.ASSISTANT,
        session__user_id=user_id,
        session__deleted_at__isnull=True,
    )
    if message is None:
        raise FeedbackTargetNotFoundError
    return message


# ---- 저장 (1행 덮어쓰기) ----
async def _upsert(user_id: int, target: FeedbackTarget, target_field: str, target_id: int, values: dict) -> Feedback:
    """동시에 두 번 눌러 둘 다 새로 만들려 하면 유일 제약에 걸린 쪽이 덮어쓰기로 다시 합니다."""
    lookup = {"user_id": user_id, target_field: target_id}
    for _ in range(2):
        async with in_transaction():
            updated = await Feedback.filter(**lookup).update(**values)
            if updated:
                return await Feedback.get(**lookup)
            try:
                async with in_transaction():
                    return await Feedback.create(target_type=target, **lookup, **values)
            except IntegrityError:
                continue
    return await Feedback.get(**lookup)


def _values(request: FeedbackRequest, prompt_version_id: int | None, user_name: str | None) -> dict:
    return {
        "rating": request.rating,
        "reason": request.reason,
        "reason_text": masked_reason_text(request.reason_text, user_name),
        "prompt_version_id": prompt_version_id,
        "updated_at": datetime.now(config.TIMEZONE),  # update()는 auto_now를 채우지 않음 (#260 리뷰)
    }


# ---- 가이드 ----
async def get_guide_feedback(user_id: int, guide_id: int) -> FeedbackResponse:
    await _own_guide(user_id, guide_id)
    return to_response(await Feedback.get_or_none(user_id=user_id, guide_id=guide_id))


async def put_guide_feedback(
    user_id: int, guide_id: int, request: FeedbackRequest, user_name: str | None = None
) -> FeedbackResponse:
    guide = await _own_guide(user_id, guide_id)
    if guide.status not in RATABLE_GUIDE_STATUSES:
        raise FeedbackNotAllowedError
    values = _values(request, guide.prompt_version_id, user_name)  # type: ignore[attr-defined]
    return to_response(await _upsert(user_id, FeedbackTarget.GUIDE, "guide_id", guide_id, values))


# ---- 챗봇 답변 ----
async def get_chat_feedback(user_id: int, message_id: int) -> FeedbackResponse:
    await _own_answer(user_id, message_id)
    return to_response(await Feedback.get_or_none(user_id=user_id, chat_message_id=message_id))


async def put_chat_feedback(
    user_id: int, message_id: int, request: FeedbackRequest, user_name: str | None = None
) -> FeedbackResponse:
    message = await _own_answer(user_id, message_id)
    if message.status != ChatMessageStatus.COMPLETED:
        raise FeedbackNotAllowedError
    values = _values(request, message.prompt_version_id, user_name)  # type: ignore[attr-defined]
    return to_response(await _upsert(user_id, FeedbackTarget.CHAT_MESSAGE, "chat_message_id", message_id, values))
