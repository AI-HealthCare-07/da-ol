"""7장 챗봇 API (가짜 응답 + CHAT-006 일일 사용량 제한). 명세서 7-4 ~ 7-6.

- 아직 DB·AI와 연결하지 않았습니다. 프론트가 화면을 먼저 붙일 수 있게 하려는 임시 API예요.
- 모든 API에 로그인·추가 정보 입력 확인(Depends(get_request_user))을 붙였습니다.
- POST /sessions/{session_id}/messages 는 스트림을 열기 전에 하루 50회 제한(CHAT-006)을 먼저 검사합니다.
- mock_case는 가짜 응답 전용 값입니다. 실제 구현에서는 지웁니다.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.apis.v1.examples import guide_chat_examples as examples
from app.dependencies.security import get_request_user
from app.models.users import User
from app.services.chat_quota import ensure_daily_chat_quota
from app.services.text_rules import mask_text

chat_router = APIRouter(prefix="/chat", tags=["chat (가짜 응답)"])


class ChatMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=500)
    is_recommended_question: bool = False


async def get_chat_quota_checker() -> Callable[[int], Awaitable[int]]:
    """회원별 하루 50회 챗봇 사용량 검사 함수를 반환합니다(테스트에서 교체 가능)."""
    return ensure_daily_chat_quota


def sse(event: str, data: dict) -> str:
    """SSE 한 덩어리: 'event: 이름' 줄, 'data: JSON' 줄, 빈 줄."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@chat_router.get("/suggestions", status_code=status.HTTP_200_OK)
async def get_suggestions(_user: Annotated[User, Depends(get_request_user)]) -> dict:
    """7-4 추천 질문 3개."""
    return examples.CHAT_SUGGESTIONS


@chat_router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(_user: Annotated[User, Depends(get_request_user)]) -> dict:
    """7-5 새 대화방."""
    return examples.CHAT_SESSION


@chat_router.post("/sessions/{session_id}/messages")
async def send_message(
    session_id: int,
    request: ChatMessageRequest,
    user: Annotated[User, Depends(get_request_user)],
    check_quota: Annotated[Callable[[int], Awaitable[int]], Depends(get_chat_quota_checker)],
    mock_case: Literal["normal", "physical", "self_harm", "out_of_scope", "error"] = Query(
        "normal", description="[가짜 응답 전용] 보고 싶은 상황"
    ),
) -> StreamingResponse:
    """7-6 질문 보내기. 하루 50회 한도 검사 후 답변을 SSE(text/event-stream)로 조금씩 내려줍니다."""
    await check_quota(user.id)

    masked_content = mask_text(request.content, user.name)  # 저장·meta 전 개인정보 가리기 (7-6 처리 순서 ①)

    async def events() -> AsyncIterator[str]:
        yield sse("meta", {"user_message_id": 811, "masked_content": masked_content})
        for event, data in examples.CHAT_EVENTS[mock_case]:
            await asyncio.sleep(0.3)  # 진짜처럼 조금씩 오게
            yield sse(event, data)
        if mock_case != "error":
            yield sse("done", {"message_id": 812, "show_profile_link": False})

    return StreamingResponse(events(), media_type="text/event-stream")
