from tortoise import fields, models

from app.models.enums import FeedbackRating, FeedbackReason, FeedbackTarget


class Feedback(models.Model):
    """[2차] 가이드·챗봇 답변 만족도 평가 (ERD feedbacks, GUIDE-008, 명세 7-B). 담당: 채민

    guide_id / chat_message_id 중 정확히 하나만 값이 있습니다(마이그레이션의 CHECK 제약).
    회원 1명이 대상 하나에 1행이고, 다시 누르면 덮어씁니다.
    """

    id = fields.BigIntField(primary_key=True)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="feedbacks", on_delete=fields.CASCADE
    )
    target_type = fields.CharEnumField(FeedbackTarget, max_length=20)
    guide: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.Guide", related_name="feedbacks", null=True, on_delete=fields.CASCADE
    )
    chat_message: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.ChatMessage", related_name="feedbacks", null=True, on_delete=fields.CASCADE
    )
    rating = fields.CharEnumField(FeedbackRating, max_length=20)
    reason = fields.CharEnumField(FeedbackReason, max_length=20, null=True, description="'아쉬움'일 때만")
    reason_text = fields.CharField(max_length=100, null=True, description="'기타'일 때만. mask_text() 거친 뒤 저장")
    prompt_version: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.PromptVersion", related_name="feedbacks", null=True, on_delete=fields.SET_NULL
    )
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "feedbacks"
        unique_together = (("user", "guide"), ("user", "chat_message"))
