from tortoise import fields, models

from app.models.enums import QuestionReason, QuestionSource, QuestionTarget


class VisitQuestion(models.Model):
    """[2차] 진료 준비 질문 목록 (ERD visit_questions, MED-015, 명세 7-E). 담당: 재경

    - question_text, answer_memo는 저장 시 mask_text() -> encrypt_text(), 조회 시 decrypt_text() 처리합니다.
    - (user_id, reason, prescription_item_id) 중복 방지는 source = 'auto' 행에만 부분 유니크 인덱스로 적용합니다.
    """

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
    question_text = fields.TextField(description="질문 내용 (마스킹 후 AES-256 암호화, DTO에서 최대 200자 검사)")
    target = fields.CharEnumField(QuestionTarget, max_length=20)
    is_asked = fields.BooleanField(default=False, description="'물어봤어요'")
    answer_memo = fields.TextField(
        null=True, description="답변 메모 (마스킹 후 AES-256 암호화, DTO에서 최대 500자 검사)"
    )
    resolved_at = fields.DatetimeField(null=True, description="원인이 풀리면 지우지 않고 '해결됨'")
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "visit_questions"
        indexes = (("user_id", "reason", "prescription_item_id"),)
