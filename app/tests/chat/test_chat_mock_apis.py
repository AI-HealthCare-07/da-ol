"""7장 챗봇 가짜 응답 API 테스트. 명세서 7-4 ~ 7-6의 상태 코드와 응답 모양을 확인합니다.

DB를 쓰지 않아서 TestCase 없이 async 함수로 씁니다(pytest asyncio_mode=auto).
"""

import json

import pytest
from httpx import ASGITransport, AsyncClient
from starlette import status

from app.apis.v1.chat_routers import get_chat_quota_checker
from app.dependencies.security import get_request_user
from app.main import app
from app.models.users import User


async def _allow_quota(_user_id: int) -> int:
    return 50


@pytest.fixture(autouse=True)
def logged_in():
    """로그인한 것처럼: 진짜 토큰 대신 가짜 회원을 돌려주게 바꿔 두고, 테스트가 끝나면 되돌립니다."""
    app.dependency_overrides[get_request_user] = lambda: User(id=1)
    app.dependency_overrides[get_chat_quota_checker] = lambda: _allow_quota
    yield
    app.dependency_overrides.pop(get_request_user, None)
    app.dependency_overrides.pop(get_chat_quota_checker, None)


def parse_sse(text: str) -> list[tuple[str, dict]]:
    """SSE 글을 (이벤트 이름, data) 목록으로 바꿉니다."""
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


async def test_suggestions_and_session():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        suggestions = await client.get("/api/v1/chat/suggestions")
        session = await client.post("/api/v1/chat/sessions")
    assert len(suggestions.json()["questions"]) == 3
    assert session.status_code == status.HTTP_201_CREATED


async def test_message_stream_order():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/chat/sessions/77/messages", json={"content": "같이 먹어도 되나요?"})
    assert response.headers["content-type"].startswith("text/event-stream")
    names = [event for event, _ in parse_sse(response.text)]
    assert names[0] == "meta" and names[-1] == "done"
    assert names[-2] == "sources"


async def test_meta_masks_personal_info():
    # 회원 이름은 라벨이 없어도 마스킹 처리 (명세 6-4 2차)
    app.dependency_overrides[get_request_user] = lambda: User(id=1, name="홍길동")
    question = "홍길동인데 010-1234-5678 같이 먹어도 되나요?"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/chat/sessions/77/messages", json={"content": question})
    event, data = parse_sse(response.text)[0]
    assert event == "meta"
    assert data["masked_content"] == "[이름]인데 [연락처] 같이 먹어도 되나요?"


async def test_self_harm_has_no_answer():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/chat/sessions/77/messages?mock_case=self_harm", json={"content": "가상 질문"}
        )
    names = [event for event, _ in parse_sse(response.text)]
    assert names == ["meta", "emergency", "done"]


async def test_empty_question_is_rejected():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/chat/sessions/77/messages", json={"content": ""})
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
