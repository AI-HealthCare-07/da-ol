"""내 정보 수정(REQ-USER-009) · 회원탈퇴(REQ-USER-011) 테스트. 담당: 재경"""

import io
from datetime import date, timedelta

from fastapi import status
from httpx import ASGITransport, AsyncClient
from PIL import Image
from tortoise import timezone
from tortoise.contrib.test import TestCase

from app.apis.v1.user_routers import get_profile_file_store
from app.core.crypto import encrypt_text
from app.core.exceptions import ErrorCode
from app.main import app
from app.models.enums import Gender, UserStatus
from app.models.users import RefreshToken, User
from app.services.auth_service import AuthService, hash_refresh_token
from app.services.file_store import LocalFileStore
from app.services.jwt import JwtService
from app.services.kakao_oauth import KakaoOAuthClient, get_kakao_client
from app.services.user_service import purge_withdrawn_users


def _make_png_bytes(width: int = 16, height: int = 16) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(120, 180, 220)).save(buf, format="PNG")
    return buf.getvalue()


def _make_jpg_bytes(width: int = 16, height: int = 16) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(200, 100, 90)).save(buf, format="JPEG")
    return buf.getvalue()


class _FakeKakaoClient(KakaoOAuthClient):
    def __init__(self) -> None:
        super().__init__()
        self.unlinked: list[tuple[str, str | None]] = []

    async def unlink_user(self, kakao_id: str, encrypted_access_token: str | None = None) -> None:
        self.unlinked.append((kakao_id, encrypted_access_token))


class UserProfileWithdrawTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.jwt = JwtService()
        self.user = await User.create(
            kakao_id="kakao_user_1",
            email="user1@example.com",
            nickname="다올회원1",
            name="김다올",
            birth_date=date(1995, 5, 5),
            gender=Gender.FEMALE,
            is_profile_completed=True,
            kakao_access_token=encrypt_text("fake_kakao_access"),
        )
        self.other_user = await User.create(
            kakao_id="kakao_user_2",
            nickname="이미있는닉",
            name="박다올",
            birth_date=date(1992, 3, 3),
            gender=Gender.MALE,
            is_profile_completed=True,
        )
        self.store = LocalFileStore("uploads/test_profiles")
        self.fake_kakao = _FakeKakaoClient()
        app.dependency_overrides[get_profile_file_store] = lambda: self.store
        app.dependency_overrides[get_kakao_client] = lambda: self.fake_kakao

    async def asyncTearDown(self) -> None:
        app.dependency_overrides.clear()
        await self.store.delete_prefix("profiles")
        await super().asyncTearDown()

    def _auth_headers(self, user: User) -> dict[str, str]:
        token = str(self.jwt.create_access_token(user))
        return {"Authorization": f"Bearer {token}"}

    async def test_update_nickname_and_validation(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 정상 닉네임 변경
            res = await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                data={"nickname": "  새닉네임  "},
            )
            assert res.status_code == status.HTTP_200_OK
            assert res.json()["nickname"] == "새닉네임"

            # 다른 회원과 중복된 닉네임 -> 409 NICKNAME_ALREADY_EXISTS
            dup_res = await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                data={"nickname": "이미있는닉"},
            )
            assert dup_res.status_code == status.HTTP_409_CONFLICT
            assert dup_res.json()["code"] == ErrorCode.NICKNAME_ALREADY_EXISTS

            # 1자 닉네임 -> 422 VALIDATION_ERROR
            short_res = await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                data={"nickname": "가"},
            )
            assert short_res.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            assert "nickname" in short_res.json()["fields"]

    async def test_update_and_remove_profile_image(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # PNG 업로드
            res = await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                files={"profile_image": ("avatar.png", _make_png_bytes(), "image/png")},
            )
            assert res.status_code == status.HTTP_200_OK
            first_url = res.json()["profile_image_url"]
            assert first_url is not None
            assert "/profiles/" in first_url

            # JPG로 교체 (기존 PNG 삭제 확인)
            res2 = await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                files={"profile_image": ("avatar2.jpg", _make_jpg_bytes(), "image/jpeg")},
            )
            assert res2.status_code == status.HTTP_200_OK
            second_url = res2.json()["profile_image_url"]
            assert second_url is not None
            assert second_url != first_url

            # 기본 이미지로 되돌리기
            res3 = await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                data={"remove_profile_image": "true"},
            )
            assert res3.status_code == status.HTTP_200_OK
            assert res3.json()["profile_image_url"] is None

    async def test_profile_image_rejects_invalid_type_and_oversize(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # PDF 업로드 시 415 UNSUPPORTED_FILE_TYPE
            bad_type = await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                files={"profile_image": ("doc.pdf", b"%PDF-1.4\n...", "application/pdf")},
            )
            assert bad_type.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
            assert bad_type.json()["code"] == ErrorCode.UNSUPPORTED_FILE_TYPE

            # 5MB 초과 시 413 FILE_TOO_LARGE
            oversize = await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                files={"profile_image": ("big.png", b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024), "image/png")},
            )
            assert oversize.status_code == status.HTTP_413_CONTENT_TOO_LARGE
            assert oversize.json()["code"] == ErrorCode.FILE_TOO_LARGE

    async def test_withdraw_user_blocks_access_and_purges_after_30_days(self) -> None:
        auth_service = AuthService()
        tokens = await auth_service.issue_tokens(self.user)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 프로필 사진 먼저 등록
            await client.patch(
                "/api/v1/users/me",
                headers=self._auth_headers(self.user),
                files={"profile_image": ("avatar.png", _make_png_bytes(), "image/png")},
            )

            # 회원탈퇴 호출
            del_res = await client.delete("/api/v1/users/me", headers=self._auth_headers(self.user))
            assert del_res.status_code == status.HTTP_204_NO_CONTENT
            assert len(self.fake_kakao.unlinked) == 1
            assert self.fake_kakao.unlinked[0][0] == "kakao_user_1"

            # 탈퇴 직후 기존 액세스 토큰 차단(401)
            me_res = await client.get("/api/v1/users/me", headers=self._auth_headers(self.user))
            assert me_res.status_code == status.HTTP_401_UNAUTHORIZED

        # DB 상태 및 리프레시 토큰 무효화 확인
        refreshed_user = await User.get(id=self.user.id)
        assert refreshed_user.status == UserStatus.WITHDRAWN
        assert refreshed_user.withdrawn_at is not None
        assert refreshed_user.kakao_access_token is None

        rt = await RefreshToken.get(token_hash=hash_refresh_token(tokens.refresh_token))
        assert rt.revoked_at is not None

        # 30일 전에는 영구 삭제되지 않음
        assert await purge_withdrawn_users(timezone.now() + timedelta(days=29), file_store=self.store) == 0
        assert await User.filter(id=self.user.id).exists()

        # 30일 경과 후 영구 삭제됨
        assert await purge_withdrawn_users(timezone.now() + timedelta(days=31), file_store=self.store) == 1
        assert not await User.filter(id=self.user.id).exists()
