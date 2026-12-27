"""회원 API 요청·응답 (명세 4장 `GET /users/me`, `POST /users/me/profile`, 7-F `PATCH /users/me`)."""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from dateutil.relativedelta import relativedelta
from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.core import config
from app.core.crypto import decrypt_text
from app.core.exceptions import UserMessageError
from app.models.enums import ConditionCode, Gender, SignupType
from app.models.users import HealthProfile, User, UserCondition

MIN_BIRTH_DATE = date(1900, 1, 1)
MIN_AGE = 14  # 만 14세 미만은 법정대리인 동의가 필요해서 1차는 가입을 막음 (명세 4-9 13)
NICKNAME_MIN_LENGTH = 2
NICKNAME_MAX_LENGTH = 10

# 1차 필수 약관 3종 (명세 4장 POST /users/me/profile)
RequiredConsentType = Literal["terms", "privacy", "sensitive_health"]
REQUIRED_CONSENT_TYPES: frozenset[str] = frozenset({"terms", "privacy", "sensitive_health"})


def kst_today() -> date:
    return datetime.now(tz=config.TIMEZONE).date()


def validate_nickname(raw: str) -> str:
    """앞뒤 공백을 제거하고 2~10자 규칙(REQ-USER-009)을 검사합니다."""
    cleaned = raw.strip()
    if len(cleaned) < NICKNAME_MIN_LENGTH or len(cleaned) > NICKNAME_MAX_LENGTH:
        raise ValueError(f"닉네임은 {NICKNAME_MIN_LENGTH}~{NICKNAME_MAX_LENGTH}자로 입력해 주세요")
    return cleaned


class ConsentItem(BaseModel):
    consent_type: RequiredConsentType
    agreed: bool


class ProfileRequest(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
    birth_date: date
    gender: Gender
    consents: list[ConsentItem]

    @field_validator("birth_date")
    @classmethod
    def check_birth_date(cls, v: date) -> date:
        today = kst_today()
        if v < MIN_BIRTH_DATE:
            raise UserMessageError("1900년 1월 1일 이후 날짜를 입력해 주세요")
        if v > today:
            raise UserMessageError("미래 날짜는 입력할 수 없어요")
        if v > today - relativedelta(years=MIN_AGE):  # 14번째 생일 당일부터 가입 가능
            raise UserMessageError("만 14세 이상만 가입할 수 있어요")
        return v

    @field_validator("consents")
    @classmethod
    def check_consents(cls, v: list[ConsentItem]) -> list[ConsentItem]:
        types = [c.consent_type for c in v]
        if len(types) != len(set(types)):
            raise UserMessageError("같은 약관이 두 번 들어 있어요")
        if {c.consent_type for c in v if c.agreed} != REQUIRED_CONSENT_TYPES:
            raise UserMessageError("필수 약관에 모두 동의해 주세요")
        return v


class UserMeResponse(BaseModel):
    """`GET /users/me`, `POST /users/me/profile`, `PATCH /users/me` 공용 응답."""

    user_id: int
    nickname: str
    email: str | None
    name: str | None
    birth_date: date | None
    gender: Gender | None
    profile_image_url: str | None = None
    is_profile_completed: bool
    is_demo: bool  # 2차 USER-014: signup_type이 demo이면 true
    is_partner: bool  # 2차 NOTI-006: signup_type이 partner(파트너 간단 가입)이면 true
    created_at: datetime

    @classmethod
    def from_user(cls, user: User) -> "UserMeResponse":
        image_url = user.profile_image_url
        if image_url and image_url.startswith("profiles/"):
            image_url = f"/api/v1/users/me/profile-image?v={Path(image_url).stem}"
        return cls(
            user_id=user.id,
            nickname=user.nickname,
            email=user.email,
            name=user.name,
            birth_date=user.birth_date,
            gender=user.gender,
            profile_image_url=image_url,
            is_profile_completed=user.is_profile_completed,
            is_demo=user.signup_type == SignupType.DEMO,
            is_partner=user.signup_type == SignupType.PARTNER,
            created_at=user.created_at.astimezone(config.TIMEZONE),  # 명세 예시처럼 +09:00
        )


class ConditionItem(BaseModel):
    condition_code: ConditionCode
    condition_text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=0, max_length=200)] | None = None


class HealthProfileRequest(BaseModel):
    height_cm: Decimal | None = Field(default=None, ge=50, le=250, max_digits=5, decimal_places=1)
    weight_kg: Decimal | None = Field(default=None, ge=10, le=300, max_digits=5, decimal_places=1)
    conditions: list[ConditionItem] = Field(default_factory=list)
    allergies: Annotated[str, StringConstraints(strip_whitespace=True, min_length=0, max_length=200)] | None = None
    is_pregnant_or_nursing: bool | None = None
    is_smoker: bool | None = None
    drinks_per_week: int | None = Field(default=None, ge=0, le=7)
    exercise_per_week: int | None = Field(default=None, ge=0, le=7)

    @field_validator("conditions")
    @classmethod
    def check_conditions(cls, v: list[ConditionItem]) -> list[ConditionItem]:
        others = [c for c in v if c.condition_code == ConditionCode.OTHER]

        if any(not c.condition_text for c in others):
            raise UserMessageError("기타 질환 이름을 입력해 주세요")

        if len(others) > 5:
            raise UserMessageError("기타 질환은 5개까지 입력할 수 있어요")

        codes = [c.condition_code for c in v if c.condition_code != ConditionCode.OTHER]
        if len(codes) != len(set(codes)):
            raise UserMessageError("같은 질환이 두 번 들어 있어요")

        return v


class HealthProfileResponse(BaseModel):
    height_cm: float | None = None
    weight_kg: float | None = None
    conditions: list[ConditionItem] = Field(default_factory=list)
    allergies: str | None = None
    is_pregnant_or_nursing: bool | None = None
    is_smoker: bool | None = None
    drinks_per_week: int | None = None
    exercise_per_week: int | None = None
    is_registered: bool
    updated_at: datetime | None = None

    @classmethod
    def from_models(cls, profile: HealthProfile, conditions: list[UserCondition]) -> "HealthProfileResponse":
        """DB 행 -> 응답. 암호화된 칸은 풀고, Decimal은 float으로 바꿉니다."""
        return cls(
            is_registered=True,
            height_cm=float(profile.height_cm) if profile.height_cm is not None else None,
            weight_kg=float(profile.weight_kg) if profile.weight_kg is not None else None,
            allergies=decrypt_text(profile.allergies) if profile.allergies else None,
            conditions=[
                ConditionItem(
                    condition_code=c.condition_code,
                    condition_text=decrypt_text(c.condition_text) if c.condition_text else None,
                )
                for c in conditions
            ],
            is_pregnant_or_nursing=profile.is_pregnant_or_nursing,
            is_smoker=profile.is_smoker,
            drinks_per_week=profile.drinks_per_week,
            exercise_per_week=profile.exercise_per_week,
            updated_at=profile.updated_at.astimezone(config.TIMEZONE),
        )
