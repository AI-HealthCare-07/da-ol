"""진료 준비 질문 목록 서비스 (명세 7-E, REQ-MED-015). 담당: 재경

- question_text, answer_memo는 저장 시 mask_text() -> encrypt_text(), 조회 시 decrypt_text() 처리합니다(NFR-004).
  회원이 쓴 글은 회원 이름(User.name)도 이름표 없이 가립니다(2차). 자동 추가 문구는 회원 이름이 들어가지 않아 넘기지 않습니다.
- 자동 추가(source = auto)는 LLM을 호출하지 않고 상황별 고정 문구만 사용합니다.
- 같은 이유(reason)·같은 약(prescription_item_id)의 자동 질문이 이미 있으면 중복 추가하지 않고, 해결됨 상태면 다시 엽니다.
- 원인이 해소되면 삭제하지 않고 resolved_at을 기록해 '해결됨'으로 표시합니다.
- 처방 삭제(MED-004) 시 prescription_id가 ON DELETE SET NULL이므로 처방을 지우기 전 같은 트랜잭션에서 호출해야 합니다.
"""

from collections.abc import Sequence
from datetime import datetime

from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.core.crypto import decrypt_text, encrypt_text
from app.dtos.visit_question import (
    VisitQuestionCreateRequest,
    VisitQuestionItemResponse,
    VisitQuestionListResponse,
    VisitQuestionUpdateRequest,
)
from app.models.chats import ChatMessage
from app.models.enums import QuestionReason, QuestionSource, QuestionTarget
from app.models.guides import Guide
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.visit_questions import VisitQuestion
from app.services.text_rules import mask_text

REASON_DEFAULT_TARGET: dict[QuestionReason, QuestionTarget] = {
    QuestionReason.ROUTINE_CONFLICT: QuestionTarget.PHARMACY,
    QuestionReason.TIME_ADJUSTED: QuestionTarget.PHARMACY,
    QuestionReason.DUR_WARNING: QuestionTarget.PHARMACY,
    QuestionReason.CONDITION_CHECK: QuestionTarget.PHARMACY,
    QuestionReason.VERIFY_FAILED: QuestionTarget.PHARMACY,
    QuestionReason.CHAT_OUT_OF_SCOPE: QuestionTarget.HOSPITAL,
    QuestionReason.USER_WRITTEN: QuestionTarget.HOSPITAL,
}

REASON_LABELS: dict[QuestionReason, str] = {
    QuestionReason.ROUTINE_CONFLICT: "일과로 복용 조건을 지키기 어려워요",
    QuestionReason.TIME_ADJUSTED: "처방 조건과 다른 시간으로 변경했어요",
    QuestionReason.DUR_WARNING: "병용 주의·같은 성분 중복 안내가 있어요",
    QuestionReason.CONDITION_CHECK: "복용 조건·시간 확인이 필요해요",
    QuestionReason.VERIFY_FAILED: "약 정보를 의사·약사에게 확인해 주세요",
    QuestionReason.CHAT_OUT_OF_SCOPE: "처방 변경·진단 관련 상담 질문이에요",
    QuestionReason.USER_WRITTEN: "직접 작성한 질문이에요",
}

BUTTON_ALLOWED_REASONS: set[QuestionReason] = {
    QuestionReason.VERIFY_FAILED,
    QuestionReason.CHAT_OUT_OF_SCOPE,
}


class VisitQuestionNotFoundError(LookupError):
    """질문 또는 연결 대상(처방·약·가이드·챗봇 답변)을 찾을 수 없거나 다른 회원의 데이터."""


