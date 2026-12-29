from typing import Any

from tortoise import fields, models
from tortoise.indexes import Index

from app.models.enums import NotificationChannel, NotificationType, PartnerStatus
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


class OpenPartnerLinkIndex(Index):
    """회원당 열린 연결(invited·active·paused) 1개 = 파트너 1명 (ERD partner_links 부분 unique 인덱스)"""

    def __init__(self) -> None:
        super().__init__(fields=("user_id",), name="uid_partner_links_open_user")
        self.extra = " WHERE status IN ('invited', 'active', 'paused')"

    def get_sql(self, schema_generator: Any, model: type[models.Model], safe: bool) -> str:
        # PostgreSQL 생성기는 INDEX_TYPE을 USING(접근 방식)으로 써서 UNIQUE를 넣을 수 없어 직접 만듭니다
        exists = "IF NOT EXISTS " if safe else ""
        return f'CREATE UNIQUE INDEX {exists}"{self.name}" ON "{model._meta.db_table}" ("user_id"){self.extra};'


class PartnerLink(models.Model):
    """[2차] 파트너 연결 (ERD partner_links, NOTI-006, 명세 7-G). 회원 한 명당 열린 연결(invited·active·paused)은 1개.

    발송은 회원 카카오 토큰의 '친구에게 보내기'로 `partner_kakao_uuid`에게 합니다(12/19).
    """

    id = fields.BigIntField(primary_key=True)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="partner_links", on_delete=fields.CASCADE, description="복약하는 회원"
    )
    partner_user: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.User",
        related_name="partner_of_links",
        null=True,
        on_delete=fields.CASCADE,
        description="파트너 회원. 초대 수락 전에는 NULL",
    )
    status = fields.CharEnumField(PartnerStatus, max_length=20, default=PartnerStatus.INVITED)
    invite_token = fields.CharField(
        max_length=32, unique=True, null=True, description="초대 링크용 무작위 값. 수락·만료 후 NULL"
    )
    invite_expires_at = fields.DatetimeField(null=True, description="발급 + 24시간 (11/20 결정)")
    partner_kakao_uuid = fields.CharField(
        max_length=100, null=True, description="파트너의 카카오 친구 uuid. '친구에게 보내기' 받는 사람 (12/19)"
    )
    wait_minutes = fields.IntField(default=30, description="미체크 후 파트너 알림까지 대기 시간 (30 고정으로 시작)")
    paused_reason = fields.CharField(max_length=30, null=True, description="token_expired / consent_withdrawn")
    accepted_at = fields.DatetimeField(null=True)
    ended_at = fields.DatetimeField(null=True)
    ended_by: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.User",
        related_name="ended_partner_links",
        null=True,
        on_delete=fields.SET_NULL,
        description="연결을 끊은 사람 (회원 또는 파트너)",
    )
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "partner_links"
        indexes = (OpenPartnerLinkIndex(), Index(fields=("partner_user_id",)))


class Notification(models.Model):
    """[2차] 알림 발송 이력 (ERD notifications, NOTI-002·005·006, 명세 7-G).

    회차마다 행을 먼저 넣고 보내서, 워커가 여러 번 돌아도 같은 회차·종류·채널은 한 번만 보냅니다.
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
    partner_link: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.PartnerLink",
        related_name="notifications",
        null=True,
        on_delete=fields.SET_NULL,
        description="NOTI-006 파트너 알림일 때만",
    )
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "notifications"
        # 같은 회차·종류·채널은 한 번만. 파트너가 여러 회원을 챙겨도 subject_user 로 구분 (12/19 channel 추가)
        unique_together = (("user", "subject_user", "type", "channel", "log_date", "scheduled_time"),)
        indexes = (Index(fields=("user_id", "created_at")),)
