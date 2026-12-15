"""회원 서비스 (명세 4장, 7-F REQ-USER-009·011). 담당: 민정(1차) / 재경(2차 수정·탈퇴)"""

import logging
import uuid
from datetime import datetime, timedelta

from fastapi import UploadFile, status
from tortoise import timezone
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.core import config
from app.core.crypto import encrypt_text
from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dtos.users import HealthProfileRequest, HealthProfileResponse, ProfileRequest, validate_nickname
from app.models.documents import DocumentPage
from app.models.enums import ConsentType, Gender, UserStatus
from app.models.users import HealthProfile, RefreshToken, User, UserCondition, UserConsent
from app.services.file_store import FileStore, get_file_store
from app.services.kakao_oauth import KakaoOAuthClient
from app.services.scan_upload import MIME_BY_KIND, UploadError, detect_kind, sanitize_image

MAX_PROFILE_IMAGE_BYTES = 5 * 1024 * 1024  # 5MB (REQ-USER-009)
PROFILE_IMAGE_PREFIX = "profiles"
WITHDRAWN_RETENTION = timedelta(days=30)  # 탈퇴 후 30일 보관 후 영구 삭제 (REQ-USER-011)

logger = logging.getLogger(__name__)


def build_profile_image_url(storage_key: str) -> str:
    """저장소 키(profiles/{user_id}/{uuid}.jpg)를 응답용 URL로 변환합니다."""
    backend = str(config.FILE_STORE_BACKEND).strip().lower()
    if backend == "s3":
        prefix = config.AWS_S3_PREFIX.strip("/")
        full_key = f"{prefix}/{storage_key}" if prefix else storage_key
        return f"https://{config.AWS_S3_BUCKET}.s3.{config.AWS_REGION}.amazonaws.com/{full_key}"
    return f"/uploads/{storage_key}"


def extract_profile_storage_key(url: str | None) -> str | None:
    """우리 저장소에 올린 프로필 이미지 URL에서 삭제용 상대 경로(profiles/...)를 추출합니다."""
    if not url:
        return None
    marker = f"{PROFILE_IMAGE_PREFIX}/"
    idx = url.find(marker)
    if idx == -1:
        return None
    return url[idx:]


def _parse_nickname_or_raise(nickname: str | None) -> str | None:
    if nickname is None:
        return None
    try:
        return validate_nickname(nickname)
    except ValueError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": {"nickname": str(exc)}},
        ) from None


async def _prepare_profile_image(profile_image: UploadFile | None) -> tuple[bytes, str] | None:
    if profile_image is None or not profile_image.filename:
        return None
    raw_bytes = await profile_image.read(MAX_PROFILE_IMAGE_BYTES + 1)
    if len(raw_bytes) > MAX_PROFILE_IMAGE_BYTES:
        raise AppError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            ErrorCode.FILE_TOO_LARGE,
            "프로필 이미지는 5MB 이하만 올릴 수 있어요",
        )
    image_kind = detect_kind(raw_bytes)
    if image_kind not in ("jpg", "png"):
        raise AppError(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            ErrorCode.UNSUPPORTED_FILE_TYPE,
            "jpg, png 파일만 올릴 수 있어요",
        )
    try:
        cleaned = sanitize_image(raw_bytes, image_kind)
    except UploadError as exc:
        raise AppError(exc.status_code, exc.code, exc.message) from None
    return cleaned, image_kind


async def _delete_key_quietly(store: FileStore, key: str | None, label: str) -> None:
    if key is None:
        return
    try:
        await store.delete(key)
    except Exception as err:
        logger.warning("%s failed: error=%s", label, type(err).__name__)


async def _apply_nickname_update(user: User, cleaned_nickname: str | None) -> bool:
    if cleaned_nickname is None or cleaned_nickname == user.nickname:
        return False
    if await User.filter(nickname=cleaned_nickname).exclude(id=user.id).exists():
        raise AppError(
            status.HTTP_409_CONFLICT,
            ErrorCode.NICKNAME_ALREADY_EXISTS,
            "이미 사용 중인 닉네임이에요",
        )
    user.nickname = cleaned_nickname
    return True


