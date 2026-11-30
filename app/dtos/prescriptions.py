"""처방 저장 입력·결과 (명세 4장 `[내부] create_prescription()`, `POST /prescriptions`).

입력은 6장 확정 API(`POST /scans/{scan_id}/confirm`) Body와 같은 모양입니다. OCR 확정과 직접 입력이 같은 모양을 씁니다.
`timing`·`meal`·`cycle.type`·`parsed_by`는 글자로 받고, 허용 값과 사유 문장은 `validate_drug_input()`이 한곳에서 검사합니다
(OCR 인식 단계에만 나오는 값(`between_meals` 등)도 들어올 수 있어서, 타입으로 막으면 회원이 읽을 문장을 줄 수 없음).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel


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


class ConditionToConfirm(BaseModel):
    condition_id: int
    prescription_item_id: int
    drug_name: str
    dose_no: int
    reason: Literal["meal_unknown", "timing_unknown"]


class PrescriptionCreated(BaseModel):
    prescription_id: int
    items: list[CreatedItem]
    conditions_to_confirm: list[ConditionToConfirm]  # 6장 확정 응답에 그대로 사용
    intake_count: int  # 만든 intake_logs 수
    first_intake_at: datetime | None
    guide_ids: dict[str, int] = {}  # TODO(#61): #106 머지·start_guide_generation()(7-7) 연결 후 채움
