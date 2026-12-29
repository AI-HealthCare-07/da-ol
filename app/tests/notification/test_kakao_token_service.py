"""회원 카카오 토큰 저장·꺼내기 (명세 7-G, REQ-NOTI-006). 테스트 DB 사용, 카카오는 가짜.

토큰은 암호화해 저장하고, 만료 5분 전이면 갱신해 다시 저장합니다. 갱신할 수 없으면 KakaoTokenUnavailableError.
"""

from datetime import UTC, datetime, timedelta

import pytest
from tortoise.contrib.test import TestCase

from app.core.crypto import decrypt_text, encrypt_text
from app.models.users import User
from app.services.kakao_talk import KakaoApiError, KakaoTokenInvalidError, KakaoTokens
from app.services.kakao_token_service import KakaoTokenUnavailableError, member_access_token, save_member_tokens
from app.tests.notification.fakes import FakeKakaoTalk

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


class KakaoTokenServiceTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="6001", nickname="회원a1b2", is_profile_completed=True)
        self.kakao = FakeKakaoTalk()

    async def store(self, *, access_left: timedelta, refresh_left: timedelta | None = timedelta(days=30)) -> None:
        await User.filter(id=self.user.id).update(
            kakao_access_token=encrypt_text("at-old"),
            kakao_access_expires_at=NOW + access_left,
            kakao_refresh_token=encrypt_text("rt-old") if refresh_left is not None else None,
            kakao_refresh_expires_at=NOW + refresh_left if refresh_left is not None else None,
        )

    async def test_save_encrypts_tokens(self) -> None:
        tokens = KakaoTokens("at-1", NOW + timedelta(hours=6), "rt-1", NOW + timedelta(days=60), frozenset())

        await save_member_tokens(self.user.id, tokens)

        user = await User.get(id=self.user.id)
        assert user.kakao_access_token != "at-1"
        assert decrypt_text(user.kakao_access_token) == "at-1"
        assert decrypt_text(user.kakao_refresh_token) == "rt-1"
        assert user.kakao_access_expires_at == NOW + timedelta(hours=6)
        assert user.kakao_refresh_expires_at == NOW + timedelta(days=60)

    async def test_save_keeps_old_refresh_token_when_none(self) -> None:
        await self.store(access_left=timedelta(minutes=1))
        tokens = KakaoTokens("at-2", NOW + timedelta(hours=6), None, None, frozenset())

        await save_member_tokens(self.user.id, tokens)

        user = await User.get(id=self.user.id)
        assert decrypt_text(user.kakao_access_token) == "at-2"
        assert decrypt_text(user.kakao_refresh_token) == "rt-old"
        assert user.kakao_refresh_expires_at == NOW + timedelta(days=30)

    async def test_valid_token_is_returned_without_refresh(self) -> None:
        await self.store(access_left=timedelta(hours=1))

        assert await member_access_token(self.user.id, self.kakao, NOW) == "at-old"
        assert self.kakao.refreshed == []

    async def test_token_near_expiry_is_refreshed_and_saved(self) -> None:
        await self.store(access_left=timedelta(minutes=4))

        token = await member_access_token(self.user.id, self.kakao, NOW)

        assert token == "at-refreshed-1"
        assert self.kakao.refreshed == ["rt-old"]
        user = await User.get(id=self.user.id)
        assert decrypt_text(user.kakao_access_token) == "at-refreshed-1"
        assert decrypt_text(user.kakao_refresh_token) == "rt-old"

    async def test_no_token_is_unavailable(self) -> None:
        with pytest.raises(KakaoTokenUnavailableError):
            await member_access_token(self.user.id, self.kakao, NOW)

    async def test_expired_refresh_token_is_unavailable_without_calling(self) -> None:
        await self.store(access_left=timedelta(minutes=-1), refresh_left=timedelta(seconds=-1))

        with pytest.raises(KakaoTokenUnavailableError):
            await member_access_token(self.user.id, self.kakao, NOW)
        assert self.kakao.refreshed == []

    async def test_rejected_refresh_is_unavailable(self) -> None:
        await self.store(access_left=timedelta(minutes=1))
        self.kakao.refresh_error = KakaoTokenInvalidError()

        with pytest.raises(KakaoTokenUnavailableError):
            await member_access_token(self.user.id, self.kakao, NOW)

    async def test_kakao_down_during_refresh_is_api_error(self) -> None:
        # 카카오 장애는 토큰 문제가 아니므로 연결을 멈추지 않도록 KakaoApiError 그대로
        await self.store(access_left=timedelta(minutes=1))
        self.kakao.refresh_error = KakaoApiError()

        with pytest.raises(KakaoApiError):
            await member_access_token(self.user.id, self.kakao, NOW)
