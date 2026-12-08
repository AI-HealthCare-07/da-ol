"""회원 API (명세 4장). 명세 담당: 민정 / 구현: `POST /profile`은 민정, 나머지 셋은 설아(11/23)."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.dependencies.security import get_logged_in_user, get_request_user
from app.dtos.users import HealthProfileRequest, HealthProfileResponse, ProfileRequest, UserMeResponse
from app.models.users import User
from app.services.user_service import UserService

user_router = APIRouter(prefix="/users/me", tags=["users"])


@user_router.get("", response_model=UserMeResponse, status_code=status.HTTP_200_OK)
async def get_me(user: Annotated[User, Depends(get_logged_in_user)]) -> UserMeResponse:
    """내 정보 (USER-008, E-1). 구현: 설아

    `PROFILE_REQUIRED` 예외 API(명세 1-1): 추가 정보 입력 전에도 200. 프론트가 `is_profile_completed`로 화면을 고릅니다(#111).
    """
    return UserMeResponse.from_user(user)


def get_user_service() -> UserService:
    return UserService()


@user_router.post("/profile", response_model=UserMeResponse, status_code=status.HTTP_200_OK)
async def complete_profile(
    body: ProfileRequest,
    user: Annotated[User, Depends(get_logged_in_user)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> UserMeResponse:
    """추가 정보 입력 + 필수 약관 동의 (USER-002, A-1). 구현: 민정"""
    updated = await user_service.complete_profile(user.id, body)
    return UserMeResponse.from_user(updated)


@user_router.get("/health-profile", response_model=HealthProfileResponse, status_code=status.HTTP_200_OK)
async def get_health_profile(
    user: Annotated[User, Depends(get_request_user)], user_service: Annotated[UserService, Depends(get_user_service)]
) -> HealthProfileResponse:
    """건강 프로필 조회 (USER-010, E-2). 구현: 설아"""
    return await user_service.get_health_profile(user.id)


@user_router.put("/health-profile", response_model=HealthProfileResponse, status_code=status.HTTP_200_OK)
async def put_health_profile(
    body: HealthProfileRequest,
    user: Annotated[User, Depends(get_request_user)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> HealthProfileResponse:
    """건강 프로필 저장, 기저질환 포함 (USER-010, E-2). 구현: 설아"""
    return await user_service.save_health_profile(user, body)
