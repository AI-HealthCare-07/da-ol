"""확정 처방 조회(get_confirmed_prescription) 반환 모양 (명세 5장 [내부] get_confirmed_prescription()).

가이드 생성·조회(7장)와 검증(verify_guide, 6장)이 받는 칸이라, 칸을 바꾸면 명세 5장과 두 파트에 알려 주세요.
값은 JSON으로 바로 넣을 수 있게 날짜·시각은 문자열, enum은 글자 값입니다.
"""

from typing import TypedDict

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
