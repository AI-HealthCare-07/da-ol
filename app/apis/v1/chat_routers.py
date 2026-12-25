"""7장 챗봇 API. 명세서 7-4 ~ 7-6.

- 모든 API에 로그인·추가 정보 입력 확인(Depends(get_request_user))을 붙였습니다.
- 7-4 추천 질문은 아직 가짜 응답입니다.
- POST /sessions/{session_id}/messages 는 스트림을 열기 전에 하루 50회 제한(CHAT-006), 대화방(404), 답변 중(409)을 먼저 검사합니다.
  한도를 초과해도 응급 표현이 있으면 119·109 안내만 송출합니다(LLM 미호출, 사용량 제외).
- 질문 처리 순서는 app/services/chat_service.py에 있습니다.
- `7-5-1` ~ `7-5-3` 이전 대화 목록·내용·지우기(2차, `CHAT-003`)는 `app/services/chat_history.py`에 있습니다.
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints

from app.apis.v1.examples import guide_chat_examples as examples
from app.core import config
from app.core.exceptions import AppError
from app.core.llm.client import LlmClient, get_llm_client
from app.dependencies.security import get_request_user
from app.models.users import User
from app.services import chat_history, chat_service
from app.services.chat_quota import ensure_daily_chat_quota
from app.services.demo_limits import check_demo_llm_budget, daily_chat_limit

chat_router = APIRouter(prefix="/chat", tags=["chat"])


class ChatMessageRequest(BaseModel):
    # 앞뒤 공백 제거 후 1~500자(명세 7-6, 공백만 보낸 질문은 빈 대화방 제목 방지 위해 422)
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    is_recommended_question: bool = False


async def get_chat_quota_checker() -> Callable[..., Awaitable[int]]:
    """회원별 하루 50회 챗봇 사용량 검증 함수를 반환합니다(테스트에서 교체 가능)."""
    return ensure_daily_chat_quota


async def get_chat_llm() -> Callable[[], LlmClient]:
    """앱 전체 공용 `LlmClient`를 생성하는 함수를 반환합니다(테스트에서 테스트 대역으로 교체 가능).

    LLM 답변 직전에만 호출하므로 API 키가 없어도 404·409·응급·범위 밖 안내는 동작합니다.
    """
    return get_llm_client


def sse(event: str, data: dict) -> str:
    """SSE 프레임 1건 생성 (event 행, data 행, 구분용 빈 행)"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def sse_stream(events: AsyncIterator[tuple[str, dict[str, Any]]]) -> AsyncIterator[str]:
    """(event, data) 스트림을 SSE 프레임으로 변환하며, 연결 종료 시 이벤트 스트림을 닫아 LLM 호출을 중단합니다."""
    try:
        async for event, data in events:
            yield sse(event, data)
    finally:
        await events.aclose()


@chat_router.get("/suggestions", status_code=status.HTTP_200_OK)
async def get_suggestions(_user: Annotated[User, Depends(get_request_user)]) -> dict:
    """7-4 추천 질문 3개(가짜 응답)."""
    return examples.CHAT_SUGGESTIONS


@chat_router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(user: Annotated[User, Depends(get_request_user)]) -> dict:
    """7-5 새 대화방."""
    session = await chat_service.create_session(user.id)
    return {"session_id": session.id, "created_at": session.created_at}


@chat_router.get("/sessions", status_code=status.HTTP_200_OK)
async def list_sessions(
    user: Annotated[User, Depends(get_request_user)],
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """7-5-1 이전 대화 목록 (CHAT-003)."""
    return await chat_history.list_sessions(user.id, page=page, size=size)


@chat_router.get("/sessions/{session_id}/messages", status_code=status.HTTP_200_OK)
async def get_messages(session_id: int, user: Annotated[User, Depends(get_request_user)]) -> dict[str, Any]:
    """7-5-2 이전 대화 내용 (CHAT-003)."""
    return await chat_history.get_messages(user.id, session_id)


@chat_router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(session_id: int, user: Annotated[User, Depends(get_request_user)]) -> Response:
    """7-5-3 대화 지우기 (CHAT-003)."""
    await chat_history.delete_session(user.id, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@chat_router.post("/sessions/{session_id}/messages")
async def send_message(
    session_id: int,
    request: ChatMessageRequest,
    user: Annotated[User, Depends(get_request_user)],
    check_quota: Annotated[Callable[..., Awaitable[int]], Depends(get_chat_quota_checker)],
    get_llm: Annotated[Callable[[], LlmClient], Depends(get_chat_llm)],
) -> StreamingResponse:
    """7-6 질문 전송: 일일 한도(50회)·대화방·응답 진행 여부 검증 후 답변을 SSE(text/event-stream)로 스트리밍합니다."""
    await chat_service.fail_stale_answers(
        user.id
    )  # 60초를 초과해 미완료된 답변의 질문을 한도 검사 전에 사용량에서 제외
    notice_only = False
    try:
        await check_quota(user.id, limit=daily_chat_limit(user))  # 데모 회원은 10회(USER-014)
        await check_demo_llm_budget(user, datetime.now(config.TIMEZONE))  # 데모 전체 하루 AI 상한(USER-014)
    except AppError:
        if not chat_service.is_emergency(user, request.content):
            raise
        notice_only = True  # 한도를 넘은 응급 질문: 119·109 안내만 송출(#261 리뷰)
    turn = await chat_service.start_message(
        session_id,
        user,
        request.content,
        is_recommended_question=request.is_recommended_question,
        notice_only=notice_only,
    )
    events = chat_service.stream_answer(turn, user, get_llm)
    return StreamingResponse(sse_stream(events), media_type="text/event-stream")
