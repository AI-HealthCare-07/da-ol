"""웹 푸시 구독 저장·삭제 (명세 7-G, REQ-NOTI-002). 담당: 설아"""

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.core import config
from app.dtos.notification import PushSubscriptionRequest, PushSubscriptionResponse
from app.models.notifications import PushSubscription
from app.models.users import User


async def save_push_subscription(user: User, request: PushSubscriptionRequest) -> tuple[PushSubscriptionResponse, bool]:
    """이 기기의 구독을 저장합니다. 돌려주는 bool은 새로 만들었는지(True → 201)."""
    row = await PushSubscription.get_or_none(endpoint=request.endpoint)
    created = False
    if row is None:
        try:
            async with in_transaction():
                row = await PushSubscription.create(
                    user=user, endpoint=request.endpoint, p256dh=request.keys.p256dh, auth=request.keys.auth
                )
            created = True
        except IntegrityError:  # 같은 endpoint 요청이 동시에 와서 다른 요청이 먼저 만든 경우: 그 행을 바꿈
            row = await PushSubscription.get(endpoint=request.endpoint)
    if not created:  # 같은 기기에서 다른 회원이 켠 경우: 행을 새로 만들지 않고 회원·키를 바꿈
        row.user_id = user.id
        row.p256dh = request.keys.p256dh
        row.auth = request.keys.auth
        await row.save(update_fields=["user_id", "p256dh", "auth"])
    return PushSubscriptionResponse(
        push_subscription_id=row.id, created_at=row.created_at.astimezone(config.TIMEZONE)
    ), created


async def delete_push_subscription(user: User, endpoint: str) -> None:
    """내 구독만 지웁니다. 없거나 다른 회원 것이면 아무것도 지우지 않습니다(있는지 알려 주지 않음)."""
    await PushSubscription.filter(user_id=user.id, endpoint=endpoint).delete()
