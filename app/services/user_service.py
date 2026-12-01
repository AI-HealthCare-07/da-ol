"""회원 서비스 (명세 4장). 담당: 민정"""

from fastapi import status
from tortoise.transactions import in_transaction

from app.core.exceptions import AppError, ErrorCode
from app.dtos.users import HealthProfileResponse, ProfileRequest
from app.models.enums import ConsentType
from app.models.users import HealthProfile, User, UserCondition, UserConsent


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

    async def get_health_profile(self, user_id: int) -> HealthProfileResponse:
        """건강 프로필 조회(명세 4장). 입력 전이면 404가 아니라 is_registered: false."""
        profile = await HealthProfile.get_or_none(user_id=user_id)
        if profile is None:
            return HealthProfileResponse(is_registered=False)

        conditions = await UserCondition.filter(user_id=user_id).order_by(UserCondition.id)
        return HealthProfileResponse.from_models(profile, conditions)
