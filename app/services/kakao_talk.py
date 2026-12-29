"""카카오 추가 동의 토큰·친구 목록·친구에게 보내기 클라이언트 (명세 7-G, REQ-NOTI-006). 담당: 설아

로그인(`kakao_oauth.py`, 명세 4장)과 따로 둡니다. 로그인은 토큰을 버리고, 이 모듈은 파트너 알림에 쓸 회원 토큰을 다룹니다.
토큰·uuid·카카오 응답 본문은 예외 메시지와 로그에 넣지 않습니다.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.core import config

KAKAO_TOKEN_URL = "https://kauth.kakao.com/oauth/token"
KAKAO_USER_URL = "https://kapi.kakao.com/v2/user/me"
KAKAO_FRIENDS_URL = "https://kapi.kakao.com/v1/api/talk/friends"
KAKAO_SEND_FRIEND_URL = "https://kapi.kakao.com/v1/api/talk/friends/message/default/send"

FRIENDS_PAGE_SIZE = 100  # 카카오 최대값
FRIENDS_MAX_PAGES = 10  # 친구 1,000명까지만 찾음(한 번 요청이 너무 길어지지 않게)
BUTTON_TITLE = "다올 열기"
KAKAO_CODE_TOKEN_INVALID = -401
KAKAO_CODE_SCOPE_MISSING = -402


class KakaoCodeInvalidError(Exception):
    """인가 코드가 잘못됐거나 만료·사용됨"""


class KakaoTokenInvalidError(Exception):
    """회원 토큰이 만료·무효(-401)이거나 갱신이 거절됨"""


class KakaoScopeMissingError(Exception):
    """필요한 동의(talk_message·friends)가 없음(-402)"""


class KakaoApiError(Exception):
    """카카오 서버 오류·시간 초과·그 밖의 실패"""


@dataclass(frozen=True)
class KakaoTokens:
    access_token: str
    access_expires_at: datetime
    refresh_token: str | None
    refresh_expires_at: datetime | None
    scopes: frozenset[str]


class KakaoTalkClient:
    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._http_client = http_client

    async def exchange_code(self, code: str, now: datetime) -> tuple[str, KakaoTokens]:
        """추가 동의 뒤 받은 인가 코드를 토큰으로 바꾸고, 그 토큰의 카카오 회원번호를 돌려줍니다.

        redirect_uri는 로그인과 같은 `KAKAO_REDIRECT_URI`(콜백 화면 하나를 state로 나눔).
        """
        form = {
            "grant_type": "authorization_code",
            "client_id": config.KAKAO_REST_API_KEY,
            "redirect_uri": config.KAKAO_REDIRECT_URI,
            "code": code,
        }
        if config.KAKAO_CLIENT_SECRET:
            form["client_secret"] = config.KAKAO_CLIENT_SECRET
        async with self._client() as client:
            response = await self._request(client, "POST", KAKAO_TOKEN_URL, data=form)
            if response.status_code >= 500:
                raise KakaoApiError
            if response.status_code >= 400:
                raise KakaoCodeInvalidError
            tokens = self._parse_tokens(self._json(response), now)
            user = await self._request(client, "GET", KAKAO_USER_URL, headers=self._bearer(tokens.access_token))
            self._raise_for_api_error(user)
            kakao_id = self._json(user).get("id")
            if kakao_id is None:
                raise KakaoApiError
            return str(kakao_id), tokens

    async def refresh(self, refresh_token: str, now: datetime) -> KakaoTokens:
        """액세스 토큰을 갱신합니다. 응답에 리프레시 토큰이 없으면 `refresh_token`은 None(저장하는 쪽이 옛 값 유지)."""
        form = {
            "grant_type": "refresh_token",
            "client_id": config.KAKAO_REST_API_KEY,
            "refresh_token": refresh_token,
        }
        if config.KAKAO_CLIENT_SECRET:
            form["client_secret"] = config.KAKAO_CLIENT_SECRET
        async with self._client() as client:
            response = await self._request(client, "POST", KAKAO_TOKEN_URL, data=form)
        if response.status_code >= 500:
            raise KakaoApiError
        if response.status_code >= 400:
            raise KakaoTokenInvalidError
        return self._parse_tokens(self._json(response), now)

    async def find_friend_uuid(self, access_token: str, kakao_id: str) -> str | None:
        """회원의 카카오톡 친구 목록에서 회원번호(`id`)가 `kakao_id`인 친구의 uuid. 없으면 None.

        목록에는 우리 앱에 연결해 친구목록에 동의하고, 숨김·차단이 아니며, '친구 목록에 나를 보여주기'를 켠 친구만 나옵니다.
        """
        async with self._client() as client:
            for page in range(FRIENDS_MAX_PAGES):
                params = {"offset": page * FRIENDS_PAGE_SIZE, "limit": FRIENDS_PAGE_SIZE}
                response = await self._request(
                    client, "GET", KAKAO_FRIENDS_URL, params=params, headers=self._bearer(access_token)
                )
                self._raise_for_api_error(response)
                data = self._json(response)
                for friend in data.get("elements") or []:
                    if str(friend.get("id")) == kakao_id and friend.get("uuid"):
                        return str(friend["uuid"])
                if not data.get("after_url"):
                    return None
        return None

    async def send_to_friend(self, access_token: str, uuid: str, *, text: str, link_url: str) -> None:
        """회원 토큰으로 친구 한 명에게 기본 텍스트 메시지를 보냅니다. `successful_receiver_uuids`에 있어야 성공."""
        template = {
            "object_type": "text",
            "text": text,
            "link": {"web_url": link_url, "mobile_web_url": link_url},
            "button_title": BUTTON_TITLE,
        }
        form = {
            "receiver_uuids": json.dumps([uuid]),
            "template_object": json.dumps(template, ensure_ascii=False),
        }
        async with self._client() as client:
            response = await self._request(
                client, "POST", KAKAO_SEND_FRIEND_URL, data=form, headers=self._bearer(access_token)
            )
        self._raise_for_api_error(response)
        if uuid not in (self._json(response).get("successful_receiver_uuids") or []):
            raise KakaoApiError

    # ---- 내부 ----
    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._http_client is not None:
            yield self._http_client  # 주입받은 클라이언트(테스트)는 닫지 않음
            return
        async with httpx.AsyncClient(timeout=config.KAKAO_TIMEOUT_SECONDS) as client:
            yield client

    @staticmethod
    async def _request(client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            return await client.request(method, url, **kwargs)
        except httpx.HTTPError as err:  # 타임아웃·연결 실패
            raise KakaoApiError from err

    @staticmethod
    def _bearer(access_token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token}"}

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError as err:
            raise KakaoApiError from err
        if not isinstance(data, dict):
            raise KakaoApiError
        return data

    @classmethod
    def _raise_for_api_error(cls, response: httpx.Response) -> None:
        """kapi 응답 오류를 나눕니다: -401 토큰 무효, -402 동의 없음, 그 밖은 KakaoApiError."""
        if response.status_code < 400:
            return
        try:
            code = response.json().get("code")
        except (ValueError, AttributeError):
            code = None
        if code == KAKAO_CODE_TOKEN_INVALID:
            raise KakaoTokenInvalidError
        if code == KAKAO_CODE_SCOPE_MISSING:
            raise KakaoScopeMissingError
        raise KakaoApiError

    @classmethod
    def _parse_tokens(cls, data: dict[str, Any], now: datetime) -> KakaoTokens:
        access_token = data.get("access_token")
        expires_in = data.get("expires_in")
        if not access_token or not isinstance(expires_in, int):
            raise KakaoApiError
        refresh_token = data.get("refresh_token")
        refresh_expires_in = data.get("refresh_token_expires_in")
        return KakaoTokens(
            access_token=str(access_token),
            access_expires_at=now + timedelta(seconds=expires_in),
            refresh_token=str(refresh_token) if refresh_token else None,
            refresh_expires_at=(
                now + timedelta(seconds=refresh_expires_in)
                if refresh_token and isinstance(refresh_expires_in, int)
                else None
            ),
            scopes=frozenset(str(data.get("scope") or "").split()),
        )


def get_kakao_talk_client() -> KakaoTalkClient:
    return KakaoTalkClient()
