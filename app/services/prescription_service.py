"""처방 저장 공용 함수 (명세 4장 `[내부] create_prescription()`). 담당: 민정

OCR 확정(`POST /scans/{scan_id}/confirm`, 채민)과 직접 입력(`POST /prescriptions`, 민정)이 모두
`create_prescription()`을 불러 저장 로직이 하나로 유지됩니다. 입력 이름 → ERD 이름 변환은 이 파일에서만 합니다.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import BackgroundTasks, status
from pydantic import ValidationError
from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.core.exceptions import AppError, ErrorCode, field_key, field_message
from app.dtos.prescription import (
    ConditionToConfirm,
    CreatedItem,
    CreatedSchedule,
    DoseIn,
    DrugIn,
    ManualItem,
    ManualPrescriptionResponse,
    ManualSchedule,
    PrescriptionCreated,
    PrescriptionIn,
    ScheduleRecalculated,
)
from app.dtos.scan import ConditionReason
from app.models.documents import MedicalDocument
from app.models.drugs import Drug
from app.models.enums import (
    CycleType,
    DayType,
    DocumentStatus,
    DoseConditionType,
    IntakeStatus,
    MealType,
    ParsedBy,
    PrescriptionSource,
    PrescriptionStatus,
    QuestionReason,
    ScheduleStatus,
    TimeBasis,
)
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, Prescription, PrescriptionItem
from app.models.users import User
from app.services.daily_routine import (
    DEFAULT_ROUTINE,
    Routine,
    RoutineDay,
    Routines,
    dose_datetime,
    is_weekend,
    routine_day,
)
from app.services.daily_routine_service import load_routines
from app.services.demo_limits import check_demo_llm_budget, check_demo_manual_limit
from app.services.guide_service import start_guide_generation
from app.services.intake_service import judge_flower
from app.services.prescription_query import (
    MAX_TOTAL_DAYS,
    dose_reason,
    dose_schedule_status,
    format_condition_label,
    schedule_for,
)
from app.services.text_rules import has_sure_non_oral_word
from app.services.visit_question_service import add_auto_question, resolve_questions_for_item

# ---------------------------------------------------------------------------
# 규칙 값 (명세 4장 POST /prescriptions 표, create_prescription() 처리 순서 1)
# ---------------------------------------------------------------------------
MAX_DRUGS = 20  # 직접 입력
MAX_DRUG_NAME_MANUAL = 200
MAX_DRUG_NAME = 500  # prescription_items.drug_name_raw
MAX_DOSE_TEXT = 50  # prescription_items.dose_text
MAX_DOSE_UNIT = 10
MAX_HOSPITAL_NAME = 100
MAX_MEMO = 500
MAX_SOURCE_PHRASE = 100  # dose_conditions.source_phrase
MAX_OFFSET_MIN = 120
MAX_DOSE_AMOUNT = Decimal("99999.999")  # DecimalField(max_digits=8, decimal_places=3)

MEAL_TIMINGS = {DoseConditionType.AFTER_MEAL.value, DoseConditionType.BEFORE_MEAL.value}
ALLOWED_TIMINGS = MEAL_TIMINGS | {DoseConditionType.BEDTIME.value}
ALLOWED_MEALS = {m.value for m in MealType}
ALLOWED_PARSED_BY = {ParsedBy.RULE.value, ParsedBy.USER.value}  # llm은 2차(4-8 E9)
MEAL_ORDER = [MealType.BREAKFAST.value, MealType.LUNCH.value, MealType.DINNER.value]


class PrescriptionValidationError(Exception):
    """입력 검증 실패. 부른 API가 `VALIDATION_ERROR`(422)로 바꿉니다. `fields`는 입력 이름 경로(`drugs[1].total_days`)."""

    def __init__(self, fields: dict[str, str]) -> None:
        super().__init__("prescription validation failed")
        self.fields = fields


# ---------------------------------------------------------------------------
# 1. 입력 검증 (DB 없이)
# ---------------------------------------------------------------------------
class _Errors:
    """`{경로: 사유}` 모음. 한 칸에 사유가 여러 개면 첫 번째만 남깁니다(1-1)."""

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        self.fields: dict[str, str] = {}

    def add(self, path: str, message: str) -> None:
        self.fields.setdefault(f"{self.prefix}.{path}", message)


def validate_drug_input(drug: DrugIn, *, index: int, manual: bool) -> dict[str, str]:
    """약 한 줄을 검사해 `{경로: 사유}`를 돌려줍니다(문제 없으면 빈 dict).

    두 API 공통 규칙에 더해 `manual=True`면 직접 입력 규칙(명세 4장 POST /prescriptions 표)까지 봅니다.
    `drug_id`가 실제로 있는지·먹는 약인지는 DB가 필요해서 `create_prescription()`에서 봅니다.
    """
    errors = _Errors(f"drugs[{index}]")
    _check_name(drug, errors, manual=manual)
    _check_dose_amount(drug, errors, manual=manual)
    _check_counts(drug, errors)
    _check_dosage(drug, errors, manual=manual)
    return errors.fields


def _check_name(drug: DrugIn, errors: _Errors, *, manual: bool) -> None:
    name = drug.drug_name.strip()
    limit = MAX_DRUG_NAME_MANUAL if manual else MAX_DRUG_NAME
    if not name:
        errors.add("drug_name", "약 이름을 입력해 주세요")
    elif len(name) > limit:
        errors.add("drug_name", f"약 이름은 {limit}자까지 입력할 수 있어요")
    elif has_sure_non_oral_word(name):  # drug_id가 없는 줄(이름만 저장)도 막으려고 이름으로 봄(text_rules.py)
        errors.add("drug_name", "먹는 약만 등록할 수 있어요")


def _check_dose_amount(drug: DrugIn, errors: _Errors, *, manual: bool) -> None:
    dpt = drug.dose_per_time
    if manual:  # 직접 입력은 숫자 하나(min = max) + 단위
        if not dpt.parsed or dpt.min is None or dpt.max is None or dpt.min != dpt.max:
            errors.add("dose_per_time.min", "1회 용량을 숫자로 입력해 주세요")
        elif dpt.min <= 0 or dpt.min > MAX_DOSE_AMOUNT:
            errors.add("dose_per_time.min", "1회 용량은 0보다 큰 숫자로 입력해 주세요")
        elif _decimal_places(dpt.min) > 3:
            errors.add("dose_per_time.min", "1회 용량은 소수 셋째 자리까지 입력할 수 있어요")
        unit = (dpt.unit or "").strip()
        if not unit or len(unit) > MAX_DOSE_UNIT:
            errors.add("dose_per_time.unit", f"단위는 1~{MAX_DOSE_UNIT}자로 입력해 주세요")
    elif not dpt.text.strip():
        errors.add("dose_per_time.text", "1회 용량을 입력해 주세요")
    if len(dpt.text.strip()) > MAX_DOSE_TEXT:
        errors.add("dose_per_time.text", f"1회 용량은 {MAX_DOSE_TEXT}자까지 입력할 수 있어요")


def _check_counts(drug: DrugIn, errors: _Errors) -> None:
    if drug.times_per_day is None:
        if not drug.dosage.as_needed:
            errors.add("times_per_day", "하루 복용 횟수를 입력해 주세요")
    elif not 1 <= drug.times_per_day <= 4:
        errors.add("times_per_day", "하루 복용 횟수는 1~4회로 입력해 주세요")
    if not 1 <= drug.total_days <= MAX_TOTAL_DAYS:
        errors.add("total_days", f"복용 일수는 1~{MAX_TOTAL_DAYS}일로 입력해 주세요")


def _check_dosage(drug: DrugIn, errors: _Errors, *, manual: bool) -> None:
    dosage = drug.dosage
    if dosage.parsed_by not in ALLOWED_PARSED_BY or (manual and dosage.parsed_by != ParsedBy.USER.value):
        errors.add("dosage.parsed_by", "복용 조건을 다시 골라 주세요")
    if dosage.cycle.type != CycleType.DAILY.value:
        errors.add("dosage.cycle.type", "매일 먹는 약만 등록할 수 있어요")

    if dosage.as_needed:
        if dosage.doses:
            errors.add("dosage.doses", "필요시 약은 복용 회차를 고르지 않아요")
        return

    if drug.times_per_day is not None and len(dosage.doses) != drug.times_per_day:
        errors.add("dosage.doses", "복용 회차 수가 하루 복용 횟수와 달라요")
    elif [d.dose_no for d in dosage.doses] != list(range(1, len(dosage.doses) + 1)):
        errors.add("dosage.doses", "복용 회차 순서가 맞지 않아요")

    seen_conditions: set[tuple[str, str | None]] = set()
    seen_meals: set[str] = set()
    for j, dose in enumerate(dosage.doses):
        if _check_dose(dose, errors, f"dosage.doses[{j}]", manual=manual):
            _check_duplicate(dose, errors, f"dosage.doses[{j}]", seen_conditions, seen_meals, manual=manual)


def _check_dose(dose: DoseIn, errors: _Errors, path: str, *, manual: bool) -> bool:
    """회차 하나를 검사합니다. 값이 허용 범위라 중복 검사로 넘어가도 되면 True."""
    if dose.timing is None:  # OCR은 '복용 조건 확인 필요'로 저장
        if manual:
            errors.add(f"{path}.timing", "복용 조건을 골라 주세요")
        return False
    if dose.timing not in ALLOWED_TIMINGS:
        errors.add(f"{path}.timing", "식후·식전·취침 전 중에서 골라 주세요")
        return False
    if dose.meal is not None and dose.meal not in ALLOWED_MEALS:
        errors.add(f"{path}.meal", "아침·점심·저녁 중에서 골라 주세요")
        return False

    if dose.timing not in MEAL_TIMINGS:  # bedtime
        if dose.meal is not None or dose.offset_min is not None:
            errors.add(f"{path}.timing", "취침 전은 끼니·분을 고르지 않아요")
        return True
    if dose.offset_min is not None and not 0 <= dose.offset_min <= MAX_OFFSET_MIN:
        errors.add(f"{path}.offset_min", f"0~{MAX_OFFSET_MIN}분 사이로 입력해 주세요")
    if manual and dose.meal is None:
        errors.add(f"{path}.meal", "끼니를 골라 주세요")
    if manual and dose.offset_min is None:
        errors.add(f"{path}.offset_min", "몇 분인지 입력해 주세요")
    return True


def _check_duplicate(
    dose: DoseIn,
    errors: _Errors,
    path: str,
    seen_conditions: set[tuple[str, str | None]],
    seen_meals: set[str],
    *,
    manual: bool,
) -> None:
    # 같은 조건이 두 번이면 같은 시각 복용 기록이 겹칩니다(intake_logs unique). 끼니를 모르는 식전·식후는 아직 비교하지 않음.
    assert dose.timing is not None
    if dose.meal is not None or dose.timing not in MEAL_TIMINGS:
        key = (dose.timing, dose.meal)
        if key in seen_conditions:
            errors.add(f"{path}.timing", "같은 복용 조건이 두 번 있어요")
        seen_conditions.add(key)
    if manual and dose.meal is not None:  # 직접 입력은 한 약 안에서 같은 끼니 한 번만
        if dose.meal in seen_meals:
            errors.add(f"{path}.meal", "같은 끼니를 두 번 고를 수 없어요")
        seen_meals.add(dose.meal)


def _decimal_places(value: Decimal) -> int:
    exponent = value.normalize().as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def _validate_prescription(data: PrescriptionIn, *, manual: bool) -> dict[str, str]:
    errors: dict[str, str] = {}
    if data.hospital_name is not None and len(data.hospital_name.strip()) > MAX_HOSPITAL_NAME:
        errors["hospital_name"] = f"병원 이름은 {MAX_HOSPITAL_NAME}자까지 입력할 수 있어요"
    if data.memo is not None and len(data.memo.strip()) > MAX_MEMO:
        errors["memo"] = f"메모는 {MAX_MEMO}자까지 입력할 수 있어요"
    if not data.drugs:
        errors["drugs"] = "약을 1개 이상 입력해 주세요"
    elif manual and len(data.drugs) > MAX_DRUGS:
        errors["drugs"] = f"약은 {MAX_DRUGS}개까지 입력할 수 있어요"
    for i, drug in enumerate(data.drugs):
        for key, message in validate_drug_input(drug, index=i, manual=manual).items():
            errors.setdefault(key, message)
    return errors


# ---------------------------------------------------------------------------
# 2. 끼니 채우기·시간표 계산 (DB 없이, 같은 입력이면 항상 같은 결과)
# ---------------------------------------------------------------------------
def fill_default_meals(doses: list[DoseIn], times_per_day: int | None) -> list[DoseIn]:
    """식전·식후인데 끼니가 비어 있을 때, 1일 3회(식사 조건 3개) 또는 1일 4회(식사 조건 3개 + 취침 전)면
    `dose_no` 순서대로 아침·점심·저녁을 채웁니다(명세 4장 시간표 규칙). 그 밖에는 그대로 둡니다.
    """
    meal_doses = [d for d in doses if d.timing in MEAL_TIMINGS]
    others = [d for d in doses if d.timing not in MEAL_TIMINGS]
    fillable = len(meal_doses) == 3 and all(d.meal is None for d in meal_doses)
    if times_per_day == 3:
        fillable = fillable and not others
    elif times_per_day == 4:
        fillable = fillable and len(others) == 1 and others[0].timing == DoseConditionType.BEDTIME.value
    else:
        fillable = False
    if not fillable:
        return doses

    meals = iter(MEAL_ORDER)
    return [
        d.model_copy(update={"meal": next(meals)}) if d.timing in MEAL_TIMINGS else d
        for d in sorted(doses, key=lambda d: d.dose_no)
    ]


@dataclass(frozen=True)
class SlotSchedule:
    dose_no: int
    calculated_time: time | None  # 확인 필요면 None
    reason: Literal["meal_unknown", "meal_skipped", "timing_unknown"] | None  # 확인 필요 사유


def calculate_schedule(doses: list[DoseIn], routine: Routine = DEFAULT_ROUTINE) -> list[SlotSchedule]:
    """회차별 복용 시각을 계산합니다(명세 4장 시간표 계산 규칙, 1차 규칙 기반).

    끼니 채우기(`fill_default_meals`)를 거친 회차를 받습니다. 필요시 약은 회차가 없어 빈 목록입니다.
    `offset_min`이 비어 있는 식전·식후는 끼니 시각 그대로 씁니다(원문에 분이 없을 때, 임의로 정하지 않음).
    """
    result = []
    for d in sorted(doses, key=lambda d: d.dose_no):
        if d.timing is None:
            result.append(SlotSchedule(d.dose_no, None, "timing_unknown"))
        elif d.timing == DoseConditionType.BEDTIME.value:
            result.append(SlotSchedule(d.dose_no, routine.bedtime, None))
        elif d.meal is None:
            result.append(SlotSchedule(d.dose_no, None, "meal_unknown"))
        else:
            minutes = d.offset_min or 0
            sign = 1 if d.timing == DoseConditionType.AFTER_MEAL.value else -1
            meal_at = routine.meal_time(d.meal)
            if meal_at is None:  # 그 일과에서 끼니를 먹지 않음 → 시각을 정하지 않음(명세 4-10)
                result.append(SlotSchedule(d.dose_no, None, "meal_skipped"))
                continue
            # 분으로 바꿔 하루(1440분) 안으로 돌립니다. 자정을 넘으면 앞뒤 날의 시각이 됩니다(교대 근무 일과, 2차)
            total = (meal_at.hour * 60 + meal_at.minute + sign * minutes) % (24 * 60)
            result.append(SlotSchedule(d.dose_no, time(total // 60, total % 60), None))
    return result


def end_date_of(start_date: date, total_days: int) -> date:
    return start_date + timedelta(days=total_days - 1)


def _format_amount(value: Decimal) -> str:
    return format(value.normalize(), "f")


# ---------------------------------------------------------------------------
# 3. 저장
# ---------------------------------------------------------------------------
async def create_prescription(
    conn: BaseDBAsyncClient,
    user_id: int,
    data: PrescriptionIn | dict[str, Any],
    *,
    source: Literal["ocr", "manual"],
    background_tasks: BackgroundTasks,
    medical_document_id: int | None = None,
    now: datetime | None = None,
) -> PrescriptionCreated:
    """처방 저장 → 시간표 계산 → 복용 기록 생성 → (OCR이면) 문서 확정 → 가이드 행 생성을
    부른 쪽의 트랜잭션(`conn`)에서 처리합니다.

    - 커밋하지 않습니다. 부른 API가 `async with in_transaction() as conn:` 블록으로 커밋합니다(4-9 #22).
    - 입력이 틀리면 `PrescriptionValidationError`, 없는 약이면 `AppError(DRUG_NOT_FOUND)`,
      직접 입력인데 종료일이 지났으면 `AppError(PRESCRIPTION_ALREADY_ENDED)`,
      `medical_document_id`가 내 `ocr_done` 문서가 아니면 `AppError(DOCUMENT_NOT_READY)`(409)를 던집니다.
    - 가이드 생성 작업은 `background_tasks`에 등록되어 응답을 보낸 뒤(커밋 뒤) 실행됩니다(7-7).
    """
    manual = source == PrescriptionSource.MANUAL.value
    now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
    # 0. 다른 행을 넣기 전에 회원 행을 먼저 잠금(외래 키 FOR KEY SHARE와의 교착 방지)
    user = await User.filter(id=user_id).using_db(conn).select_for_update().get()
    body = _parse_input(data)
    routines = await load_routines(conn, user_id)  # 회원 일과로 계산(명세 4-10), 없으면 기본 일과
    today = routine_day(routines, now_kst)  # 오늘 = 회원 일과의 날짜 경계 기준(routine_today(), 4-10)

    errors = _validate_prescription(body, manual=manual) or _same_time_doses(body, routines)
    if errors:
        raise PrescriptionValidationError(errors)
    drugs_by_id = await _load_drugs(conn, body)

    if manual:
        # 데모 회원 하루 3회·데모 전체 하루 AI 상한(USER-014). 회원 행을 잠근 뒤라 동시 요청도 하나씩 셈
        await check_demo_manual_limit(conn, user, now_kst)
        await check_demo_llm_budget(user, now_kst)
        for drug in body.drugs:
            if end_date_of(drug.dosage.cycle.start_date, drug.total_days) < today:
                raise AppError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    ErrorCode.PRESCRIPTION_ALREADY_ENDED,
                    "복용 기간이 이미 끝났어요. 시작일을 확인해 주세요",
                )

    # 2. prescriptions
    prescription = await Prescription.create(
        user_id=user_id,
        document_id=medical_document_id,
        source=PrescriptionSource(source),
        hospital_name=(body.hospital_name or "").strip() or None,
        prescribed_date=body.prescribed_date,
        memo=((body.memo or "").strip() or None) if manual else None,
        status=PrescriptionStatus.ACTIVE,
        using_db=conn,
    )

    items: list[CreatedItem] = []
    to_confirm: list[ConditionToConfirm] = []
    logs: list[IntakeLog] = []
    for drug in body.drugs:
        item, item_logs, item_to_confirm = await _save_drug(
            conn, user_id, prescription.id, drug, drugs_by_id, manual=manual, now_kst=now_kst, routines=routines
        )
        items.append(item)
        logs.extend(item_logs)
        to_confirm.extend(item_to_confirm)

    # 6. intake_logs (오늘 회차가 새로 생기면 이미 핀 꽃을 다시 판정)
    if logs:
        await IntakeLog.bulk_create(logs, using_db=conn)
        if any(log.log_date == today for log in logs):
            await judge_flower(conn, user_id, today, today=today)

    # 7. OCR이면 문서 확정. 확정 뒤에는 확인 화면용 값이 필요 없으므로 비웁니다.
    #    공용 함수라 이 함수 혼자서도 안전하게, 내 문서이고 ocr_done일 때만 바꿉니다(조건부 UPDATE).
    #    confirm_scan()이 먼저 잠그고 확인하므로 보통은 여기서 걸리지 않습니다.
    if medical_document_id is not None:
        updated = await (
            MedicalDocument.filter(id=medical_document_id, user_id=user_id, status=DocumentStatus.OCR_DONE)
            .using_db(conn)
            .update(
                status=DocumentStatus.CONFIRMED,
                confirmed_at=now_kst,
                step=None,
                parsed_result=None,
                masked_lines=None,
            )
        )
        if not updated:  # 다른 회원의 문서·이미 확정·만료 → 예외로 트랜잭션 전체 취소
            raise AppError(status.HTTP_409_CONFLICT, ErrorCode.DOCUMENT_NOT_READY, "아직 처방전을 읽고 있어요")

    # 8. 가이드 행(generating) 2개 + 생성 작업 등록(7-7)
    guide_ids = await start_guide_generation(conn, prescription.id, background_tasks)

    first = min((dose_datetime(routines, log.log_date, log.scheduled_time) for log in logs), default=None)
    return PrescriptionCreated(
        prescription_id=prescription.id,
        items=items,
        conditions_to_confirm=to_confirm,
        intake_count=len(logs),
        first_intake_at=first,
        guide_ids=guide_ids,
        uses_default_routine=routines.uses_default,
    )


def _parse_input(data: PrescriptionIn | dict[str, Any]) -> PrescriptionIn:
    if isinstance(data, PrescriptionIn):
        return data
    try:
        return PrescriptionIn.model_validate(data)
    except ValidationError as e:  # dict로 받은 경우(OCR 확정)도 같은 422 모양으로
        fields: dict[str, str] = {}
        for err in e.errors():
            fields.setdefault(field_key(tuple(err.get("loc", ()))), field_message(dict(err)))
        raise PrescriptionValidationError(fields) from e


async def _load_drugs(conn: BaseDBAsyncClient, body: PrescriptionIn) -> dict[int, Drug]:
    ids = {d.drug_id for d in body.drugs if d.drug_id is not None}
    if not ids:
        return {}
    found = {drug.id: drug for drug in await Drug.filter(id__in=ids).using_db(conn)}
    if ids - found.keys():
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.DRUG_NOT_FOUND, "약을 다시 검색해서 골라 주세요"
        )
    errors = {
        f"drugs[{i}].drug_id": "먹는 약만 등록할 수 있어요"
        for i, d in enumerate(body.drugs)
        if d.drug_id is not None and found[d.drug_id].is_oral is False  # 모르면(NULL) 막지 않음
    }
    if errors:
        raise PrescriptionValidationError(errors)
    return found


async def _save_drug(
    conn: BaseDBAsyncClient,
    user_id: int,
    prescription_id: int,
    drug: DrugIn,
    drugs_by_id: dict[int, Drug],
    *,
    manual: bool,
    now_kst: datetime,
    routines: Routines,
) -> tuple[CreatedItem, list[IntakeLog], list[ConditionToConfirm]]:
    dpt = drug.dose_per_time
    dose_text = dpt.text.strip()
    if manual and not dose_text and dpt.min is not None:
        dose_text = f"{_format_amount(dpt.min)}{(dpt.unit or '').strip()}"  # 예: "1정"
    drug_name = drug.drug_name.strip()
    if manual and drug.drug_id is not None:
        drug_name = drugs_by_id[drug.drug_id].item_name  # 직접 입력은 검색 결과 이름으로
    start_date = drug.dosage.cycle.start_date
    as_needed = drug.dosage.as_needed

    # 3. prescription_items
    item = await PrescriptionItem.create(
        prescription_id=prescription_id,
        drug_id=drug.drug_id,
        drug_name_raw=drug_name,
        source_text=(drug.raw_text or "").strip()[:500] or None,
        dose_text=dose_text,
        dose_amount=dpt.min if dpt.parsed and dpt.min is not None and dpt.min == dpt.max else None,
        dose_unit=(dpt.unit or "").strip() or None,
        cycle_type=CycleType.DAILY,
        times_per_day=drug.times_per_day,
        start_date=start_date,
        total_days=drug.total_days,
        using_db=conn,
    )
    created = CreatedItem(
        prescription_item_id=item.id,
        drug_id=drug.drug_id,
        drug_name=drug_name,
        dose_text=dose_text,
        start_date=start_date,
        end_date=end_date_of(start_date, drug.total_days),
        is_as_needed=as_needed,
        schedule_status=None,
        schedules=[],
    )
    parsed_by = ParsedBy(drug.dosage.parsed_by)
    source_phrase = (drug.instruction_text or "").strip()[:MAX_SOURCE_PHRASE] or None

    # 4. dose_conditions — 필요시 약은 약 단위 조건 1행, 시간표·복용 기록 없음
    if as_needed:
        await DoseCondition.create(
            prescription_item_id=item.id,
            slot_no=1,
            condition_type=DoseConditionType.AS_NEEDED,
            time_basis=TimeBasis.PRESCRIPTION,
            source_phrase=source_phrase,
            parsed_by=parsed_by,
            user_confirmed=True,
            using_db=conn,
        )
        return created, [], []

    doses = fill_default_meals(drug.dosage.doses, drug.times_per_day)
    day_slots = {
        day_type: {s.dose_no: s for s in calculate_schedule(doses, routine)}
        for day_type, routine in _day_routines(routines)
    }
    to_confirm: list[ConditionToConfirm] = []
    saved: list[DoseCondition] = []
    for dose in doses:
        slot = day_slots[DayType.WEEKDAY][dose.dose_no]
        condition_reason = slot.reason if slot.reason != "meal_skipped" else None  # 끼니 없음은 일과 때문
        condition = await DoseCondition.create(
            prescription_item_id=item.id,
            slot_no=dose.dose_no,
            condition_type=DoseConditionType(dose.timing) if dose.timing else None,
            meal=MealType(dose.meal) if dose.meal else None,
            offset_minutes=dose.offset_min,
            time_basis=TimeBasis.NEEDS_CHECK if condition_reason else TimeBasis.PRESCRIPTION,
            source_phrase=source_phrase,
            parsed_by=parsed_by,
            user_confirmed=dose.timing is not None,
            using_db=conn,
        )
        # 5. dose_schedules — 일과 종류별 행(주말 일과가 있을 때만 weekend 행, 명세 4-10)
        for day_type, slots in day_slots.items():
            day_slot = slots[dose.dose_no]
            await DoseSchedule.create(
                dose_condition_id=condition.id,
                day_type=day_type,
                calculated_time=day_slot.calculated_time,
                status=ScheduleStatus.NEEDS_CHECK if day_slot.reason else ScheduleStatus.OK,
                using_db=conn,
            )
        saved.append(condition)
        created.schedules.append(
            CreatedSchedule(
                condition_id=condition.id,
                dose_no=dose.dose_no,
                dose_time=slot.calculated_time.strftime("%H:%M") if slot.calculated_time else None,
                timing=dose.timing,
                meal=dose.meal,
                offset_min=dose.offset_min,
            )
        )
        if condition_reason:  # meal_skipped는 확인 화면에 넣지 않고 홈 schedule_check_items에만(설아 디코 답 [2])
            to_confirm.append(
                ConditionToConfirm(
                    condition_id=condition.id,
                    prescription_item_id=item.id,
                    drug_name=drug_name,
                    dose_no=dose.dose_no,
                    reason=ConditionReason(condition_reason),
                )
            )

    skipped = any(s.reason == "meal_skipped" for slots in day_slots.values() for s in slots.values())
    created.schedule_status = "needs_check" if to_confirm or skipped else "ok"
    if skipped:  # 새 약이라 늘 '새로' 생긴 회차
        await sync_routine_conflict(conn, user_id, item, has_skipped=True, newly_skipped=True)
    if to_confirm:  # 회차 하나라도 확인 필요면 그 약은 복용 기록을 만들지 않음(모두 고르면 recalculate_schedule())
        return created, [], to_confirm

    # 6. intake_logs — 시작일~종료일 매일 × 회차, 등록 시각 이후 회차만(6장 합의). meal_skipped 회차만 빠짐
    def timed(day_type: DayType) -> list[tuple[int, time]]:
        slots = day_slots[day_type]
        return [(c.id, at) for c in saved if (at := slots[c.slot_no].calculated_time) is not None]

    logs = build_intake_logs(
        user_id=user_id, prescription_item_id=item.id, dose_text=dose_text,
        start_date=start_date, total_days=drug.total_days, slots=timed(DayType.WEEKDAY), now_kst=now_kst,
        weekend_slots=timed(DayType.WEEKEND) if DayType.WEEKEND in day_slots else None, routines=routines,
    )  # fmt: skip
    return created, logs, []


def _same_time_doses(body: PrescriptionIn, routines: Routines) -> dict[str, str]:
    """회원 일과로 계산하면 같은 약의 두 회차가 같은 시각인지(같은 약·날·시각 기록은 하나뿐, intake_logs unique).

    아무것도 저장하기 전에 봅니다. 칸은 뒤 회차의 `meal`(보낸 목록 순번), 일과 종류마다 따로 봅니다(12/17 민정 결정).
    """
    errors: dict[str, str] = {}
    for i, drug in enumerate(body.drugs):
        if drug.dosage.as_needed:
            continue
        doses = fill_default_meals(drug.dosage.doses, drug.times_per_day)
        order = {d.dose_no: j for j, d in enumerate(drug.dosage.doses)}
        for _, routine in _day_routines(routines):
            seen: set[time] = set()
            for slot in calculate_schedule(doses, routine):
                if slot.calculated_time is None:
                    continue
                if slot.calculated_time in seen:
                    errors.setdefault(
                        f"drugs[{i}].dosage.doses[{order[slot.dose_no]}].meal",
                        "생활 일과로 계산하면 다른 회차와 복용 시각이 겹쳐요",
                    )
                seen.add(slot.calculated_time)
    return errors


def _day_routines(routines: Routines) -> list[tuple[DayType, Routine]]:
    """시간표 행을 만들 일과 종류: weekday는 늘(없으면 기본 일과), weekend는 주말 일과가 있을 때만(명세 4-10)."""
    result = [(DayType.WEEKDAY, routines.weekday or DEFAULT_ROUTINE)]
    if routines.weekend is not None:
        result.append((DayType.WEEKEND, routines.weekend))
    return result


def build_intake_logs(
    *,
    user_id: int,
    prescription_item_id: int,
    dose_text: str,
    start_date: date,
    total_days: int,
    slots: list[tuple[int, time]],
    now_kst: datetime,
    weekend_slots: list[tuple[int, time]] | None = None,
    skip: set[tuple[int, date]] | None = None,
    skip_times: set[tuple[date, time]] | None = None,
    routines: Routines | None = None,
) -> list[IntakeLog]:
    """시작일~종료일 매일 × 회차(condition_id, 시각)의 pending 기록을 만듭니다(저장은 부른 쪽).

    지금 시각 이전 회차는 빼고, 같은 시각은 포함합니다. 회차의 실제 일시는 일과 경계로 정합니다(경계 전 시각은 다음 날, 명세 4-10). `skip`에 있는 (condition_id, 날짜)는 만들지 않습니다.
    `skip_times`에 있는 (날짜, 시각)도 만들지 않습니다(다른 회차 기록이 그 시각을 이미 차지함, intake_logs unique).
    `weekend_slots`가 있으면 토·일은 그 회차(주말 시간표 시각)를 씁니다. 없으면 매일 `slots`.
    create_prescription()과 recalculate_schedule()이 같이 씁니다.
    """
    logs = []
    for day in range(total_days):
        log_date = start_date + timedelta(days=day)
        day_slots = weekend_slots if weekend_slots is not None and is_weekend(log_date) else slots
        for condition_id, at in day_slots:
            if dose_datetime(routines or Routines(), log_date, at) < now_kst:
                continue
            if skip and (condition_id, log_date) in skip:
                continue
            if skip_times and (log_date, at) in skip_times:
                continue
            logs.append(
                IntakeLog(
                    user_id=user_id,
                    prescription_item_id=prescription_item_id,
                    dose_condition_id=condition_id,
                    log_date=log_date,
                    scheduled_time=at,
                    dose_text=dose_text,
                    status=IntakeStatus.PENDING,
                )
            )
    return logs


# ---------------------------------------------------------------------------
# 3-1. 조건 변경 뒤 재계산 (명세 4장 [내부] recalculate_schedule())
# ---------------------------------------------------------------------------
async def recalculate_schedule(
    conn: BaseDBAsyncClient,
    prescription_item_id: int,
    *,
    now: datetime | None = None,
    changed: tuple[int, DoseIn] | None = None,
) -> ScheduleRecalculated:
    """한 약의 복용 조건이 바뀐 뒤 시간표(dose_schedules)와 앞으로의 복용 기록(intake_logs)을 다시 만듭니다.

    - 조건 값은 부른 API(PATCH /dose-conditions, 채민)가 먼저 저장합니다. 이 함수는 저장된 조건을 읽기만 합니다.
    - 지금 이후 pending만 지우고 다시 만듭니다. taken·missed와 지난 기록은 그대로 둡니다.
    - 같은 회차·같은 날 기록이 상태와 상관없이 이미 있으면 다시 만들지 않습니다(오늘은 옛 시각, 내일부터 새 시각).
      같은 날·같은 시각 기록이 다른 회차로 이미 있어도 만들지 않습니다.
    - 오늘 아직 안 먹은(pending) 칸을 이미 지난 시각으로 옮기면 오늘 칸을 새 시각으로 만듭니다(체크할 수 있게).
    - 계산된 시각이 같은 회차가 둘 이상이면 `PrescriptionValidationError`(`timing`)를 던집니다. 아무것도 바꾸기 전에
      검사하므로, 부른 API의 트랜잭션이 조건 저장까지 함께 취소합니다(422).
    - `changed`: 방금 바꾼 회차의 (조건 id, 바꾸기 전 조건). 그 회차가 일과 종류 하나라도 전에는 meal_skipped가
      아니었다가 이번에 meal_skipped가 됐을 때만 routine_conflict 질문을 더합니다(회원이 지운 질문을 다른 회차 변경으로
      다시 만들지 않게, #304 설아 리뷰 6). 넘기지 않으면 meal_skipped 회차를 모두 새로 생긴 것으로 봅니다.
    - 커밋하지 않습니다. 부른 API가 조건 변경과 함께 커밋합니다.
    """
    now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
    # 0. 회원 행을 먼저 잠금. PATCH /intakes와 같은 순서(회원 -> 기록)로 잠가야 교착이 안 남
    owner = (
        await PrescriptionItem.filter(id=prescription_item_id)
        .using_db(conn)
        .values_list("prescription__user_id", flat=True)
    )
    if owner:
        await User.filter(id=owner[0]).using_db(conn).select_for_update().get()
    routines = await load_routines(conn, owner[0]) if owner else Routines()  # type: ignore[arg-type]  # values_list flat=True는 int 목록

    # 1. 같은 약의 회차를 동시에 고쳐도 복용 기록이 두 번 생기지 않게 약 행을 잠금
    item = await PrescriptionItem.filter(id=prescription_item_id).using_db(conn).select_for_update().get()
    prescription_id: int = item.prescription_id  # type: ignore[attr-defined]
    conditions = await (
        DoseCondition.filter(prescription_item_id=item.id)
        .using_db(conn)
        .order_by("slot_no")
        .prefetch_related("schedules")
    )
    timed = [c for c in conditions if c.condition_type != DoseConditionType.AS_NEEDED]
    if not timed:  # 필요시 약은 시간표가 없음
        return ScheduleRecalculated(
            prescription_item_id=item.id,
            schedule_status="ok",
            dose_times={},
            remaining_to_confirm=await _remaining_to_confirm(conn, prescription_id),
        )

    # 2. 시간표 갱신: 회원 일과로 weekday 행, 주말 일과가 있으면 weekend 행도(명세 4-10 '시간표 행')
    use_times, skipped = await update_schedule_rows(conn, timed, routines)
    times = use_times[DayType.WEEKDAY]

    # 3·4. 지금 이후 pending 지우고, 약 전체가 ok면 다시 만들기
    prescription = await Prescription.filter(id=prescription_id).using_db(conn).get()
    user_id: int = prescription.user_id  # type: ignore[attr-defined]
    today = routine_day(routines, now_kst)
    await rebuild_future_logs(conn, user_id, item, use_times, routines, now_kst, skipped)
    # 기록은 meal_skipped 회차만 빼고 만들어도, 시간표 상태는 회차가 하나라도 확인 필요면 needs_check
    all_ok = all(at is not None for per_day in use_times.values() for at in per_day.values())
    await sync_routine_conflict(
        conn, user_id, item, has_skipped=bool(skipped), newly_skipped=_newly_skipped(skipped, routines, changed)
    )

    # 5. 오늘 꽃 다시 판정 (명세 4장 [내부] recalculate_schedule())
    await judge_flower(conn, user_id, today, today=today)

    return ScheduleRecalculated(
        prescription_item_id=item.id,
        schedule_status="ok" if all_ok else "needs_check",
        dose_times={cid: at.strftime("%H:%M") if at else None for cid, at in times.items()},
        remaining_to_confirm=await _remaining_to_confirm(conn, prescription_id),
    )


def _newly_skipped(
    skipped: frozenset[tuple[DayType, int]], routines: Routines, changed: tuple[int, DoseIn] | None
) -> bool:
    """이번 변경으로 meal_skipped 회차가 새로 생겼는지. 바뀐 회차만 일과 종류마다 바꾸기 전 조건과 비교합니다."""
    if changed is None:
        return bool(skipped)
    condition_id, before = changed
    return any(
        (day_type, condition_id) in skipped and calculate_schedule([before], routine)[0].reason != "meal_skipped"
        for day_type, routine in _day_routines(routines)
    )


def row_use_time(row: DoseSchedule | None) -> time | None:
    """'쓰는 시각' = adjusted_time ?? calculated_time. 확인 필요 행·행 없음은 None(명세 4-10)."""
    if row is None or row.status != ScheduleStatus.OK or row.calculated_time is None:
        return None
    return row.adjusted_time or row.calculated_time


def routine_of_type(routines: Routines, day_type: DayType) -> Routine:
    if day_type == DayType.WEEKEND and routines.weekend is not None:
        return routines.weekend
    return routines.weekday or DEFAULT_ROUTINE


def schedule_use_times(
    timed: list[DoseCondition], routines: Routines
) -> tuple[dict[DayType, dict[int, time | None]], frozenset[tuple[DayType, int]]]:
    """rebuild_future_logs() 입력: 일과 종류별 '쓰는 시각'과 끼니를 먹지 않는 회차(meal_skipped, 그 회차만 기록 없음)."""
    day_types = [DayType.WEEKDAY] + ([DayType.WEEKEND] if routines.weekend is not None else [])
    use_times: dict[DayType, dict[int, time | None]] = {}
    skipped: set[tuple[DayType, int]] = set()
    for day_type in day_types:
        today = RoutineDay(day_type, routine_of_type(routines, day_type))
        use_times[day_type] = {c.id: row_use_time(schedule_for(c, day_type)) for c in timed}
        skipped |= {(day_type, c.id) for c in timed if dose_reason(c, today) == "meal_skipped"}
    return use_times, frozenset(skipped)


def condition_doses(timed: list[DoseCondition]) -> list[DoseIn]:
    """저장된 회차 조건 → calculate_schedule()에 넣을 값. 필요시 회차는 빼고 넘기세요."""
    return [
        DoseIn(
            dose_no=c.slot_no,
            timing=c.condition_type.value if c.condition_type else None,
            meal=c.meal.value if c.meal else None,
            offset_min=c.offset_minutes,
        )
        for c in timed
    ]


async def rebuild_future_logs(
    conn: BaseDBAsyncClient,
    user_id: int,
    item: PrescriptionItem,
    use_times: dict[DayType, dict[int, time | None]],
    routines: Routines,
    now_kst: datetime,
    skipped: frozenset[tuple[DayType, int]] = frozenset(),
    before: Routines | None = None,
) -> bool:
    """한 약의 지금 이후 pending을 지우고, 약 전체가 ok면 새 시간표('쓰는 시각')로 다시 만듭니다. 전체 ok였는지 돌려줍니다.

    taken·missed와 지난 기록은 그대로. 오늘 회차는 옛 시각이 아직 안 지났으면 오늘부터, 지났으면 내일부터.
    `skipped`의 (일과 종류, condition_id)는 끼니를 먹지 않아 시각이 없는 회차(meal_skipped): 그 회차만 기록을 안 만들고
    같은 약의 나머지 회차는 만듭니다. 그 밖의 확인 필요 회차가 있으면 약 전체 기록을 안 만듦(1차 규칙, 명세 4-10·12/15 설아).
    recalculate_schedule()과 PUT /users/me/daily-routines가 같이 씁니다. 꽃 판정은 부른 쪽이 합니다.
    """
    times = use_times[DayType.WEEKDAY]
    weekend_times = use_times.get(DayType.WEEKEND)
    # '지금 이후'는 바꾸기 전 일과의 복용 일시(경계 기준)로 고름. 달력 날짜·시계 시각으로 비교하면 자정을 넘는 회차
    # (취침 00:30)를 지난 것으로 보거나 이미 먹은 날에 칸을 또 만듦(명세 4-10 '하루', #304 설아 리뷰 1·2)
    before = before or routines
    today = routine_day(before, now_kst)
    pending = await IntakeLog.filter(
        prescription_item_id=item.id, log_date__gte=today, status=IntakeStatus.PENDING
    ).using_db(conn)
    future = [x for x in pending if dose_datetime(before, x.log_date, x.scheduled_time) >= now_kst]

    # 약 전체가 ok면 지금 이후 ~ 종료일 다시 만들기
    all_ok = all(
        at is not None or (day_type, cid) in skipped
        for day_type, per_day in use_times.items()
        for cid, at in per_day.items()
    )
    today_times = weekend_times if weekend_times is not None and is_weekend(today) else times
    if all_ok:
        # 새 시각이 오늘 남는 칸(지난 pending·taken·missed)과 같으면 unique라 옮길 수 없음. 지우고 못 만들면 오늘 회차가
        # 줄어드니, 그 회차의 오늘 칸은 옛 시각 그대로 두고 내일부터 새 시각(12/7 '지났으면 내일부터'와 같음, #310 설아 리뷰 1)
        stays: set[time | None] = set(
            await IntakeLog.filter(prescription_item_id=item.id, log_date=today)  # type: ignore[arg-type]  # flat=True는 time 목록
            .exclude(id__in=[x.id for x in future])
            .using_db(conn)
            .values_list("scheduled_time", flat=True)
        )
        future = [
            x
            for x in future
            if x.log_date != today or today_times.get(x.dose_condition_id) not in stays  # type: ignore[attr-defined]
        ]
    # 오늘 아직 안 먹은 칸이 있던 회차: 새 시각이 이미 지났어도 오늘 칸을 새 시각으로 옮김(4단계, #151 채민님 질문)
    moved_today = {x.dose_condition_id for x in future if x.log_date == today}  # type: ignore[attr-defined]
    await IntakeLog.filter(id__in=[x.id for x in future]).using_db(conn).delete()

    if all_ok:
        # 경계가 바뀌어 하루가 밀려도 이미 먹은 회차를 다시 만들지 않게 어제 기록부터 봄
        existing = await (
            IntakeLog.filter(prescription_item_id=item.id, log_date__gte=today - timedelta(days=1))
            .using_db(conn)
            .values_list("dose_condition_id", "log_date", "scheduled_time")
        )
        skip = {(cid, day) for cid, day, _ in existing}
        skip_times = {(day, at) for _, day, at in existing}
        logs = build_intake_logs(
            user_id=user_id,
            prescription_item_id=item.id,
            dose_text=item.dose_text,
            start_date=item.start_date,
            total_days=item.total_days,
            slots=[(cid, at) for cid, at in times.items() if at is not None],
            weekend_slots=[(cid, at) for cid, at in weekend_times.items() if at is not None] if weekend_times else None,
            now_kst=now_kst,
            skip=skip,
            skip_times=skip_times,
            routines=routines,
        )
        # 오늘 칸을 옮긴 회차는 새 시각이 지금보다 앞이어도 오늘 칸을 만듦(체크할 수 있게, 오늘 회차 수 유지)
        moved = [(cid, at) for cid, at in today_times.items() if cid in moved_today and at is not None]
        logs += build_intake_logs(
            user_id=user_id,
            prescription_item_id=item.id,
            dose_text=item.dose_text,
            start_date=today,
            total_days=1,
            slots=[(cid, at) for cid, at in moved if dose_datetime(routines, today, at) < now_kst],
            now_kst=datetime.combine(today, time.min, tzinfo=config.TIMEZONE),
            skip=skip,
            skip_times=skip_times,
            routines=routines,
        )
        if logs:
            await IntakeLog.bulk_create(logs, using_db=conn)

    return all_ok


async def sync_routine_conflict(
    conn: BaseDBAsyncClient, user_id: int, item: PrescriptionItem, *, has_skipped: bool, newly_skipped: bool
) -> None:
    """끼니를 먹지 않아 시각을 못 정한 회차가 새로 생기면 진료 준비 질문(routine_conflict)을 더하고, 모두 풀리면 '해결됨'.

    이미 그랬던 회차뿐이면 아무것도 하지 않습니다(회원이 지운 질문을 다시 만들지 않게, 명세 4장 PUT 처리 순서 6).
    질문 함수는 7-E(재경). 같은 약·같은 사유는 한 개만 남고, 풀리면 지우지 않습니다(명세 4-10, 12/15 재경).
    """
    if newly_skipped:
        drug_id = item.drug_id  # type: ignore[attr-defined]
        drug = await Drug.filter(id=drug_id).using_db(conn).first() if drug_id else None  # 5-0 표시 이름
        await add_auto_question(
            conn, user_id=user_id, reason=QuestionReason.ROUTINE_CONFLICT,
            prescription_id=item.prescription_id,  # type: ignore[attr-defined]
            prescription_item_id=item.id,
            drug_name=drug.item_name if drug else item.drug_name_raw,
        )  # fmt: skip
    elif not has_skipped:
        await resolve_questions_for_item(
            conn, user_id=user_id, prescription_item_id=item.id, reasons=[QuestionReason.ROUTINE_CONFLICT]
        )


def _raise_if_same_time(doses: list[DoseIn], slots: dict[int, SlotSchedule]) -> None:
    """같은 약의 두 회차가 같은 시각이면 PrescriptionValidationError(같은 약·날·시각 기록은 하나뿐, intake_logs unique).

    조건까지 같으면 '같은 조건', 조건은 다른데 시각만 겹치면 회원 일과 때문이라고 알려 줍니다(#304 설아 리뷰 7).
    """
    by_time: dict[time, list[DoseIn]] = {}
    for dose in doses:
        if (at := slots[dose.dose_no].calculated_time) is not None:
            by_time.setdefault(at, []).append(dose)
    overlaps = [same for same in by_time.values() if len(same) > 1]
    if not overlaps:
        return
    same_condition = any(len({(d.timing, d.meal, d.offset_min) for d in same}) < len(same) for same in overlaps)
    message = (
        "같은 복용 조건이 두 번 있어요" if same_condition else "생활 일과로 계산하면 다른 회차와 복용 시각이 겹쳐요"
    )
    raise PrescriptionValidationError({"timing": message})


def _raise_if_adjusted_overlap(timed: list[DoseCondition], computed: dict[DayType, dict[int, SlotSchedule]]) -> None:
    """일과 종류별 '쓰는 시각'(adjusted_time ?? calculated_time)이 겹치면 PrescriptionValidationError.

    계산 시각끼리는 `_raise_if_same_time()`이 막으니, 여기서는 직접 바꾼 시각이 낀 겹침을 봅니다. 새 weekend 행이
    이어받을 평일 조정 시각도 포함합니다. 안 막으면 같은 날·같은 시각 기록이 둘 생겨 500(#304 재경 리뷰 1).
    """
    for day_type, slots in computed.items():
        seen: set[time] = set()
        for condition in timed:
            calculated = slots[condition.slot_no].calculated_time
            if calculated is None:
                continue
            row = next((s for s in condition.schedules if s.day_type == day_type), None)
            if row is None and day_type == DayType.WEEKEND:  # 새 weekend 행은 평일 조정 시각을 이어받음
                row = next((s for s in condition.schedules if s.day_type == DayType.WEEKDAY), None)
            at = (row.adjusted_time if row else None) or calculated
            if at in seen:
                raise PrescriptionValidationError({"timing": "직접 바꾼 복용 시각이 다른 회차와 겹쳐요"})
            seen.add(at)


async def update_schedule_rows(
    conn: BaseDBAsyncClient, timed: list[DoseCondition], routines: Routines
) -> tuple[dict[DayType, dict[int, time | None]], frozenset[tuple[DayType, int]]]:
    """회차마다 일과 종류별 dose_schedules 행을 다시 계산하고, 일과 종류별 '쓰는 시각'을 돌려줍니다.

    weekday 행은 늘, weekend 행은 주말 일과가 있을 때만(없으면 남은 weekend 행을 지움, 명세 4-10).
    같은 약의 두 회차가 같은 시각이면 아무것도 바꾸기 전에 PrescriptionValidationError. 조건까지 같으면
    "같은 복용 조건이 두 번 있어요", 조건은 다른데 회원 일과로 계산한 시각만 겹치면 "생활 일과로 계산하면 …".
    """
    doses = condition_doses(timed)
    day_routines = [(DayType.WEEKDAY, routines.weekday or DEFAULT_ROUTINE)]
    if routines.weekend is not None:
        day_routines.append((DayType.WEEKEND, routines.weekend))
    computed: dict[DayType, dict[int, SlotSchedule]] = {}
    for day_type, routine in day_routines:
        slots = {s.dose_no: s for s in calculate_schedule(doses, routine)}
        # 같은 시각 회차가 둘이면 복용 기록이 겹침(intake_logs unique). 시간표를 고치기 전에 막음(#151 리뷰)
        _raise_if_same_time(doses, slots)
        computed[day_type] = slots
    _raise_if_adjusted_overlap(timed, computed)
    # 일과 종류별 회차의 '쓰는 시각' = adjusted_time ?? calculated_time, 확인 필요면 None(명세 4-10)
    use_times: dict[DayType, dict[int, time | None]] = {day_type: {} for day_type, _ in day_routines}
    skipped: set[tuple[DayType, int]] = set()
    for condition in timed:
        weekday_row = next((s for s in condition.schedules if s.day_type == DayType.WEEKDAY), None)
        for day_type, _ in day_routines:
            slot = computed[day_type][condition.slot_no]
            schedule_status = ScheduleStatus.NEEDS_CHECK if slot.reason else ScheduleStatus.OK
            row = next((s for s in condition.schedules if s.day_type == day_type), None)
            if row is None:
                # 새 weekend 행은 평일 행의 직접 조정 시각·경고를 이어받음(주말에도 쓰던 조정값 유지, #294 설아 리뷰)
                copy_from = weekday_row if day_type == DayType.WEEKEND else None
                row = await DoseSchedule.create(
                    dose_condition_id=condition.id, day_type=day_type,
                    calculated_time=slot.calculated_time, status=schedule_status,
                    adjusted_time=copy_from.adjusted_time if copy_from else None,
                    adjust_warning=copy_from.adjust_warning if copy_from else None,
                    using_db=conn,
                )  # fmt: skip
                if day_type == DayType.WEEKDAY:
                    weekday_row = row
            else:
                await (
                    DoseSchedule.filter(id=row.id)
                    .using_db(conn)
                    .update(calculated_time=slot.calculated_time, status=schedule_status)
                )
            at = (row.adjusted_time or slot.calculated_time) if slot.calculated_time is not None else None
            use_times[day_type][condition.id] = at
            if slot.reason == "meal_skipped":
                skipped.add((day_type, condition.id))
    if routines.weekend is None:  # 주말 일과가 없으면 주말에도 weekday 행을 씀. 남은 weekend 행은 지움
        await (
            DoseSchedule.filter(dose_condition_id__in=[c.id for c in timed], day_type=DayType.WEEKEND)
            .using_db(conn)
            .delete()
        )
    return use_times, frozenset(skipped)


async def _remaining_to_confirm(conn: BaseDBAsyncClient, prescription_id: int) -> int:
    """같은 처방에서 시간표가 needs_check이거나 시간표 행이 없는 회차 수(필요시 회차 제외).

    조건은 다 알고 일과에서 그 끼니를 안 먹어 시각만 없는 회차(meal_skipped)는 회원이 더 고를 게 없어 뺍니다(설아 디코 답 [5]).
    """
    conditions = await (
        DoseCondition.filter(prescription_item__prescription_id=prescription_id)
        .using_db(conn)
        .prefetch_related("schedules")
    )
    return sum(
        1
        for c in conditions
        if c.condition_type != DoseConditionType.AS_NEEDED
        and dose_schedule_status(c) == ScheduleStatus.NEEDS_CHECK
        and (not c.schedules or condition_reason(c) is not None)
    )


def condition_reason(condition: DoseCondition) -> Literal["meal_unknown", "timing_unknown"] | None:
    """일과와 상관없이 조건 자체를 몰라 회원이 골라야 하는 사유. 다 알면 None(일과 때문인 meal_skipped는 여기서 안 나옴)."""
    [slot] = calculate_schedule(condition_doses([condition]))  # 기본 일과는 끼니를 다 먹음
    return slot.reason if slot.reason != "meal_skipped" else None


# ---------------------------------------------------------------------------
# 4. POST /prescriptions 응답 (명세 4장)
# ---------------------------------------------------------------------------
def build_manual_response(created: PrescriptionCreated) -> ManualPrescriptionResponse:
    """create_prescription() 결과 → 직접 입력 응답. 회차 조각(timing·meal·offset_min)을 화면 문구로 바꿉니다."""
    return ManualPrescriptionResponse(
        prescription_id=created.prescription_id,
        items=[
            ManualItem(
                **item.model_dump(exclude={"schedules"}),
                schedules=[_manual_schedule(s) for s in item.schedules],
            )
            for item in created.items
        ],
        conditions_to_confirm=created.conditions_to_confirm,
        uses_default_routine=created.uses_default_routine,
        first_intake_at=created.first_intake_at,
    )


def _manual_schedule(schedule: CreatedSchedule) -> ManualSchedule:
    label = format_condition_label(
        DoseConditionType(schedule.timing) if schedule.timing else None,
        MealType(schedule.meal) if schedule.meal else None,
        schedule.offset_min,
    )
    return ManualSchedule(
        condition_id=schedule.condition_id,
        dose_no=schedule.dose_no,
        dose_time=schedule.dose_time,
        condition_label=label,
    )
