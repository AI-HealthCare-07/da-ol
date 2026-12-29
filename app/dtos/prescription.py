"""확정 처방 조회(get_confirmed_prescription) 반환 모양 (명세 5장 [내부] get_confirmed_prescription()).

가이드 생성·조회(7장)와 검증(verify_guide, 6장)이 받는 칸이라, 칸을 바꾸면 명세 5장과 두 파트에 알려 주세요.
값은 JSON으로 바로 넣을 수 있게 날짜·시각은 문자열, enum은 글자 값입니다.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, TypedDict

from pydantic import BaseModel

from app.dtos.scan import ConditionToConfirm  # 6장 확정 응답과 같은 칸이라 정의는 한 곳(scan.py)에만 둠
from app.services.text_rules import DosePerTime


class ConfirmedDose(TypedDict):
    condition_id: int
    dose_no: int  # 회차 (dose_conditions.slot_no)
    timing: str | None  # dose_condition_type 값. None = 복용 조건 확인 필요
    meal: str | None  # breakfast / lunch / dinner
    offset_min: int | None
    dose_time: str | None  # "08:30". needs_check 회차는 None
    schedule_status: str  # ok / needs_check
    reason: str | None  # timing_unknown / meal_unknown / None


class ConfirmedDrug(TypedDict):
    prescription_item_id: int
    drug_id: int | None
    drug_name: str  # drugs.item_name, 매칭 안 된 약은 처방전 이름(drug_name_raw)
    drug_name_raw: str  # 처방전에 적힌 이름 그대로 (prescription_items.drug_name_raw, 항상 채움)
    ingredient_name: str | None
    has_public_data: bool
    is_oral: bool | None  # drugs.is_oral. 매칭 안 된 약·제형을 모르는 약은 None (가이드 '드세요'/'사용하세요', 7-1)
    dose_per_time: DosePerTime
    times_per_day: int | None  # 필요시 약은 하루 최대 횟수 또는 None
    total_days: int
    start_date: str  # "2026-11-20"
    end_date: str  # start_date + total_days - 1
    is_as_needed: bool
    schedule_status: str | None  # ok / needs_check / None(필요시)
    condition_summary: str
    doses: list[ConfirmedDose]  # 필요시 약은 []


class ConfirmedPrescription(TypedDict):
    prescription_id: int
    user_id: int
    hospital_name: str | None
    prescribed_date: str | None
    drugs: list[ConfirmedDrug]  # prescription_items.id 순 (처방전 줄 순서)


# ── 처방 저장 입력·결과 (명세 4장 [내부] create_prescription(), POST /prescriptions, #61) ──
# 입력은 6장 확정 API(POST /scans/{scan_id}/confirm) Body와 같은 모양입니다. OCR 확정과 직접 입력이 같은 모양을 씁니다.
# timing·meal·cycle.type·parsed_by는 글자로 받고, 허용 값과 사유 문장은 validate_drug_input()이 한곳에서 검사합니다
# (OCR 인식 단계에만 나오는 값(between_meals 등)도 들어올 수 있어서, 타입으로 막으면 회원이 읽을 문장을 줄 수 없음).


class DoseIn(BaseModel):
    dose_no: int  # 1부터
    meal: str | None = None  # breakfast / lunch / dinner
    timing: str | None = None  # after_meal / before_meal / bedtime. None = 복용 조건 확인 필요(OCR만)
    offset_min: int | None = None


class CycleIn(BaseModel):
    type: str  # 1차는 daily만
    start_date: date


class DosageIn(BaseModel):
    parsed_by: str  # rule / user
    as_needed: bool = False
    doses: list[DoseIn]  # 필요시 약은 빈 배열
    cycle: CycleIn


class DosePerTimeIn(BaseModel):
    text: str = ""  # 직접 입력은 비우면 min + unit으로 채움
    min: Decimal | None = None
    max: Decimal | None = None
    unit: str | None = None
    parsed: bool


class DrugIn(BaseModel):
    line_no: int | None = None  # OCR만. 저장하지 않음
    drug_id: int | None
    drug_name: str
    raw_text: str | None = None  # OCR 원문 줄(마스킹된 값) → prescription_items.source_text
    dose_per_time: DosePerTimeIn
    times_per_day: int | None  # 1~4. 필요시 약만 None 가능
    total_days: int
    instruction_text: str | None = None  # OCR 원문 복용법 → dose_conditions.source_phrase
    dosage: DosageIn


class PrescriptionIn(BaseModel):
    hospital_name: str | None = None
    prescribed_date: date | None = None
    memo: str | None = None  # 직접 입력만
    drugs: list[DrugIn]


class DoseTextIn(BaseModel):
    text: str


class PrescriptionItemUpdate(BaseModel):
    """처방 수정에서 약 하나. 보낸 칸만 바꿉니다."""

    prescription_item_id: int
    dose_per_time: DoseTextIn | None = None
    total_days: int | None = None


class PrescriptionUpdateRequest(BaseModel):
    """PATCH /prescriptions/{prescription_id} (명세 4-11, REQ-MED-004). 보낸 칸만 바꿉니다(부분 수정)."""

    hospital_name: str | None = None
    prescribed_date: date | None = None
    memo: str | None = None
    items: list[PrescriptionItemUpdate] = []


class CreatedSchedule(BaseModel):
    condition_id: int
    dose_no: int
    dose_time: str | None  # "08:30". 확인 필요면 None
    timing: str | None
    meal: str | None
    offset_min: int | None


class CreatedItem(BaseModel):
    prescription_item_id: int
    drug_id: int | None
    drug_name: str
    dose_text: str
    start_date: date
    end_date: date  # start_date + total_days - 1 (ERD에 칸 없음)
    is_as_needed: bool
    schedule_status: Literal["ok", "needs_check"] | None  # 필요시 약은 None
    schedules: list[CreatedSchedule]


class PrescriptionCreated(BaseModel):
    prescription_id: int
    items: list[CreatedItem]
    conditions_to_confirm: list[ConditionToConfirm]  # 6장 확정 응답에 그대로 사용
    intake_count: int  # 만든 intake_logs 수
    first_intake_at: datetime | None
    guide_ids: dict[str, int]  # {"medication": guide_id, "lifestyle": guide_id} (7-7)
    uses_default_routine: bool = True  # 저장한 일과가 없어 기본 일과로 계산했는지(명세 4-10)


class ScheduleRecalculated(BaseModel):
    """recalculate_schedule() 반환 (명세 4장). PATCH /dose-conditions(6장) 응답에 씁니다."""

    prescription_item_id: int
    schedule_status: Literal["ok", "needs_check"]
    dose_times: dict[int, str | None]  # condition_id → "08:30" (needs_check면 None)
    remaining_to_confirm: int  # 같은 처방에서 아직 확인이 필요한 회차 수


# ── POST /prescriptions 요청·응답 (명세 4장, 직접 입력) ──
# 요청은 PrescriptionIn에서 OCR에서만 생기는 칸(line_no, raw_text, instruction_text)을 뺀 모양입니다. 보내도 무시됩니다.


class ManualDrugIn(BaseModel):
    drug_id: int | None = None  # 검색에 없는 약은 빼거나 null
    drug_name: str
    dose_per_time: DosePerTimeIn
    times_per_day: int | None
    total_days: int
    dosage: DosageIn


class ManualPrescriptionRequest(BaseModel):
    hospital_name: str | None = None  # 1차 화면은 보내지 않음(2차)
    prescribed_date: date | None = None
    memo: str | None = None  # 1차 화면은 보내지 않음(2차)
    drugs: list[ManualDrugIn]


class ManualSchedule(BaseModel):
    condition_id: int
    dose_no: int
    dose_time: str | None  # "08:30"
    condition_label: str  # "아침 식후 30분" (format_condition_label, 5-0)


class ManualItem(BaseModel):
    prescription_item_id: int
    drug_id: int | None
    drug_name: str
    dose_text: str
    start_date: date
    end_date: date
    is_as_needed: bool
    schedule_status: Literal["ok", "needs_check"] | None
    schedules: list[ManualSchedule]


class ManualPrescriptionResponse(BaseModel):
    prescription_id: int
    source: Literal["manual"] = "manual"
    status: Literal["active"] = "active"
    items: list[ManualItem]
    conditions_to_confirm: list[ConditionToConfirm]  # 직접 입력은 끼니를 꼭 고르므로 항상 빈 배열
    uses_default_routine: bool  # 저장한 일과가 없어 기본 일과로 계산했으면 true(명세 4-10)
    first_intake_at: datetime | None


# ---- 5장 처방 상세 GET /prescriptions/{prescription_id} ----
class DoseScheduleRow(BaseModel):
    """(2차) 회차의 시간표 행 하나(일과 종류마다). C-2가 평일·주말 시각을 따로 고칠 때 씀(REQ-MED-010)."""

    schedule_id: int
    day_type: str  # weekday / weekend
    dose_time: str | None  # adjusted_time ?? calculated_time. 확인 필요 행은 null
    is_adjusted: bool


class DoseDetail(BaseModel):
    condition_id: int
    dose_no: int
    timing: str | None
    meal: str | None
    offset_min: int | None
    condition_label: str
    dose_time: str | None  # "08:30", 확인 필요면 null
    schedule_status: str
    reason: str | None
    schedule_id: int | None  # (2차) dose_time과 같은 시간표 행. 시각 수정 PATCH /dose-schedules에 씀. 행이 없으면 null
    is_adjusted: bool  # (2차) 그 행에 직접 바꾼 시각(adjusted_time)이 있으면 true
    schedules: list[
        DoseScheduleRow
    ]  # (2차) 그 회차의 시간표 행 전부(weekday → weekend). 주말 일과가 없으면 weekday 하나


class PrescriptionItemDetail(BaseModel):
    prescription_item_id: int
    drug_id: int | None
    drug_name: str
    drug_name_raw: str
    ingredient_name: str | None
    has_public_data: bool
    dose_per_time: DosePerTime
    times_per_day: int | None
    total_days: int
    start_date: date
    end_date: date
    remaining_days: int
    is_as_needed: bool
    condition_summary: str
    schedule_status: str | None
    reason: str | None
    drowsiness_label: str | None  # 졸음·어지러움 주의 배지 문구, 해당 없으면 null (이슈 #77)
    doses: list[DoseDetail]
    missed_doses: int = 0  # (2차) 끝난 약의 체크 안 한 기록 수(놓친 약 안내). 안 끝난 약·필요시 약은 0


class GuideStatusPair(BaseModel):
    medication_status: str | None = None
    lifestyle_status: str | None = None


class PrescriptionDetailResponse(BaseModel):
    prescription_id: int
    source: str
    hospital_name: str | None
    prescribed_date: date | None
    memo: str | None
    created_at: datetime
    start_date: date
    end_date: date
    is_active: bool
    uses_default_routine: bool
    guide: GuideStatusPair
    items: list[PrescriptionItemDetail]


# ---- 5장 약 상세 GET /prescription-items/{prescription_item_id} ----
class PrescriptionBrief(BaseModel):
    prescription_id: int
    hospital_name: str | None
    prescribed_date: date | None
    created_at: datetime


class DrugInfo(BaseModel):
    """공공데이터 약 정보. 칸 이름은 drugs 컬럼 그대로, 비어 있으면 null(화면은 섹션을 숨김)."""

    efficacy: str | None
    usage_text: str | None
    precautions: str | None
    side_effects: str | None
    storage_method: str | None
    source_name: str
    data_fetched_at: date


class PrescriptionItemDetailResponse(PrescriptionItemDetail):
    """처방 상세의 약 한 줄 + 처방 정보 + 공공데이터. 매칭 안 된 약은 company·image_url·drug_info가 null."""

    prescription: PrescriptionBrief
    company: str | None
    image_url: str | None
    drowsiness_lines: list[str]  # 배지의 근거 줄(주의사항 원문 그대로). 배지가 없으면 []
    drug_info: DrugInfo | None


# ---- 5장 내 약 목록 GET /prescriptions?tab= ----
class PrescriptionListItem(BaseModel):
    """약 카드 한 장. 처방 상세의 약 한 줄(PrescriptionItemDetail)에서 이 칸만 꺼냅니다."""

    prescription_item_id: int
    drug_id: int | None
    drug_name: str
    ingredient_name: str | None
    has_public_data: bool
    condition_summary: str
    start_date: date
    remaining_days: int
    is_as_needed: bool
    schedule_status: str | None
    reason: str | None
    drowsiness_label: str | None
    missed_doses: int  # (2차) 끝난 약의 체크 안 한 기록 수(놓친 약 안내)


class PrescriptionSummary(BaseModel):
    prescription_id: int
    source: str
    hospital_name: str | None
    prescribed_date: date | None
    created_at: datetime
    start_date: date
    end_date: date
    drug_count: int
    needs_check_count: int
    guide_status: str | None  # 복약 가이드 상태(7-1), 행이 없으면 null
    items: list[PrescriptionListItem]


class PrescriptionListResponse(BaseModel):
    items: list[PrescriptionSummary]
    page: int
    size: int
    total: int
