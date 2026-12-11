"""만족도 평가 요청·응답 모양 (명세 7-B, REQ-GUIDE-008). 담당: 채민"""

from datetime import datetime

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from app.core.exceptions import UserMessageError
from app.models.enums import FeedbackRating, FeedbackReason

REASON_TEXT_MAX = 100


class FeedbackRequest(BaseModel):
    """PUT 본문. 칸 순서대로 검사하므로 rating → reason → reason_text 순서를 바꾸지 않습니다."""

    rating: FeedbackRating
    reason: FeedbackReason | None = Field(default=None, validate_default=True)
    reason_text: str | None = Field(default=None, validate_default=True)

    @field_validator("reason")
    @classmethod
    def reason_only_when_not_helpful(cls, v: FeedbackReason | None, info: ValidationInfo) -> FeedbackReason | None:
        if v is not None and info.data.get("rating") == FeedbackRating.HELPFUL:
            raise UserMessageError("'아쉬움'을 골랐을 때만 사유를 고를 수 있어요")
        return v

    @field_validator("reason_text")
    @classmethod
    def reason_text_only_with_etc(cls, v: str | None, info: ValidationInfo) -> str | None:
        v = (v or "").strip() or None
        if v is None:
            return None
        if info.data.get("reason") != FeedbackReason.ETC:
            raise UserMessageError("'기타'를 골랐을 때만 적을 수 있어요")
        if len(v) > REASON_TEXT_MAX:
            raise UserMessageError(f"{REASON_TEXT_MAX}자까지 적을 수 있어요")
        return v


class FeedbackResponse(BaseModel):
    """GET·PUT 응답. 아직 평가가 없으면 네 칸 모두 null."""

    rating: FeedbackRating | None = None
    reason: FeedbackReason | None = None
    reason_text: str | None = None
    updated_at: datetime | None = None  # KST