def _apply_image_update(user: User, new_image_url: str | None, remove_profile_image: bool) -> tuple[bool, str | None]:
    if new_image_url is not None:
        old_key = extract_profile_storage_key(user.profile_image_url)
        user.profile_image_url = new_image_url
        return True, old_key
    if remove_profile_image and user.profile_image_url is not None:
        old_key = extract_profile_storage_key(user.profile_image_url)
        user.profile_image_url = None
        return True, old_key
    return False, None


class UserService:
    async def complete_profile(self, user_id: int, body: ProfileRequest) -> User:
        """추가 정보(이름·생년월일·성별) + 필수 약관 3종 동의를 한 트랜잭션으로 저장합니다.

        회원 행을 잠그고(select_for_update) 완료 여부를 다시 봐서, 버튼을 두 번 눌러 요청이 동시에 와도 한 번만 저장합니다.
        이름·생년월일·성별은 이후 수정할 수 없어서(REQ-USER-009) 두 번째 호출은 409입니다.
        """
        async with in_transaction():
            user = await User.select_for_update().get(id=user_id)
            if user.is_profile_completed:
                raise AppError(
                    status.HTTP_409_CONFLICT, ErrorCode.PROFILE_ALREADY_COMPLETED, "이미 추가 정보를 입력했어요"
                )

            user.name = body.name
            user.birth_date = body.birth_date
            user.gender = body.gender
            user.is_profile_completed = True
            await user.save(update_fields=["name", "birth_date", "gender", "is_profile_completed", "updated_at"])

            # (회원, 동의 종류) unique라 종류마다 한 행. 동의 일시(agreed_at)는 서버 시각으로 갱신됩니다.
            for consent in body.consents:
                await UserConsent.update_or_create(
                    defaults={"agreed": True},
                    user_id=user.id,
                    consent_type=ConsentType(consent.consent_type),
                )
        return user

    async def _persist_user_updates(
        self,
        user_id: int,
        cleaned_nickname: str | None,
        new_image_url: str | None,
        remove_profile_image: bool,
    ) -> tuple[User, str | None]:
        async with in_transaction():
            user = await User.select_for_update().get(id=user_id)
            update_fields: list[str] = []
            if await _apply_nickname_update(user, cleaned_nickname):
                update_fields.append("nickname")
            image_changed, old_storage_key = _apply_image_update(user, new_image_url, remove_profile_image)
            if image_changed:
                update_fields.append("profile_image_url")
            if update_fields:
                update_fields.append("updated_at")
                try:
                    await user.save(update_fields=update_fields)
                except IntegrityError as exc:
                    raise AppError(
                        status.HTTP_409_CONFLICT,
                        ErrorCode.NICKNAME_ALREADY_EXISTS,
                        "이미 사용 중인 닉네임이에요",
                    ) from exc
            return user, old_storage_key

    async def update_me(
        self,
        user_id: int,
        *,
        nickname: str | None = None,
        profile_image: UploadFile | None = None,
        remove_profile_image: bool = False,
        file_store: FileStore | None = None,
    ) -> User:
        """내 정보 수정 (REQ-USER-009): 닉네임(2~10자, 중복 불가)과 프로필 이미지(JPG/PNG, 5MB 이하)를 수정합니다."""
        cleaned_nickname = _parse_nickname_or_raise(nickname)
        prepared_image = await _prepare_profile_image(profile_image)

        store = file_store or get_file_store(config)
        new_storage_key: str | None = None
        new_image_url: str | None = None
        if prepared_image is not None:
            cleaned_bytes, image_kind = prepared_image
            new_storage_key = f"{PROFILE_IMAGE_PREFIX}/{user_id}/{uuid.uuid4().hex}.{image_kind}"
            await store.save(new_storage_key, cleaned_bytes, content_type=MIME_BY_KIND[image_kind])
            new_image_url = build_profile_image_url(new_storage_key)

        try:
            user, old_storage_key = await self._persist_user_updates(
                user_id, cleaned_nickname, new_image_url, remove_profile_image
            )
        except BaseException:
            await _delete_key_quietly(store, new_storage_key, "profile image rollback")
            raise

        if old_storage_key != new_storage_key:
            await _delete_key_quietly(store, old_storage_key, "old profile image delete")
        return user

    async def withdraw_user(
        self,
        user_id: int,
        *,
        kakao_client: KakaoOAuthClient | None = None,
    ) -> None:
        """회원탈퇴 (REQ-USER-011): 카카오 연결 끊기 후 즉시 계정을 비활성화하고 토큰을 무효화합니다."""
        user = await User.get_or_none(id=user_id)
        if user is None or user.status == UserStatus.WITHDRAWN:
            return

        client = kakao_client or KakaoOAuthClient()
        await client.unlink_user(user.kakao_id, user.kakao_access_token)

        now = timezone.now()
        async with in_transaction():
            locked = await User.select_for_update().get(id=user_id)
            if locked.status == UserStatus.WITHDRAWN:
                return
            locked.status = UserStatus.WITHDRAWN
            locked.withdrawn_at = now
            locked.kakao_access_token = None
            locked.kakao_access_expires_at = None
            locked.kakao_refresh_token = None
            locked.kakao_refresh_expires_at = None
            await locked.save(
                update_fields=[
                    "status",
                    "withdrawn_at",
                    "kakao_access_token",
                    "kakao_access_expires_at",
                    "kakao_refresh_token",
                    "kakao_refresh_expires_at",
                    "updated_at",
                ]
            )
            await RefreshToken.filter(user_id=locked.id, revoked_at__isnull=True).update(revoked_at=now)

    async def get_health_profile(self, user_id: int) -> HealthProfileResponse:
        """건강 프로필 조회(명세 4장). 입력 전이면 404가 아니라 is_registered: false."""
        profile = await HealthProfile.get_or_none(user_id=user_id)
        if profile is None:
            return HealthProfileResponse(is_registered=False)

        conditions = await UserCondition.filter(user_id=user_id).order_by("id")
        return HealthProfileResponse.from_models(profile, conditions)

    async def save_health_profile(self, user: User, body: HealthProfileRequest) -> HealthProfileResponse:
        """건강 프로필 저장(명세 4장). 처음 등록과 수정에 같이 쓰고, 보낸 내용으로 전체를 바꿉니다."""
        if user.gender != Gender.FEMALE and body.is_pregnant_or_nursing is not None:
            raise AppError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                ErrorCode.VALIDATION_ERROR,
                VALIDATION_MESSAGE,
                extra={"fields": {"is_pregnant_or_nursing": "여성 회원만 입력할 수 있어요"}},
            )

        async with in_transaction():
            allergies = encrypt_text(body.allergies) if body.allergies else None
            await HealthProfile.update_or_create(
                defaults={
                    "height_cm": body.height_cm,
                    "weight_kg": body.weight_kg,
                    "allergies": allergies,
                    "is_pregnant_or_nursing": body.is_pregnant_or_nursing,
                    "is_smoker": body.is_smoker,
                    "drinks_per_week": body.drinks_per_week,
                    "exercise_per_week": body.exercise_per_week,
                },
                user_id=user.id,
            )

            await UserCondition.filter(user_id=user.id).delete()
            if body.conditions:
                await UserCondition.bulk_create(
                    [
                        UserCondition(
                            user_id=user.id,
                            condition_code=c.condition_code,
                            condition_text=encrypt_text(c.condition_text) if c.condition_text else None,
                        )
                        for c in body.conditions
                    ]
                )
        return await self.get_health_profile(user.id)


async def purge_withdrawn_users(now: datetime, file_store: FileStore | None = None) -> int:
    """탈퇴한 지 30일이 지난 회원의 저장 파일과 DB 행(CASCADE로 전체 데이터)을 영구 삭제합니다(REQ-USER-011)."""
    cutoff = now - WITHDRAWN_RETENTION
    expired_users = await User.filter(status=UserStatus.WITHDRAWN, withdrawn_at__lte=cutoff).all()
    if not expired_users:
        return 0

    store = file_store or get_file_store(config)
    deleted_count = 0
    for user in expired_users:
        try:
            await _delete_key_quietly(store, extract_profile_storage_key(user.profile_image_url), "withdrawn profile")
            pages = await DocumentPage.filter(document__user_id=user.id).values_list("file_path", "image_path")
            for file_path, image_path in pages:
                await _delete_key_quietly(store, file_path, "withdrawn scan file")
                if image_path != file_path:
                    await _delete_key_quietly(store, image_path, "withdrawn scan image")
            await user.delete()
            deleted_count += 1
        except Exception as err:
            logger.warning("withdrawn user purge failed: user_id=%d error=%s", user.id, type(err).__name__)
    return deleted_count
