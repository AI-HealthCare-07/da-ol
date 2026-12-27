"""진료 준비 질문 목록 API (명세 7-E, 2차, REQ-MED-015). 담당: 재경"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.visit_question import (
    VisitQuestionCreateRequest,
    VisitQuestionItemResponse,
    VisitQuestionListResponse,
    VisitQuestionUpdateRequest,
)
from app.models.enums import QuestionTarget
from app.models.users import User
from app.services import visit_question_service
from app.services.visit_question_service import VisitQuestionNotFoundError, VisitQuestionRuleError

visit_question_router = APIRouter(prefix="/visit-questions", tags=["visit-questions"])

NOT_FOUND_MESSAGE = "질문을 찾을 수 없어요"


@visit_question_router.get("", response_model=VisitQuestionListResponse, status_code=status.HTTP_200_OK)
async def get_visit_questions(
    user: Annotated[User, Depends(get_request_user)],
    target: Annotated[QuestionTarget | None, Query(description="hospital(병원) / pharmacy(약국), 생략 시 전체")] = None,
) -> VisitQuestionListResponse:
    """진료 준비 질문 목록 조회 (REQ-MED-015)."""
    return await visit_question_service.list_questions(None, user.id, target=target)


@visit_question_router.post("", response_model=VisitQuestionItemResponse, status_code=status.HTTP_201_CREATED)
async def create_visit_question(
    request: VisitQuestionCreateRequest,
    user: Annotated[User, Depends(get_request_user)],
) -> VisitQuestionItemResponse:
    """질문 직접 추가 또는 가이드·챗봇 '진료 준비에 추가' 버튼 저장 (REQ-MED-015)."""
    try:
        return await visit_question_service.create_question(None, user.id, request, user.name)
    except VisitQuestionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE) from None
    except VisitQuestionRuleError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": {exc.field: exc.message}},
        ) from None


@visit_question_router.patch("/{question_id}", response_model=VisitQuestionItemResponse, status_code=status.HTTP_200_OK)
async def update_visit_question(
    question_id: int,
    request: VisitQuestionUpdateRequest,
    user: Annotated[User, Depends(get_request_user)],
) -> VisitQuestionItemResponse:
    """병원/약국 이동, '물어봤어요' 체크, 답변 메모, 직접 작성 질문 수정 (REQ-MED-015)."""
    try:
        return await visit_question_service.update_question(None, user.id, question_id, request, user.name)
    except VisitQuestionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE) from None
    except VisitQuestionRuleError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": {exc.field: exc.message}},
        ) from None


@visit_question_router.delete("/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_visit_question(
    question_id: int,
    user: Annotated[User, Depends(get_request_user)],
) -> Response:
    """진료 준비 질문 삭제 (REQ-MED-015)."""
    try:
        await visit_question_service.delete_question(None, user.id, question_id)
    except VisitQuestionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
