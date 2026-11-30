"""회원 API 요청·응답 (명세 4장 `GET /users/me`, `POST /users/me/profile`)."""

from datetime import date, datetime
from typing import Annotated, Literal

from dateutil.relativedelta import relativedelta
from pydantic import BaseModel, StringConstraints, field_validator

from app.core import config
from app.core.exceptions import UserMessageError
from app.models.enums import Gender
from app.models.users import User

MIN_BIRTH_DATE = date(1900, 1, 1)
MIN_AGE = 14  # 만 14세 미만은 법정대리인 동의가 필요해서 1차는 가입을 막음 (명세 4-9 13)

# 1차 필수 약관 3종 (명세 4장 POST /users/me/profile)
RequiredConsentType = Literal["terms", "privacy", "sensitive_health"]
REQUIRED_CONSENT_TYPES: frozenset[str] = frozenset({"terms", "privacy", "sensitive_health"})


def kst_today() -> date:
    return datetime.now(tz=config.TIMEZONE).date()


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
            raise UserMessageError("오늘 이전 날짜를 입력해 주세요")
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
    """`GET /users/me`와 `POST /users/me/profile`이 같이 쓰는 응답."""

    user_id: int
    nickname: str
    email: str | None
    name: str | None
    birth_date: date | None
    gender: Gender | None
    is_profile_completed: bool
    created_at: datetime

    @classmethod
    def from_user(cls, user: User) -> "UserMeResponse":
        return cls(
            user_id=user.id,
            nickname=user.nickname,
            email=user.email,
            name=user.name,
            birth_date=user.birth_date,
            gender=user.gender,
            is_profile_completed=user.is_profile_completed,
            created_at=user.created_at.astimezone(config.TIMEZONE),  # 명세 예시처럼 +09:00
        )
