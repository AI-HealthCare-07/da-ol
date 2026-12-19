"""알림 API (명세 7-G, 2차, REQ-NOTI-002). 담당: 설아

- 웹 푸시 구독 저장·삭제. 발송은 워커(`send_dose_pushes()`)가 맡습니다.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.dependencies.security import get_request_user
from app.dtos.notification import PushSubscriptionRequest, PushSubscriptionResponse
from app.models.users import User
from app.services import notification_service

notification_router = APIRouter(tags=["notifications"])


@notification_router.post(
    "/push-subscriptions", response_model=PushSubscriptionResponse, status_code=status.HTTP_201_CREATED
)
async def save_push_subscription(
    request: PushSubscriptionRequest, response: Response, user: Annotated[User, Depends(get_request_user)]
) -> PushSubscriptionResponse:
    """이 기기의 웹 푸시 켜기 (알림 설정 탭 '알림 켜기')."""
    saved, created = await notification_service.save_push_subscription(user, request)
    if not created:
        response.status_code = status.HTTP_200_OK  # 같은 endpoint가 이미 있어 키·회원만 바꿈
    return saved


@notification_router.delete("/push-subscriptions", status_code=status.HTTP_204_NO_CONTENT)
async def delete_push_subscription(endpoint: str, user: Annotated[User, Depends(get_request_user)]) -> None:
    """이 기기의 웹 푸시 끄기 (알림 설정 탭 '알림 끄기', 로그아웃). 없거나 남의 구독이어도 204."""
    await notification_service.delete_push_subscription(user, endpoint)
