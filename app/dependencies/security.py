"""로그인한 회원을 꺼내는 의존성 (명세 1-1).

- 인증이 필요한 API는 `Depends(get_request_user)`를 씁니다. 추가 정보 입력 전 회원은 403 `PROFILE_REQUIRED`.
- `PROFILE_REQUIRED` 예외 API(`/auth/*`, `GET /users/me`, `POST /users/me/profile`, 파트너 쪽 API 3개
  `POST /partner-invites/{token}/accept`·`GET /partner-links/me`·`DELETE /partner-links/{id}`(명세 7-G),
  `DELETE /users/me`(파트너 간단 가입 회원도 탈퇴))만
  `get_logged_in_user`를 씁니다.
"""

from typing import Annotated

from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import AppError, ErrorCode
from app.core.jwt.exceptions import TokenError
from app.core.jwt.tokens import AccessToken
from app.models.enums import UserStatus
from app.models.users import User

# auto_error=False: 헤더가 없을 때 FastAPI 기본 403 대신 명세 1-1의 UNAUTHORIZED(401)를 내려줍니다.
security = HTTPBearer(auto_error=False)


def unauthorized() -> AppError:
    return AppError(status.HTTP_401_UNAUTHORIZED, ErrorCode.UNAUTHORIZED, "로그인이 필요해요")


async def get_logged_in_user(
    credential: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> User:
    """로그인만 확인합니다(추가 정보 입력 여부는 보지 않음). 예외 API 전용."""
    if credential is None:
        raise unauthorized()
    try:
        token = AccessToken(token=credential.credentials)
    except TokenError as err:  # 만료·위조·형식 오류
        raise unauthorized() from err
    if token.payload.get("type") != AccessToken.token_type:
        raise unauthorized()

    user = await User.get_or_none(id=token.payload.get("user_id"))
    if user is None or user.status == UserStatus.WITHDRAWN:
        raise unauthorized()
    return user


async def get_request_user(user: Annotated[User, Depends(get_logged_in_user)]) -> User:
    """로그인 + 추가 정보 입력(필수 약관 동의 포함)을 마친 회원. 입력 전이면 403 PROFILE_REQUIRED (#111)."""
    if not user.is_profile_completed:
        raise AppError(status.HTTP_403_FORBIDDEN, ErrorCode.PROFILE_REQUIRED, "추가 정보를 먼저 입력해 주세요")
    return user
