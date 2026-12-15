"""진료 준비 질문 목록 요청·응답 모양 (명세 7-E, REQ-MED-015). 담당: 재경"""

import datetime as dt

from pydantic import BaseModel, Field, field_validator

from app.core.exceptions import UserMessageError
from app.models.enums import QuestionReason, QuestionSource, QuestionTarget


def _validate_non_empty_text(value: str, label: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise UserMessageError(f"{label} 내용을 입력해 주세요")
    return stripped


class VisitQuestionCreateRequest(BaseModel):
    source: QuestionSource = QuestionSource.MANUAL
    question_text: str = Field(min_length=1, max_length=200)
    target: QuestionTarget | None = None
    reason: QuestionReason | None = None
    prescription_id: int | None = None
    prescription_item_id: int | None = None
    guide_id: int | None = None
    chat_message_id: int | None = None

    @field_validator("question_text")
    @classmethod
    def check_question_text(cls, value: str) -> str:
        return _validate_non_empty_text(value, "질문")


class VisitQuestionUpdateRequest(BaseModel):
    question_text: str | None = Field(default=None, min_length=1, max_length=200)
    target: QuestionTarget | None = None
    is_asked: bool | None = None
    answer_memo: str | None = Field(default=None, max_length=500)

    @field_validator("question_text")
    @classmethod
    def check_question_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_non_empty_text(value, "질문")

    @field_validator("answer_memo")
    @classmethod
    def check_answer_memo(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class VisitQuestionItemResponse(BaseModel):
    id: int
    source: QuestionSource
    reason: QuestionReason
    reason_label: str
    question_text: str
    target: QuestionTarget
    prescription_id: int | None
    prescription_item_id: int | None
    drug_name: str | None
    hospital_name: str | None
    guide_id: int | None
    chat_message_id: int | None
    is_asked: bool
    answer_memo: str | None
    is_resolved: bool
    resolved_at: dt.datetime | None
    created_at: dt.datetime


class VisitQuestionListResponse(BaseModel):
    hospital_count: int
    pharmacy_count: int
    questions: list[VisitQuestionItemResponse]
