from tortoise import fields, models
from tortoise.indexes import Index

from app.models.enums import NotificationChannel, NotificationType
from app.models.fields import LocalTimeField


class PushSubscription(models.Model):
    """[2차] 웹 푸시 구독 (ERD push_subscriptions, NOTI-002, 명세 7-G). 기기·브라우저마다 한 행.

    행이 있으면 그 기기 알림이 켜진 것입니다. 발송 때 푸시 서버가 404·410을 주면 행을 지웁니다.
    """

    id = fields.BigIntField(primary_key=True)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="push_subscriptions", on_delete=fields.CASCADE
    )
    endpoint = fields.CharField(
        max_length=500,
        unique=True,
        description="브라우저가 준 푸시 주소. 같은 기기에서 다른 회원이 켜면 그 회원으로 바꿈",
    )
    p256dh = fields.CharField(max_length=200)
    auth = fields.CharField(max_length=100)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "push_subscriptions"


class Notification(models.Model):
    """[2차] 알림 발송 이력 (ERD notifications, NOTI-002·005·006, 명세 7-G).

    회차마다 행을 먼저 넣고 보내서, 워커가 여러 번 돌아도 같은 회차·종류·채널은 한 번만 보냅니다.
    파트너 연결(partner_link)은 NOTI-006에서 더합니다.
    """

    id = fields.BigIntField(primary_key=True)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="notifications", on_delete=fields.CASCADE
    )
    subject_user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="subject_notifications", on_delete=fields.CASCADE
    )
    type = fields.CharEnumField(NotificationType, max_length=30)
    channel = fields.CharEnumField(NotificationChannel, max_length=20)
    title = fields.CharField(max_length=100)
    body = fields.CharField(max_length=300, description="'19:30 약 드실 시간이에요 (2개)'")
    link_path = fields.CharField(max_length=200, null=True, description="홈 + 해당 회차 펼침")
    log_date = fields.DateField(null=True, description="해당 회차 날짜")
    scheduled_time = LocalTimeField(null=True, description="해당 회차 시각")
    sent_at = fields.DatetimeField(null=True, description="발송 시각. 발송 실패면 NULL")
    fail_reason = fields.CharField(
        max_length=50, null=True, description="token_expired / consent_withdrawn / api_error 등"
    )
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "notifications"
        # 같은 회차·종류·채널은 한 번만. 파트너가 여러 회원을 챙겨도 subject_user 로 구분 (12/19 channel 추가)
        unique_together = (("user", "subject_user", "type", "channel", "log_date", "scheduled_time"),)
        indexes = (Index(fields=("user_id", "created_at")),)
