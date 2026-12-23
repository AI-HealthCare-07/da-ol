"""회원 카카오 토큰 저장·꺼내기 (명세 7-G, REQ-NOTI-006). 담당: 설아

파트너 알림은 회원 토큰의 '친구에게 보내기'로 보내므로, 회원이 추가 동의할 때 받은 토큰을 암호화해 `users`에 둡니다.
"""

from datetime import datetime, timedelta

from app.core.crypto import decrypt_text, encrypt_text
from app.models.users import User
from app.services.kakao_talk import KakaoTalkClient, KakaoTokenInvalidError, KakaoTokens

REFRESH_BEFORE = timedelta(minutes=5)  # 만료 5분 전이면 미리 갱신(보내는 도중 만료되지 않게)


class KakaoTokenUnavailableError(Exception):
    """저장된 토큰이 없거나 갱신할 수 없음. 회원이 추가 동의를 다시 해야 합니다."""


async def save_member_tokens(user_id: int, tokens: KakaoTokens) -> None:
    """토큰을 암호화해 저장합니다. 갱신 응답에 리프레시 토큰이 없으면 옛 리프레시 토큰·만료 시각을 그대로 둡니다."""
    updates: dict[str, object] = {
        "kakao_access_token": encrypt_text(tokens.access_token),
        "kakao_access_expires_at": tokens.access_expires_at,
    }
    if tokens.refresh_token:
        updates["kakao_refresh_token"] = encrypt_text(tokens.refresh_token)
        updates["kakao_refresh_expires_at"] = tokens.refresh_expires_at
    await User.filter(id=user_id).update(**updates)


async def member_access_token(user_id: int, client: KakaoTalkClient, now: datetime) -> str:
    """보낼 때 쓸 회원 액세스 토큰. 만료 5분 전이면 갱신해 다시 저장합니다.

    토큰이 없거나 리프레시 토큰이 만료·거절되면 `KakaoTokenUnavailableError`. 카카오 장애(`KakaoApiError`)는 그대로 던집니다.
    """
    user = await User.get_or_none(id=user_id).only(
        "id", "kakao_access_token", "kakao_access_expires_at", "kakao_refresh_token", "kakao_refresh_expires_at"
    )
    if user is None or not user.kakao_access_token or user.kakao_access_expires_at is None:
        raise KakaoTokenUnavailableError
    if user.kakao_access_expires_at - REFRESH_BEFORE > now:
        return decrypt_text(user.kakao_access_token)

    if not user.kakao_refresh_token or user.kakao_refresh_expires_at is None or user.kakao_refresh_expires_at <= now:
        raise KakaoTokenUnavailableError
    try:
        tokens = await client.refresh(decrypt_text(user.kakao_refresh_token), now)
    except KakaoTokenInvalidError:
        raise KakaoTokenUnavailableError from None
    await save_member_tokens(user_id, tokens)
    return tokens.access_token
