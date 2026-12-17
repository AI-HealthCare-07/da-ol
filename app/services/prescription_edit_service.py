"""처방 수정·삭제 (명세 4-11 PATCH·DELETE /prescriptions/{prescription_id}, REQ-MED-004). 명세·구현: 민정

한 트랜잭션으로 바꾸고 이 함수가 커밋합니다. 잠금은 다른 시간표 함수와 같은 순서(회원 → 약 → 기록)입니다.
"""

from datetime import datetime

from tortoise.transactions import in_transaction

from app.dtos.prescription import PrescriptionUpdateRequest
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import User
from app.services.prescription_query import PrescriptionItemNotFoundError, PrescriptionNotFoundError

INFO_FIELDS = ("hospital_name", "prescribed_date", "memo")


async def update_prescription(
    user_id: int, prescription_id: int, req: PrescriptionUpdateRequest, *, now: datetime | None = None
) -> None:
    """보낸 칸만 바꿉니다. `null`이면 지웁니다. 처방일을 바꿔도 약의 `start_date`는 그대로입니다(4-11)."""
    sent = req.model_fields_set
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
