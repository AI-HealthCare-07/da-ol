"""처방 수정·삭제 (명세 4-11 PATCH·DELETE /prescriptions/{prescription_id}, REQ-MED-004). 명세·구현: 민정

한 트랜잭션으로 바꾸고 이 함수가 커밋합니다. 잠금은 다른 시간표 함수와 같은 순서(회원 → 약 → 기록)입니다.
"""

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.transactions import in_transaction

from app.core import config
from app.dtos.prescription import PrescriptionItemUpdate, PrescriptionUpdateRequest
from app.models.enums import DoseConditionType, IntakeStatus
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, Prescription, PrescriptionItem
from app.models.users import User
from app.services.daily_routine import Routines, dose_datetime, routine_day
from app.services.daily_routine_service import load_routines
from app.services.intake_service import judge_flower
from app.services.prescription_query import (
    MAX_TOTAL_DAYS,
    PrescriptionItemNotFoundError,
    PrescriptionNotFoundError,
    item_end_date,
)
from app.services.prescription_service import (
    MAX_DOSE_AMOUNT,
    MAX_DOSE_TEXT,
    MAX_DOSE_UNIT,
    MAX_HOSPITAL_NAME,
    MAX_MEMO,
    PrescriptionValidationError,
    rebuild_future_logs,
    schedule_use_times,
    update_schedule_rows,
)
from app.services.text_rules import parse_dose_text
from app.services.visit_question_service import delete_unasked_auto_questions_for_prescription

INFO_FIELDS = ("hospital_name", "prescribed_date", "memo")
EMPTY_BODY_MESSAGE = "고칠 내용을 보내 주세요"


async def update_prescription(
    user_id: int, prescription_id: int, req: PrescriptionUpdateRequest, *, now: datetime | None = None
) -> None:
    """보낸 칸만 바꿉니다. `null`이면 지웁니다. 처방일을 바꿔도 약의 `start_date`는 그대로입니다(4-11)."""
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
        items = await _lock_items(conn, prescription.id, req)
        now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
        routines = await load_routines(conn, user_id)
        for i, change in enumerate(req.items):
            item = items[change.prescription_item_id]
            if change.dose_per_time is not None:  # 빈 값은 validate_update()가 이미 막음
                await _change_dose_text(conn, item, change.dose_per_time.text.strip(), routines, now_kst)
            if change.total_days is not None and change.total_days != item.total_days:
                await _change_total_days(conn, user_id, item, change.total_days, routines, now_kst, path=f"items[{i}]")
        await _save_info(conn, prescription, req)


async def _lock_items(
    conn: BaseDBAsyncClient, prescription_id: int, req: PrescriptionUpdateRequest
) -> dict[int, PrescriptionItem]:
    """그 처방의 약 행을 id 순으로 잠금(recalculate_schedule()과 같은 회원 → 약 순서). 이 처방의 약이 아니면 404."""
    items = {
        i.id: i
        for i in await PrescriptionItem.filter(prescription_id=prescription_id)
        .using_db(conn)
        .order_by("id")
        .select_for_update()
    }
    for change in req.items:
        if change.prescription_item_id not in items:
            raise PrescriptionItemNotFoundError(change.prescription_item_id)
    return items


async def _save_info(conn: BaseDBAsyncClient, prescription: Prescription, req: PrescriptionUpdateRequest) -> None:
    """병원명·처방일·메모 중 보낸 칸만. POST /prescriptions와 같이 앞뒤 공백을 지우고 빈 글자면 null."""
    info = [name for name in INFO_FIELDS if name in req.model_fields_set]
    for name in info:
        value = getattr(req, name)
        if isinstance(value, str):
            value = value.strip() or None
        setattr(prescription, name, value)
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
        errors.update(_item_errors(change, path))
    return errors


def _item_errors(change: PrescriptionItemUpdate, path: str) -> dict[str, str]:
    """약 한 줄의 칸 검사(validate_update()). 칸은 입력 경로."""
    errors: dict[str, str] = {}
    item_sent = change.model_fields_set
    if not {"dose_per_time", "total_days"} & item_sent:  # 약 id만 보냄
        errors[path] = EMPTY_BODY_MESSAGE
    if "dose_per_time" in item_sent:  # null도 빈 값으로 봄(1회 용량은 꼭 있어야 함)
        text = change.dose_per_time.text.strip() if change.dose_per_time else ""
        if not text:
            errors[f"{path}.dose_per_time.text"] = "1회 용량을 입력해 주세요"
        elif len(text) > MAX_DOSE_TEXT:
            errors[f"{path}.dose_per_time.text"] = f"1회 용량은 {MAX_DOSE_TEXT}자까지 입력할 수 있어요"
    if "total_days" in item_sent and not (change.total_days and 1 <= change.total_days <= MAX_TOTAL_DAYS):
        errors[f"{path}.total_days"] = f"복용 일수는 1~{MAX_TOTAL_DAYS}일로 입력해 주세요"
    return errors


