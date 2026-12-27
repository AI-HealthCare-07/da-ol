"""만족도 평가 API (명세 7-B, 2차, REQ-GUIDE-008). 담당: 채민

- 다른 회원의 가이드·답변은 403이 아닌 404로 응답합니다(AGENTS.md 5장).
- 챗봇 답변 평가는 실제 챗봇(7-6)이 답변 행을 저장한 뒤부터 화면에서 씁니다.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.exceptions import AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.feedback import FeedbackRequest, FeedbackResponse
from app.models.users import User
from app.services import feedback_service
from app.services.feedback_service import FeedbackNotAllowedError, FeedbackTargetNotFoundError

feedback_router = APIRouter(tags=["feedbacks"])

GUIDE_NOT_FOUND = "가이드를 찾을 수 없어요"
ANSWER_NOT_FOUND = "답변을 찾을 수 없어요"


def not_found(message: str) -> AppError:
    return AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, message)


def not_allowed(message: str) -> AppError:
    return AppError(status.HTTP_409_CONFLICT, ErrorCode.FEEDBACK_NOT_ALLOWED, message)


@feedback_router.get("/guides/{guide_id}/feedback", response_model=FeedbackResponse)
async def get_guide_feedback(guide_id: int, user: Annotated[User, Depends(get_request_user)]) -> FeedbackResponse:
    """이 가이드에 내가 남긴 평가 (D-2). 없으면 모든 칸 null."""
    try:
        return await feedback_service.get_guide_feedback(user.id, guide_id)
    except FeedbackTargetNotFoundError:
        raise not_found(GUIDE_NOT_FOUND) from None


@feedback_router.put("/guides/{guide_id}/feedback", response_model=FeedbackResponse)
async def put_guide_feedback(
    guide_id: int, request: FeedbackRequest, user: Annotated[User, Depends(get_request_user)]
) -> FeedbackResponse:
    """이 가이드에 '도움됨 / 아쉬움' 남기기. 이미 있으면 덮어씁니다."""
    try:
        return await feedback_service.put_guide_feedback(user.id, guide_id, request, user.name)
    except FeedbackTargetNotFoundError:
        raise not_found(GUIDE_NOT_FOUND) from None
    except FeedbackNotAllowedError:
        raise not_allowed("가이드를 다 만든 뒤에 평가할 수 있어요") from None


@feedback_router.get("/chat/messages/{message_id}/feedback", response_model=FeedbackResponse)
async def get_chat_feedback(message_id: int, user: Annotated[User, Depends(get_request_user)]) -> FeedbackResponse:
    """이 챗봇 답변에 내가 남긴 평가 (F-1). 없으면 모든 칸 null."""
    try:
        return await feedback_service.get_chat_feedback(user.id, message_id)
    except FeedbackTargetNotFoundError:
        raise not_found(ANSWER_NOT_FOUND) from None


@feedback_router.put("/chat/messages/{message_id}/feedback", response_model=FeedbackResponse)
async def put_chat_feedback(
    message_id: int, request: FeedbackRequest, user: Annotated[User, Depends(get_request_user)]
) -> FeedbackResponse:
    """이 챗봇 답변에 '도움됨 / 아쉬움' 남기기. 이미 있으면 덮어씁니다."""
    try:
        return await feedback_service.put_chat_feedback(user.id, message_id, request, user.name)
    except FeedbackTargetNotFoundError:
        raise not_found(ANSWER_NOT_FOUND) from None
    except FeedbackNotAllowedError:
        raise not_allowed("답변이 끝난 뒤에 평가할 수 있어요") from None
