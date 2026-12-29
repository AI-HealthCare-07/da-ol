"""만료·무효화된 refresh_tokens 행 정리(#51) 테스트. docker compose의 db가 켜져 있어야 합니다."""

from datetime import timedelta

from tortoise import timezone
from tortoise.contrib.test import TestCase

from app.models.users import RefreshToken, User
from app.services.refresh_token_cleanup import STALE_AFTER, delete_stale_refresh_tokens


class RefreshTokenCleanupTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-token-cleanup", nickname="토큰정리", is_profile_completed=True)
        self.now = timezone.now()

    async def token(self, name: str, *, expires_at, revoked_at=None) -> str:
        await RefreshToken.create(user=self.user, token_hash=name, expires_at=expires_at, revoked_at=revoked_at)
        return name

    async def left(self) -> set[str]:
        return set(await RefreshToken.all().values_list("token_hash", flat=True))

    async def test_deletes_only_rows_stale_for_30_days(self):
        now, minute = self.now, timedelta(minutes=1)
        valid = await self.token("valid", expires_at=now + timedelta(days=14))
        just_expired = await self.token("just-expired", expires_at=now - timedelta(days=1))
        long_expired = await self.token("long-expired", expires_at=now - STALE_AFTER - minute)
        just_revoked = await self.token("just-revoked", expires_at=now + timedelta(days=7), revoked_at=now - minute)
        long_revoked = await self.token(
            "long-revoked", expires_at=now - timedelta(days=20), revoked_at=now - STALE_AFTER - minute
        )

        deleted = await delete_stale_refresh_tokens(now)

        assert deleted == 2
        # 최근에 무효화된 행은 남겨서, 재사용되면 그 회원 토큰을 모두 무효화하는 감지가 계속 작동하게 함
        assert await self.left() == {valid, just_expired, just_revoked}
        assert long_expired not in await self.left() and long_revoked not in await self.left()

    async def test_running_again_deletes_nothing(self):
        await self.token("old", expires_at=self.now - STALE_AFTER - timedelta(days=1))

        assert await delete_stale_refresh_tokens(self.now) == 1
        assert await delete_stale_refresh_tokens(self.now) == 0
