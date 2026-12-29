"""회원 API (명세 4장, 7-F). 명세: 민정 / 구현: POST /profile 민정, GET /me·건강 프로필 설아(11/23), PATCH·DELETE /me 재경"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status

from app.apis.v1.auth_routers import delete_refresh_cookie
from app.core import config
from app.core.exceptions import AppError, ErrorCode
from app.dependencies.security import get_logged_in_user, get_request_user
from app.dtos.users import HealthProfileRequest, HealthProfileResponse, ProfileRequest, UserMeResponse
from app.models.users import User
from app.services.demo_limits import ensure_not_demo
from app.services.file_store import FileStore, get_file_store
from app.services.kakao_oauth import KakaoOAuthClient, get_kakao_client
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


def get_profile_file_store() -> FileStore:
    return get_file_store(config)


@user_router.get("/profile-image", status_code=status.HTTP_200_OK)
async def get_my_profile_image(
    user: Annotated[User, Depends(get_request_user)],
    file_store: Annotated[FileStore, Depends(get_profile_file_store)],
) -> Response:
    """내 프로필 이미지 조회 (USER-009, E-1). 구현: 재경"""
    if not user.profile_image_url:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "프로필 이미지가 없어요")
    try:
        data = await file_store.read(user.profile_image_url)
    except FileNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "프로필 이미지를 찾을 수 없어요") from None

    media_type = "image/png" if user.profile_image_url.endswith(".png") else "image/jpeg"
    return Response(content=data, media_type=media_type, headers={"Cache-Control": "no-store"})


@user_router.post("/profile", response_model=UserMeResponse, status_code=status.HTTP_200_OK)
async def complete_profile(
    body: ProfileRequest,
    user: Annotated[User, Depends(get_logged_in_user)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> UserMeResponse:
    """추가 정보 입력 + 필수 약관 동의 (USER-002, A-1). 구현: 민정"""
    updated = await user_service.complete_profile(user.id, body)
    return UserMeResponse.from_user(updated)


@user_router.patch("", response_model=UserMeResponse, status_code=status.HTTP_200_OK)
async def update_me(
    user: Annotated[User, Depends(get_request_user)],
    user_service: Annotated[UserService, Depends(get_user_service)],
    file_store: Annotated[FileStore, Depends(get_profile_file_store)],
    nickname: Annotated[str | None, Form()] = None,
    profile_image: Annotated[UploadFile | None, File()] = None,
    remove_profile_image: Annotated[bool, Form()] = False,
) -> UserMeResponse:
    """내 정보 수정 (USER-009, E-1): 닉네임(2~10자, 중복 불가)·프로필 이미지(JPG/PNG, 5MB 이하). 구현: 재경"""
    if profile_image is not None:
        ensure_not_demo(user)  # 데모 회원은 프로필 사진을 올릴 수 없음(403, USER-014 12/17 팀장 결정)
    updated = await user_service.update_me(
        user.id,
        nickname=nickname,
        profile_image=profile_image,
        remove_profile_image=remove_profile_image,
        file_store=file_store,
    )
    return UserMeResponse.from_user(updated)


@user_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(
    user: Annotated[User, Depends(get_logged_in_user)],  # 추가 정보 입력 전 파트너도 탈퇴할 수 있게(명세 1-1 예외)
    user_service: Annotated[UserService, Depends(get_user_service)],
    kakao_client: Annotated[KakaoOAuthClient, Depends(get_kakao_client)],
) -> Response:
    """회원탈퇴 (USER-011, E-1·파트너 화면): 카카오 연결 끊기 + 즉시 비활성화 + 리프레시 토큰·쿠키 무효화 + 파트너 연결 끊기. 구현: 재경"""
    await user_service.withdraw_user(user.id, kakao_client=kakao_client)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    delete_refresh_cookie(response)
    return response


@user_router.get("/health-profile", response_model=HealthProfileResponse, status_code=status.HTTP_200_OK)
async def get_health_profile(
    user: Annotated[User, Depends(get_request_user)],
    user_service: Annotated[UserService, Depends(get_user_service)],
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
