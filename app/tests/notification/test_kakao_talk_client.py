"""카카오 추가 동의·친구 목록·친구에게 보내기 클라이언트 (명세 7-G, REQ-NOTI-006) 단위 테스트.

실제 카카오를 부르지 않고 httpx MockTransport로 응답을 흉내 냅니다(AGENTS.md 5장).
"""

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import pytest

from app.core import config
from app.services.kakao_talk import (
    KAKAO_FRIENDS_URL,
    KAKAO_SEND_FRIEND_URL,
    KAKAO_TOKEN_URL,
    KAKAO_USER_URL,
    KakaoApiError,
    KakaoCodeInvalidError,
    KakaoScopeMissingError,
    KakaoTalkClient,
    KakaoTokenInvalidError,
)

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


def make_client(handler) -> KakaoTalkClient:
    return KakaoTalkClient(http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def form_of(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


TOKEN_RESPONSE = {
    "access_token": "member-at",
    "token_type": "bearer",
    "refresh_token": "member-rt",
    "expires_in": 21599,
    "refresh_token_expires_in": 5183999,
    "scope": "profile_nickname friends talk_message",
}


# ---- 인가 코드 → 토큰 ----
async def test_exchange_code_returns_tokens_scopes_and_kakao_id(monkeypatch):
    monkeypatch.setattr(config, "KAKAO_REST_API_KEY", "rest-key")
    monkeypatch.setattr(config, "KAKAO_CLIENT_SECRET", "secret")
    monkeypatch.setattr(config, "KAKAO_REDIRECT_URI", "http://localhost:5173/auth/kakao/callback")
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == KAKAO_TOKEN_URL:
            seen["form"] = form_of(request)
            return httpx.Response(200, json=TOKEN_RESPONSE)
        assert str(request.url) == KAKAO_USER_URL
        seen["auth"] = request.headers["Authorization"]
        return httpx.Response(200, json={"id": 5216431492})

    kakao_id, tokens = await make_client(handler).exchange_code("the-code", NOW)

    assert kakao_id == "5216431492"
    assert tokens.access_token == "member-at"
    assert tokens.refresh_token == "member-rt"
    assert tokens.access_expires_at == NOW + timedelta(seconds=21599)
    assert tokens.refresh_expires_at == NOW + timedelta(seconds=5183999)
    assert tokens.scopes == frozenset({"profile_nickname", "friends", "talk_message"})
    assert seen["form"] == {
        "grant_type": "authorization_code",
        "client_id": "rest-key",
        "client_secret": "secret",
        "redirect_uri": "http://localhost:5173/auth/kakao/callback",
        "code": "the-code",
    }
    assert seen["auth"] == "Bearer member-at"


async def test_exchange_code_without_scope_field_has_no_scopes():
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == KAKAO_TOKEN_URL:
            body = {k: v for k, v in TOKEN_RESPONSE.items() if k != "scope"}
            return httpx.Response(200, json=body)
        return httpx.Response(200, json={"id": 1})

    _, tokens = await make_client(handler).exchange_code("c", NOW)

    assert tokens.scopes == frozenset()


@pytest.mark.parametrize(
    ("status_code", "error"), [(400, KakaoCodeInvalidError), (401, KakaoCodeInvalidError), (500, KakaoApiError)]
)
async def test_exchange_code_errors(status_code, error):
    client = make_client(lambda request: httpx.Response(status_code, json={"error": "invalid_grant"}))

    with pytest.raises(error):
        await client.exchange_code("bad", NOW)


async def test_exchange_code_timeout_is_api_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout", request=request)

    with pytest.raises(KakaoApiError):
        await make_client(handler).exchange_code("c", NOW)


# ---- 토큰 갱신 ----
async def test_refresh_keeps_none_when_no_new_refresh_token(monkeypatch):
    monkeypatch.setattr(config, "KAKAO_REST_API_KEY", "rest-key")
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(form_of(request))
        return httpx.Response(200, json={"access_token": "new-at", "expires_in": 21599})

    tokens = await make_client(handler).refresh("old-rt", NOW)

    assert seen["grant_type"] == "refresh_token"
    assert seen["refresh_token"] == "old-rt"
    assert seen["client_id"] == "rest-key"
    assert tokens.access_token == "new-at"
    assert tokens.refresh_token is None  # 응답에 없으면 저장하는 쪽이 옛 값을 유지
    assert tokens.refresh_expires_at is None


async def test_refresh_rejected_is_token_invalid():
    client = make_client(lambda request: httpx.Response(401, json={"error": "invalid_grant"}))

    with pytest.raises(KakaoTokenInvalidError):
        await client.refresh("revoked", NOW)


# ---- 친구 목록에서 파트너 uuid 찾기 ----
async def test_find_friend_uuid_pages_until_found():
    pages = {
        "0": {"elements": [{"id": 1, "uuid": "u-1"}], "after_url": f"{KAKAO_FRIENDS_URL}?offset=100&limit=100"},
        "100": {"elements": [{"id": 6002, "uuid": "u-partner"}], "after_url": None},
    }
    offsets: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer member-at"
        offset = request.url.params.get("offset", "0")
        offsets.append(offset)
        return httpx.Response(200, json=pages[offset])

    uuid = await make_client(handler).find_friend_uuid("member-at", "6002")

    assert uuid == "u-partner"
    assert offsets == ["0", "100"]


async def test_find_friend_uuid_returns_none_when_missing():
    client = make_client(lambda request: httpx.Response(200, json={"elements": [], "after_url": None}))

    assert await client.find_friend_uuid("member-at", "6002") is None


@pytest.mark.parametrize(
    ("status_code", "code", "error"),
    [(401, -401, KakaoTokenInvalidError), (403, -402, KakaoScopeMissingError), (500, -1, KakaoApiError)],
)
async def test_find_friend_uuid_errors(status_code, code, error):
    client = make_client(lambda request: httpx.Response(status_code, json={"msg": "x", "code": code}))

    with pytest.raises(error):
        await client.find_friend_uuid("member-at", "6002")


# ---- 친구에게 보내기 ----
async def test_send_to_friend_posts_text_template():
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == KAKAO_SEND_FRIEND_URL
        assert request.headers["Authorization"] == "Bearer member-at"
        seen.update(form_of(request))
        return httpx.Response(200, json={"successful_receiver_uuids": ["u-partner"]})

    await make_client(handler).send_to_friend(
        "member-at", "u-partner", text="엄마님이 약을 체크했어요.", link_url="https://daol.site/partner"
    )

    assert json.loads(seen["receiver_uuids"]) == ["u-partner"]
    template = json.loads(seen["template_object"])
    assert template["object_type"] == "text"
    assert template["text"] == "엄마님이 약을 체크했어요."
    assert template["link"] == {"web_url": "https://daol.site/partner", "mobile_web_url": "https://daol.site/partner"}
    assert template["button_title"] == "다올 열기"


async def test_send_to_friend_not_in_successful_is_api_error():
    client = make_client(
        lambda request: httpx.Response(
            200, json={"successful_receiver_uuids": [], "failure_info": [{"code": -532, "receiver_uuids": ["u"]}]}
        )
    )

    with pytest.raises(KakaoApiError):
        await client.send_to_friend("member-at", "u", text="t", link_url="https://daol.site/partner")


@pytest.mark.parametrize(
    ("status_code", "code", "error"),
    [(401, -401, KakaoTokenInvalidError), (403, -402, KakaoScopeMissingError), (400, -532, KakaoApiError)],
)
async def test_send_to_friend_errors(status_code, code, error):
    client = make_client(lambda request: httpx.Response(status_code, json={"msg": "x", "code": code}))

    with pytest.raises(error):
        await client.send_to_friend("member-at", "u", text="t", link_url="https://daol.site/partner")
