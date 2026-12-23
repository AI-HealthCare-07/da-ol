"""웹 푸시 구독 요청·응답 모양 (명세 7-G, REQ-NOTI-002). 담당: 설아"""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.core.exceptions import UserMessageError
from app.core.validators.push_endpoint import is_allowed_push_endpoint

# 칸 길이는 push_subscriptions 테이블(ERD)과 같습니다
ENDPOINT_MAX = 500
P256DH_MAX = 200
AUTH_MAX = 100


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=P256DH_MAX)
    auth: str = Field(min_length=1, max_length=AUTH_MAX)


class PushSubscriptionRequest(BaseModel):
    """브라우저 `PushSubscription.toJSON()` 모양 그대로"""

    endpoint: str = Field(max_length=ENDPOINT_MAX)
    keys: PushKeys

    @field_validator("endpoint")
    @classmethod
    def endpoint_must_be_push_service(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise UserMessageError("https:// 로 시작하는 주소여야 해요")
        if not is_allowed_push_endpoint(v):
            raise UserMessageError("지원하는 브라우저의 푸시 주소가 아니에요")
        return v


class PushSubscriptionResponse(BaseModel):
    push_subscription_id: int
    created_at: datetime  # KST