async def _change_dose_text(
    conn: BaseDBAsyncClient, item: PrescriptionItem, text: str, routines: Routines, now_kst: datetime
) -> None:
    """1회 용량 문구를 바꾸고 지금 이후 pending 기록의 문구만 바꿉니다(4-11 처리 순서 3).

    기록을 지우고 다시 만들지 않습니다(id·오늘 칸 그대로). 지난 기록·taken·missed는 스냅샷이라 그대로 둡니다.
    숫자·단위는 POST /prescriptions와 같은 규칙: 읽혔고 최소·최대가 같을 때만 숫자, 단위는 10자 이내일 때만.
    """
    dose = parse_dose_text(text)
    item.dose_text = text
    item.dose_amount = _dose_amount(dose["min"]) if dose["parsed"] and dose["min"] == dose["max"] else None  # type: ignore[assignment]
    unit = (dose["unit"] or "").strip()
    item.dose_unit = unit if unit and len(unit) <= MAX_DOSE_UNIT else None  # type: ignore[assignment]
    await item.save(using_db=conn, update_fields=["dose_text", "dose_amount", "dose_unit"])

    today = routine_day(routines, now_kst)
    pending = await IntakeLog.filter(
        prescription_item_id=item.id, log_date__gte=today, status=IntakeStatus.PENDING
    ).using_db(conn)
    future = [log.id for log in pending if dose_datetime(routines, log.log_date, log.scheduled_time) >= now_kst]
    if future:
        await IntakeLog.filter(id__in=future).using_db(conn).update(dose_text=text)


def _dose_amount(value: float | None) -> Decimal | None:
    """prescription_items.dose_amount(소수 셋째 자리, 99999.999까지)에 들어가는 값만. 아니면 None."""
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    if amount <= 0 or amount > MAX_DOSE_AMOUNT or amount != amount.quantize(Decimal("0.001")):
        return None
    return amount


async def _change_total_days(
    conn: BaseDBAsyncClient,
    user_id: int,
    item: PrescriptionItem,
    total_days: int,
    routines: Routines,
    now_kst: datetime,
    *,
    path: str,
) -> None:
    """복용 일수를 바꾸고 지금 이후 pending 기록을 새 종료일까지 다시 만듭니다(4-11 처리 순서 4).

    rebuild_future_logs()가 지금 이후 pending만 지우고 새 종료일까지 다시 만들어, 늘린 날은 생기고 taken·missed는
    그대로입니다. 끝난 약을 늘려 다시 복용 중이 되면 그 약의 시간표 행을 지금 일과로 다시 계산합니다
    (일과 저장은 복용 중인 약만 다시 계산해서, 끝난 약은 옛 일과 시각이 남아 있음).
    """
    today = routine_day(routines, now_kst)
    was_ended = item_end_date(item) < today
    if item.start_date + timedelta(days=total_days - 1) < today:  # 값이 바뀔 때만 부름(같은 값은 검사 안 함, 4-11 표)
        raise PrescriptionValidationError({f"{path}.total_days": "오늘 이전에 끝나게 바꿀 수 없어요"})
    item.total_days = total_days
    await item.save(using_db=conn, update_fields=["total_days"])
    conditions = await (
        DoseCondition.filter(prescription_item_id=item.id)
        .using_db(conn)
        .order_by("slot_no")
        .prefetch_related("schedules")
    )
    timed = [c for c in conditions if c.condition_type != DoseConditionType.AS_NEEDED]
    if was_ended and item_end_date(item) >= today and timed:
        try:
            use_times, skipped = await update_schedule_rows(conn, timed, routines)
        except PrescriptionValidationError as e:  # 지금 일과로 계산하면 두 회차가 같은 시각
            raise PrescriptionValidationError({f"{path}.total_days": e.fields["timing"]}) from None
    else:
        use_times, skipped = schedule_use_times(timed, routines)
    await rebuild_future_logs(conn, user_id, item, use_times, routines, now_kst, skipped)
    # 오늘 기록이 생기거나 지워졌을 수 있음. 지난 날 꽃은 그대로(4-11)
    await judge_flower(conn, user_id, today, today=today)


async def delete_prescription(user_id: int, prescription_id: int, *, now: datetime | None = None) -> None:
    """처방을 지웁니다. 약·조건·시간표·복용 기록·가이드는 DB가 함께 지움(CASCADE, 4-11 처리 순서 3).

    이어서 먹는 약의 `continued_from_item_id`는 DB가 비움(SET NULL). 없는 처방·다른 회원 처방은 PrescriptionNotFoundError.
    """
    async with in_transaction() as conn:
        await User.filter(id=user_id).using_db(conn).select_for_update().get()
        prescription = (
            await Prescription.filter(id=prescription_id, user_id=user_id).using_db(conn).select_for_update().first()
        )
        if prescription is None:
            raise PrescriptionNotFoundError(prescription_id)
        # 처방을 지우면 질문의 prescription_id가 비어(SET NULL) 못 찾으니 먼저(4-11 처리 순서 2, 7-E)
        await delete_unasked_auto_questions_for_prescription(conn, user_id=user_id, prescription_id=prescription.id)
        await prescription.delete(using_db=conn)
        now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
        # 오늘(회원 일과 기준) 남은 기록으로 꽃 다시 판정. 지난 날 꽃은 그대로(4-11 처리 순서 5·비고)
        today = routine_day(await load_routines(conn, user_id), now_kst)
        await judge_flower(conn, user_id, today, today=today)
