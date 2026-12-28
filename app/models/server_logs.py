from tortoise import fields, models


class ServerLog(models.Model):
    """API 요청·미처리 500 오류 로그 (REQ-NFR-010 확장).

    쿼리스트링·헤더·요청 본문·예외 원문·스택 트레이스·개인정보는 저장하지 않습니다.
    """

    id = fields.BigIntField(primary_key=True)
    level = fields.CharField(max_length=16, db_index=True)
    logger_name = fields.CharField(max_length=64, db_index=True)
    method = fields.CharField(max_length=10)
    path = fields.CharField(max_length=255)
    status_code = fields.IntField(db_index=True)
    latency_ms = fields.IntField(null=True)
    error_type = fields.CharField(max_length=100, null=True)
    at = fields.CharField(max_length=255, null=True)
    app_at = fields.CharField(max_length=255, null=True)
    # 회원 탈퇴·삭제와 FK 잠금/충돌을 피하기 위해 FK 없이 숫자 ID만 보관
    user_id = fields.BigIntField(null=True, db_index=True)
    created_at = fields.DatetimeField(auto_now_add=True, db_index=True)

    class Meta:
        table = "server_logs"
