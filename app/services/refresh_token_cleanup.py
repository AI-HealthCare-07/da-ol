"""만료·무효화된 refresh_tokens 행 정리 (#51) — 담당: 채민

로그인·재발급할 때마다 행이 하나씩 생기므로, 쓸 수 없게 된 지 30일이 지난 행을 지웁니다.
무효화된 행을 바로 지우지 않는 이유: 무효화된 토큰이 다시 들어오면 그 회원의 토큰을 모두 무효화해
탈취를 막는데(`AuthService.refresh`), 행이 없으면 그냥 만료로 처리되어 이 감지가 사라집니다.
정리 작업(`app.jobs.cleanup`)이 10분마다 부릅니다.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from tortoise.expressions import Q

from app.models.users import RefreshToken

STALE_AFTER = timedelta(days=30)


async def delete_stale_refresh_tokens(now: datetime) -> int:
    """만료되거나 무효화된 지 STALE_AFTER가 지난 행을 지우고, 지운 행 수를 돌려줍니다."""
    cutoff = now - STALE_AFTER
    return await RefreshToken.filter(Q(expires_at__lt=cutoff) | Q(revoked_at__lt=cutoff)).delete()
