from tortoise import fields, models

from app.models.enums import QuestionReason, QuestionSource, QuestionTarget


class VisitQuestion(models.Model):
    """[2차] 진료 준비 질문 목록 (ERD visit_questions, MED-015, 명세 7-E). 담당: 재경"""

    id = fields.BigIntField(primary_key=True)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="visit_questions", on_delete=fields.CASCADE
    )
    prescription: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.Prescription", related_name="visit_questions", null=True, on_delete=fields.SET_NULL
    )
    prescription_item: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.PrescriptionItem", related_name="visit_questions", null=True, on_delete=fields.SET_NULL
    )
    guide: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.Guide", related_name="visit_questions", null=True, on_delete=fields.SET_NULL
    )
    chat_message: fields.ForeignKeyNullableRelation = fields.ForeignKeyField(
        "models.ChatMessage", related_name="visit_questions", null=True, on_delete=fields.SET_NULL
    )
    source = fields.CharEnumField(QuestionSource, max_length=20)
    reason = fields.CharEnumField(QuestionReason, max_length=30)
    question_text = fields.CharField(max_length=200, description="자동 추가는 고정 문구 (LLM 생성 안 함)")
    target = fields.CharEnumField(QuestionTarget, max_length=20)
    is_asked = fields.BooleanField(default=False, description="'물어봤어요'")
    answer_memo = fields.CharField(max_length=500, null=True, description="메모로 처방을 자동 변경하지 않음")
    resolved_at = fields.DatetimeField(null=True, description="원인이 풀리면 지우지 않고 '해결됨'")
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "visit_questions"
        unique_together = (("user", "reason", "prescription_item"),)