class VisitQuestionRuleError(ValueError):
    """비즈니스 규칙 위반 (라우터가 422 VALIDATION_ERROR의 fields[field]로 변환)."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


def _encrypt_sensitive_text(text: str, user_name: str | None = None) -> str:
    """개인정보를 가린 뒤 AES-256으로 암호화합니다(NFR-004)."""
    return encrypt_text(mask_text(text, user_name))


def _decrypt_optional_text(cipher: str | None) -> str | None:
    return decrypt_text(cipher) if cipher else None


def _build_pharmacy_auto_text(reason: QuestionReason, drug_name: str, detail: str) -> str:
    if reason == QuestionReason.ROUTINE_CONFLICT:
        if detail:
            return f"생활 일과상 {drug_name}의 복용 조건({detail})을 지키기 어려운데, 언제 복용하면 될까요?"
        return f"생활 일과와 복용 시간이 맞지 않는데, {drug_name}은 언제 복용하면 될까요?"
    if reason == QuestionReason.TIME_ADJUSTED:
        if detail:
            return f"{drug_name}의 복용 시간을 {detail}(으)로 조정했는데, 이렇게 복용해도 괜찮을까요?"
        return f"{drug_name}의 복용 시간을 처방 조건과 다르게 변경했는데, 이렇게 복용해도 괜찮을까요?"
    if reason == QuestionReason.DUR_WARNING:
        if detail:
            return f"{drug_name}과(와) 함께 복용 중인 약({detail})에 병용 주의 또는 동일 성분 중복 안내가 있는데, 같이 복용해도 될까요?"
        return f"{drug_name}에 병용 주의 또는 동일 성분 중복 안내가 있는데, 함께 복용해도 될까요?"
    if reason == QuestionReason.CONDITION_CHECK:
        if detail:
            return f"{drug_name}의 정확한 복용 시간과 복용 조건({detail})을 확인하고 싶어요."
        return f"{drug_name}의 정확한 복용 시간과 복용 조건을 확인하고 싶어요."
    return f"{drug_name}의 효능과 복용 시 주의사항에 대해 자세히 확인하고 싶어요."


def build_auto_question_text(
    reason: QuestionReason,
    *,
    drug_name: str,
    context_detail: str | None = None,
) -> str:
    """상황별 고정 질문 문구 생성 (LLM 미사용, 최대 200자)."""
    detail = (context_detail or "").strip()
    if reason == QuestionReason.CHAT_OUT_OF_SCOPE:
        text = detail or "현재 복용 중인 약의 용량 조정이나 처방 변경이 필요한지 상담하고 싶어요."
    elif reason == QuestionReason.USER_WRITTEN:
        text = detail
    else:
        text = _build_pharmacy_auto_text(reason, drug_name, detail)
    return text[:200]


def _to_item_response(question: VisitQuestion) -> VisitQuestionItemResponse:
    prescription = getattr(question, "prescription", None)
    item = getattr(question, "prescription_item", None)
    return VisitQuestionItemResponse(
        id=question.id,
        source=question.source,
        reason=question.reason,
        reason_label=REASON_LABELS[question.reason],
        question_text=decrypt_text(question.question_text),
        target=question.target,
        prescription_id=question.prescription_id,
        prescription_item_id=question.prescription_item_id,
        drug_name=item.drug_name_raw if item is not None else None,
        hospital_name=prescription.hospital_name if prescription is not None else None,
        guide_id=question.guide_id,
        chat_message_id=question.chat_message_id,
        is_asked=question.is_asked,
        answer_memo=_decrypt_optional_text(question.answer_memo),
        is_resolved=question.resolved_at is not None,
        resolved_at=question.resolved_at,
        created_at=question.created_at,
    )


async def list_questions(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    *,
    target: QuestionTarget | None = None,
) -> VisitQuestionListResponse:
    """진료 준비 질문 목록과 병원·약국별 개수 조회."""
    all_rows = (
        await VisitQuestion.filter(user_id=user_id).using_db(conn).prefetch_related("prescription", "prescription_item")
    )
    sorted_rows = sorted(
        all_rows,
        key=lambda q: (q.resolved_at is not None, q.is_asked, -q.created_at.timestamp(), -q.id),
    )
    hospital_count = sum(1 for q in sorted_rows if q.target == QuestionTarget.HOSPITAL)
    pharmacy_count = sum(1 for q in sorted_rows if q.target == QuestionTarget.PHARMACY)
    filtered = [q for q in sorted_rows if target is None or q.target == target]
    return VisitQuestionListResponse(
        hospital_count=hospital_count,
        pharmacy_count=pharmacy_count,
        questions=[_to_item_response(q) for q in filtered],
    )


async def _validate_prescription_ref(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    prescription_id: int | None,
    prescription_item_id: int | None,
) -> int | None:
    """처방·처방 약 참조가 본인 소유인지 검증하고 확정된 prescription_id를 반환."""
    if prescription_item_id is not None:
        item = (
            await PrescriptionItem.filter(id=prescription_item_id, prescription__user_id=user_id).using_db(conn).first()
        )
        if item is None:
            raise VisitQuestionNotFoundError("처방 약을 찾을 수 없어요")
        if prescription_id is not None and item.prescription_id != prescription_id:
            raise VisitQuestionRuleError("prescription_item_id", "처방과 약 정보가 일치하지 않아요")
        return item.prescription_id

    if prescription_id is not None:
        exists = await Prescription.filter(id=prescription_id, user_id=user_id).using_db(conn).exists()
        if not exists:
            raise VisitQuestionNotFoundError("처방을 찾을 수 없어요")

    return prescription_id


async def _validate_references(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    req: VisitQuestionCreateRequest,
) -> tuple[int | None, int | None, int | None, int | None]:
    """연결된 처방·약·가이드·챗봇 메시지가 본인 소유이고 같은 처방인지 검증."""
    prescription_id = await _validate_prescription_ref(conn, user_id, req.prescription_id, req.prescription_item_id)
    guide_id = req.guide_id
    chat_message_id = req.chat_message_id

    if guide_id is not None:
        guide = await Guide.filter(id=guide_id, user_id=user_id).using_db(conn).first()
        if guide is None:
            raise VisitQuestionNotFoundError("가이드를 찾을 수 없어요")
        if prescription_id is not None and guide.prescription_id != prescription_id:
            raise VisitQuestionRuleError("guide_id", "가이드와 처방 정보가 일치하지 않아요")
        if prescription_id is None:
            prescription_id = guide.prescription_id

    if chat_message_id is not None:
        message = (
            await ChatMessage.filter(id=chat_message_id, session__user_id=user_id, session__deleted_at__isnull=True)
            .using_db(conn)
            .first()
        )
        if message is None:
            raise VisitQuestionNotFoundError("답변을 찾을 수 없어요")

    return prescription_id, req.prescription_item_id, guide_id, chat_message_id


def _resolve_reason_and_target(req: VisitQuestionCreateRequest) -> tuple[QuestionReason, QuestionTarget]:
    if req.source == QuestionSource.AUTO:
        raise VisitQuestionRuleError("source", "자동 질문은 직접 생성할 수 없어요")

    if req.source == QuestionSource.MANUAL:
        reason = req.reason or QuestionReason.USER_WRITTEN
    else:
        if req.reason is not None:
            reason = req.reason
        elif req.guide_id is not None:
            reason = QuestionReason.VERIFY_FAILED
        elif req.chat_message_id is not None:
            reason = QuestionReason.CHAT_OUT_OF_SCOPE
        else:
            raise VisitQuestionRuleError("source", "추가할 가이드 또는 챗봇 답변 정보가 필요해요")

        if reason not in BUTTON_ALLOWED_REASONS:
            raise VisitQuestionRuleError("reason", "버튼으로 추가할 수 없는 질문 유형이에요")

    target = req.target or REASON_DEFAULT_TARGET[reason]
    return reason, target


async def create_question(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    req: VisitQuestionCreateRequest,
    user_name: str | None = None,
) -> VisitQuestionItemResponse:
    """질문 직접 추가(manual) 또는 '진료 준비에 추가' 버튼(button) 저장."""
    reason, target = _resolve_reason_and_target(req)
    prescription_id, prescription_item_id, guide_id, chat_message_id = await _validate_references(conn, user_id, req)

    if chat_message_id is not None and reason == QuestionReason.CHAT_OUT_OF_SCOPE:
        existing_chat_q = (
            await VisitQuestion.filter(
                user_id=user_id,
                reason=reason,
                chat_message_id=chat_message_id,
            )
            .using_db(conn)
            .prefetch_related("prescription", "prescription_item")
            .first()
        )
        if existing_chat_q is not None:
            return _to_item_response(existing_chat_q)

    question = await VisitQuestion.create(
        using_db=conn,
        user_id=user_id,
        prescription_id=prescription_id,
        prescription_item_id=prescription_item_id,
        guide_id=guide_id,
        chat_message_id=chat_message_id,
        source=req.source,
        reason=reason,
        question_text=_encrypt_sensitive_text(req.question_text, user_name),
        target=target,
    )
    await question.fetch_related("prescription", "prescription_item")
    return _to_item_response(question)


def _apply_content_updates(
    question: VisitQuestion, req: VisitQuestionUpdateRequest, fields_set: set[str], user_name: str | None
) -> list[str]:
    update_fields: list[str] = []
    if "question_text" in fields_set:
        if req.question_text is None:
            raise VisitQuestionRuleError("question_text", "질문 내용을 입력해 주세요")
        if question.source != QuestionSource.MANUAL:
            raise VisitQuestionRuleError("question_text", "직접 작성한 질문만 내용을 수정할 수 있어요")
        question.question_text = _encrypt_sensitive_text(req.question_text, user_name)
        update_fields.append("question_text")

    if "answer_memo" in fields_set:
        question.answer_memo = _encrypt_sensitive_text(req.answer_memo, user_name) if req.answer_memo else None
        update_fields.append("answer_memo")

    return update_fields


def _apply_status_updates(question: VisitQuestion, req: VisitQuestionUpdateRequest, fields_set: set[str]) -> list[str]:
    update_fields: list[str] = []
    if "target" in fields_set:
        if req.target is None:
            raise VisitQuestionRuleError("target", "대상을 선택해 주세요")
        question.target = req.target
        update_fields.append("target")

    if "is_asked" in fields_set:
        if req.is_asked is None:
            raise VisitQuestionRuleError("is_asked", "확인 여부를 선택해 주세요")
        question.is_asked = req.is_asked
        update_fields.append("is_asked")

    return update_fields


async def update_question(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    question_id: int,
    req: VisitQuestionUpdateRequest,
    user_name: str | None = None,
) -> VisitQuestionItemResponse:
    """병원/약국 이동, '물어봤어요' 체크, 답변 메모, 직접 작성 질문 수정."""
    question = (
        await VisitQuestion.filter(id=question_id, user_id=user_id)
        .using_db(conn)
        .prefetch_related("prescription", "prescription_item")
        .first()
    )
    if question is None:
        raise VisitQuestionNotFoundError("질문을 찾을 수 없어요")

    fields_set = req.model_fields_set
    update_fields = _apply_content_updates(question, req, fields_set, user_name)
    update_fields += _apply_status_updates(question, req, fields_set)
    if update_fields:
        await question.save(using_db=conn, update_fields=update_fields)

    return _to_item_response(question)


async def delete_question(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    question_id: int,
) -> None:
    """질문 삭제."""
    deleted = await VisitQuestion.filter(id=question_id, user_id=user_id).using_db(conn).delete()
    if not deleted:
        raise VisitQuestionNotFoundError("질문을 찾을 수 없어요")


# ---- 타 기능 연동용 내부 공용 함수 (MED-004·007·008·009·010, VERI-005, 연결 예정) ----


async def add_auto_question(
    conn: BaseDBAsyncClient | None,
    *,
    user_id: int,
    reason: QuestionReason,
    prescription_id: int,
    prescription_item_id: int,
    drug_name: str,
    context_detail: str | None = None,
) -> VisitQuestion:
    """상황 발생 시 고정 문구로 자동 질문 추가 (같은 이유·같은 약 중복 방지)."""
    encrypted_text = _encrypt_sensitive_text(
        build_auto_question_text(reason, drug_name=drug_name, context_detail=context_detail)
    )
    target = REASON_DEFAULT_TARGET[reason]

    existing = (
        await VisitQuestion.filter(
            user_id=user_id,
            source=QuestionSource.AUTO,
            reason=reason,
            prescription_item_id=prescription_item_id,
        )
        .using_db(conn)
        .first()
    )
    if existing is not None:
        if existing.resolved_at is not None:
            existing.resolved_at = None
            existing.is_asked = False
            existing.question_text = encrypted_text
            existing.target = target
            await existing.save(using_db=conn, update_fields=["resolved_at", "is_asked", "question_text", "target"])
        return existing

    return await VisitQuestion.create(
        using_db=conn,
        user_id=user_id,
        prescription_id=prescription_id,
        prescription_item_id=prescription_item_id,
        source=QuestionSource.AUTO,
        reason=reason,
        question_text=encrypted_text,
        target=target,
    )


async def resolve_questions_for_item(
    conn: BaseDBAsyncClient | None,
    *,
    user_id: int,
    prescription_item_id: int,
    reasons: Sequence[QuestionReason] | None = None,
) -> int:
    """일과 변경·처방 수정으로 원인이 풀리면 지우지 않고 '해결됨'으로 표시."""
    query = VisitQuestion.filter(
        user_id=user_id,
        prescription_item_id=prescription_item_id,
        resolved_at__isnull=True,
    ).using_db(conn)
    if reasons is not None:
        query = query.filter(reason__in=list(reasons))
    return await query.update(resolved_at=datetime.now(tz=config.TIMEZONE))


async def delete_unasked_auto_questions_for_prescription(
    conn: BaseDBAsyncClient | None,
    *,
    user_id: int,
    prescription_id: int,
) -> int:
    """처방 삭제(MED-004) 시 해당 처방에서 자동으로 생긴 질문 중 '물어봤어요'가 없는 것 삭제.

    주의: visit_questions.prescription_id는 ON DELETE SET NULL이므로 처방을 지우기 전에
    같은 트랜잭션 안에서 호출해야 합니다.
    """
    return (
        await VisitQuestion.filter(
            user_id=user_id,
            prescription_id=prescription_id,
            source=QuestionSource.AUTO,
            is_asked=False,
        )
        .using_db(conn)
        .delete()
    )
