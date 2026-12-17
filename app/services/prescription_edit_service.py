"""처방 수정·삭제 (명세 4-11 PATCH·DELETE /prescriptions/{prescription_id}, REQ-MED-004). 명세·구현: 민정

한 트랜잭션으로 바꾸고 이 함수가 커밋합니다. 잠금은 다른 시간표 함수와 같은 순서(회원 → 약 → 기록)입니다.
"""

from datetime import datetime

from tortoise.transactions import in_transaction

from app.dtos.prescription import PrescriptionUpdateRequest
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import User
from app.services.prescription_query import MAX_TOTAL_DAYS, PrescriptionItemNotFoundError, PrescriptionNotFoundError
from app.services.prescription_service import (
    MAX_DOSE_TEXT,
    MAX_HOSPITAL_NAME,
    MAX_MEMO,
    PrescriptionValidationError,
)

INFO_FIELDS = ("hospital_name", "prescribed_date", "memo")
EMPTY_BODY_MESSAGE = "고칠 내용을 보내 주세요"


async def update_prescription(
    user_id: int, prescription_id: int, req: PrescriptionUpdateRequest, *, now: datetime | None = None
) -> None:
    """보낸 칸만 바꿉니다. `null`이면 지웁니다. 처방일을 바꿔도 약의 `start_date`는 그대로입니다(4-11)."""
    sent = req.model_fields_set
    errors = validate_update(req)
    if errors:
        raise PrescriptionValidationError(errors)
    async with in_transaction() as conn:
        await User.filter(id=user_id).using_db(conn).select_for_update().get()
        prescription = (
            await Prescription.filter(id=prescription_id, user_id=user_id).using_db(conn).select_for_update().first()
        )
        if prescription is None:
            raise PrescriptionNotFoundError(prescription_id)
        # 약 행은 id 순으로 잠금(recalculate_schedule()과 같은 회원 → 약 순서). 이 처방의 약이 아니면 404
        items = {
            i.id: i
            for i in await PrescriptionItem.filter(prescription_id=prescription.id)
            .using_db(conn)
            .order_by("id")
            .select_for_update()
        }
        for change in req.items:
            if change.prescription_item_id not in items:
                raise PrescriptionItemNotFoundError(change.prescription_item_id)
        info = [name for name in INFO_FIELDS if name in sent]
        for name in info:
            setattr(prescription, name, getattr(req, name))
        if info:
            await prescription.save(using_db=conn, update_fields=info)


def validate_update(req: PrescriptionUpdateRequest) -> dict[str, str]:
    """DB를 보기 전에 하는 칸 검사. 상한·문구는 POST /prescriptions와 같습니다(4-11 표). 칸은 입력 경로."""
    sent = req.model_fields_set
    if not ({*INFO_FIELDS} & sent or req.items):  # 빈 Body, 모르는 칸만, items: []만
        return {"body": EMPTY_BODY_MESSAGE}
    errors: dict[str, str] = {}
    if req.hospital_name is not None and len(req.hospital_name.strip()) > MAX_HOSPITAL_NAME:
        errors["hospital_name"] = f"병원 이름은 {MAX_HOSPITAL_NAME}자까지 입력할 수 있어요"
    if req.memo is not None and len(req.memo.strip()) > MAX_MEMO:
        errors["memo"] = f"메모는 {MAX_MEMO}자까지 입력할 수 있어요"
    seen: set[int] = set()
    for i, change in enumerate(req.items):
        path = f"items[{i}]"
        if change.prescription_item_id in seen:
            errors[f"{path}.prescription_item_id"] = "같은 약이 두 번 있어요"
        seen.add(change.prescription_item_id)
        item_sent = change.model_fields_set
        if "dose_per_time" in item_sent:  # null도 빈 값으로 봄(1회 용량은 꼭 있어야 함)
            text = change.dose_per_time.text.strip() if change.dose_per_time else ""
            if not text:
                errors[f"{path}.dose_per_time.text"] = "1회 용량을 입력해 주세요"
            elif len(text) > MAX_DOSE_TEXT:
                errors[f"{path}.dose_per_time.text"] = f"1회 용량은 {MAX_DOSE_TEXT}자까지 입력할 수 있어요"
        if "total_days" in item_sent and not (change.total_days and 1 <= change.total_days <= MAX_TOTAL_DAYS):
            errors[f"{path}.total_days"] = f"복용 일수는 1~{MAX_TOTAL_DAYS}일로 입력해 주세요"
    return errors
