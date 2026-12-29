"""알림 테스트용 가짜 객체. 실제 푸시 서버를 부르지 않습니다(AGENTS.md 5장)."""

from datetime import datetime, timedelta

from app.jobs.dose_push import PushTarget
from app.services.kakao_talk import KakaoTokens


class FakePushSender:
    """send_dose_pushes()의 `send` 자리에 넣는 가짜. 보낸 것을 `calls`에 쌓고, `failures`에 넣은 endpoint는 그 예외를 냅니다."""

    def __init__(self, failures: dict[str, Exception] | None = None) -> None:
        self.calls: list[tuple[PushTarget, str]] = []
        self.failures = failures or {}

    async def __call__(self, target: PushTarget, payload: str) -> None:
        self.calls.append((target, payload))
        if target.endpoint in self.failures:
            raise self.failures[target.endpoint]


class FakeKakaoTalk:
    """KakaoTalkClient 자리에 넣는 가짜(NOTI-006). 실제 카카오를 부르지 않습니다.

    - `kakao_id`·`scopes`: exchange_code()가 돌려줄 회원번호·동의 범위. `exchange_error`를 넣으면 그 예외를 냄
    - `friends`: 회원 액세스 토큰 → {카카오 회원번호: uuid}. `friends_error`를 넣으면 친구 목록이 그 예외를 냄
    - `refresh_error`·`send_error`: 갱신·보내기가 낼 예외. 보낸 것은 `sent`, 갱신 요청은 `refreshed`에 쌓임
    """

    def __init__(self, kakao_id: str = "6001", scopes: frozenset[str] | None = None) -> None:
        self.kakao_id = kakao_id
        self.scopes = scopes if scopes is not None else frozenset({"profile_nickname", "friends", "talk_message"})
        self.exchange_error: Exception | None = None
        self.friends: dict[str, dict[str, str]] = {}
        self.friends_error: Exception | None = None
        self.refresh_error: Exception | None = None
        self.refresh_returns_refresh_token = False
        self.send_error: Exception | None = None
        self.sent: list[dict[str, str]] = []
        self.refreshed: list[str] = []

    async def exchange_code(self, code: str, now: datetime) -> tuple[str, KakaoTokens]:
        if self.exchange_error is not None:
            raise self.exchange_error
        return self.kakao_id, KakaoTokens(
            access_token=f"at-{code}",
            access_expires_at=now + timedelta(hours=6),
            refresh_token=f"rt-{code}",
            refresh_expires_at=now + timedelta(days=60),
            scopes=self.scopes,
        )

    async def refresh(self, refresh_token: str, now: datetime) -> KakaoTokens:
        self.refreshed.append(refresh_token)
        if self.refresh_error is not None:
            raise self.refresh_error
        return KakaoTokens(
            access_token=f"at-refreshed-{len(self.refreshed)}",
            access_expires_at=now + timedelta(hours=6),
            refresh_token="rt-new" if self.refresh_returns_refresh_token else None,
            refresh_expires_at=now + timedelta(days=60) if self.refresh_returns_refresh_token else None,
            scopes=frozenset(),
        )

    async def find_friend_uuid(self, access_token: str, kakao_id: str) -> str | None:
        if self.friends_error is not None:
            raise self.friends_error
        return self.friends.get(access_token, {}).get(kakao_id)

    async def send_to_friend(self, access_token: str, uuid: str, *, text: str, link_url: str) -> None:
        if self.send_error is not None:
            raise self.send_error
        self.sent.append({"access_token": access_token, "uuid": uuid, "text": text, "link_url": link_url})
