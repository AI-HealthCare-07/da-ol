"""처방 저장의 DB 없는 규칙 테스트: 입력 검사·끼니 채우기·시간표 계산 (명세 4장 create_prescription())."""

from datetime import date, time
from decimal import Decimal

from app.dtos.prescription import DoseIn, DrugIn
from app.services.prescription_service import (
    calculate_schedule,
    end_date_of,
    fill_default_meals,
    has_sure_non_oral_word,
    validate_drug_input,
)


def dose(no: int, timing: str | None, meal: str | None = None, offset: int | None = None) -> DoseIn:
    return DoseIn(dose_no=no, timing=timing, meal=meal, offset_min=offset)


def manual_drug(**kw) -> DrugIn:
    base = {
        "drug_id": None,
        "drug_name": "다올정 10mg",
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": 3,
        "total_days": 30,
        "dosage": {
            "parsed_by": "user",
            "as_needed": False,
            "doses": [
                {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
                {"dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30},
                {"dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
            ],
            "cycle": {"type": "daily", "start_date": "2026-11-20"},
        },
    }
    base.update(kw)
    return DrugIn.model_validate(base)


# ---- 시간표 계산 -----------------------------------------------------------------
def test_schedule_after_before_bedtime():
    slots = calculate_schedule(
        [dose(1, "after_meal", "breakfast", 30), dose(2, "before_meal", "dinner", 30), dose(3, "bedtime")]
    )
    assert [(s.calculated_time, s.reason) for s in slots] == [
        (time(8, 30), None),
        (time(18, 0), None),
        (time(23, 0), None),
    ]


def test_schedule_offset_missing_uses_meal_time():
    assert calculate_schedule([dose(1, "after_meal", "lunch")])[0].calculated_time == time(12, 30)


def test_schedule_needs_check_reasons():
    slots = calculate_schedule([dose(1, None), dose(2, "after_meal", None, 30)])
    assert [(s.calculated_time, s.reason) for s in slots] == [(None, "timing_unknown"), (None, "meal_unknown")]


def test_end_date():
    assert end_date_of(date(2026, 11, 20), 30) == date(2026, 12, 19)
    assert end_date_of(date(2026, 11, 20), 1) == date(2026, 11, 20)


# ---- 끼니 채우기 -----------------------------------------------------------------
def test_fill_meals_three_times():
    filled = fill_default_meals([dose(i, "after_meal", None, 30) for i in (1, 2, 3)], 3)
    assert [d.meal for d in filled] == ["breakfast", "lunch", "dinner"]


def test_fill_meals_four_times_with_bedtime():
    doses = [dose(1, "after_meal", None, 30), dose(2, "after_meal", None, 30), dose(3, "after_meal", None, 30),
             dose(4, "bedtime")]  # fmt: skip
    assert [d.meal for d in fill_default_meals(doses, 4)] == ["breakfast", "lunch", "dinner", None]


def test_fill_meals_not_for_one_or_two_times():
    doses = [dose(1, "after_meal", None, 30), dose(2, "after_meal", None, 30)]
    assert [d.meal for d in fill_default_meals(doses, 2)] == [None, None]


def test_fill_meals_not_when_some_meal_given():
    doses = [dose(1, "after_meal", "breakfast", 30), dose(2, "after_meal", None, 30), dose(3, "after_meal", None, 30)]
    assert [d.meal for d in fill_default_meals(doses, 3)] == ["breakfast", None, None]


# ---- 입력 검사 -------------------------------------------------------------------
def test_valid_manual_drug():
    assert validate_drug_input(manual_drug(), index=0, manual=True) == {}


def test_common_rules_paths():
    drug = manual_drug(drug_name=" ", times_per_day=5, total_days=0)
    errors = validate_drug_input(drug, index=1, manual=False)
    assert errors["drugs[1].drug_name"] == "약 이름을 입력해 주세요"
    assert errors["drugs[1].times_per_day"] == "하루 복용 횟수는 1~4회로 입력해 주세요"
    assert errors["drugs[1].total_days"] == "복용 일수는 1~365일로 입력해 주세요"


def test_cycle_must_be_daily():
    drug = manual_drug()
    drug.dosage.cycle.type = "weekly"
    assert "drugs[0].dosage.cycle.type" in validate_drug_input(drug, index=0, manual=False)


def test_timing_not_allowed_at_confirm():
    drug = manual_drug()
    drug.dosage.doses[0].timing = "between_meals"
    errors = validate_drug_input(drug, index=0, manual=False)
    assert errors == {"drugs[0].dosage.doses[0].timing": "식후·식전·취침 전 중에서 골라 주세요"}


def test_ocr_allows_unknown_timing_and_meal_but_manual_does_not():
    drug = manual_drug()
    drug.dosage.parsed_by = "rule"
    drug.dosage.doses[0].timing = None
    drug.dosage.doses[1].meal = None
    assert validate_drug_input(drug, index=0, manual=False) == {}

    drug.dosage.parsed_by = "user"
    errors = validate_drug_input(drug, index=0, manual=True)
    assert errors == {
        "drugs[0].dosage.doses[0].timing": "복용 조건을 골라 주세요",
        "drugs[0].dosage.doses[1].meal": "끼니를 골라 주세요",
    }


def test_manual_dose_amount_rules():
    def check(dpt: dict) -> dict:
        return validate_drug_input(manual_drug(dose_per_time=dpt), index=0, manual=True)

    assert check({"text": "", "min": 0.5, "max": 0.5, "unit": "정", "parsed": True}) == {}
    assert "drugs[0].dose_per_time.min" in check({"text": "", "min": 1, "max": 2, "unit": "정", "parsed": True})
    assert "drugs[0].dose_per_time.min" in check({"text": "", "min": 0, "max": 0, "unit": "정", "parsed": True})
    assert "drugs[0].dose_per_time.min" in check(
        {"text": "", "min": Decimal("1.2345"), "max": Decimal("1.2345"), "unit": "정", "parsed": True}
    )
    assert "drugs[0].dose_per_time.unit" in check({"text": "", "min": 1, "max": 1, "unit": "", "parsed": True})


def test_doses_count_must_match_times_per_day():
    errors = validate_drug_input(manual_drug(times_per_day=2), index=0, manual=True)
    assert errors["drugs[0].dosage.doses"] == "복용 회차 수가 하루 복용 횟수와 달라요"


def test_manual_same_meal_twice():
    drug = manual_drug()
    drug.dosage.doses[1].meal = "breakfast"
    drug.dosage.doses[1].timing = "before_meal"
    errors = validate_drug_input(drug, index=0, manual=True)
    assert errors == {"drugs[0].dosage.doses[1].meal": "같은 끼니를 두 번 고를 수 없어요"}


def test_bedtime_with_meal_rejected():
    drug = manual_drug(times_per_day=1)
    drug.dosage.doses = [dose(1, "bedtime", "dinner", 30)]
    assert "drugs[0].dosage.doses[0].timing" in validate_drug_input(drug, index=0, manual=True)


def test_as_needed():
    drug = manual_drug(times_per_day=None)
    drug.dosage.as_needed = True
    drug.dosage.doses = []
    assert validate_drug_input(drug, index=0, manual=True) == {}

    drug.dosage.doses = [dose(1, "after_meal", "breakfast", 30)]
    assert "drugs[0].dosage.doses" in validate_drug_input(drug, index=0, manual=True)


def test_times_per_day_required_unless_as_needed():
    errors = validate_drug_input(manual_drug(times_per_day=None), index=0, manual=True)
    assert errors["drugs[0].times_per_day"] == "하루 복용 횟수를 입력해 주세요"


# ---- 먹는 약이 아닌 이름 (12/2 회의 안건 5) ---------------------------------------
def test_sure_non_oral_name_is_rejected_for_both_sources():
    for name in (
        "후시딘연고",
        "히알루론산점안액0.1%",
        "케토락주사",
        "  나잘스프레이 ",
        "후시딘 연 고",
        "케토락 주\t사",
    ):
        for manual in (True, False):
            errors = validate_drug_input(manual_drug(drug_name=name), index=1, manual=manual)
            assert errors["drugs[1].drug_name"] == "먹는 약만 등록할 수 있어요"


def test_oral_names_with_similar_words_are_kept():
    """먹는 약 이름에도 나오는 말(질정·흡입·크림 등)은 막지 않음. 예: 마스질정은 클레마스틴 알약."""
    for name in ("마스질정", "스피리바흡입용캡슐", "다올정 10mg"):
        assert "drugs[0].drug_name" not in validate_drug_input(manual_drug(drug_name=name), index=0, manual=True)


def test_has_sure_non_oral_word_ignores_spaces():
    """OCR이 단어 안에 공백을 넣어 읽어도 잡음(#188 채민님 리뷰)."""
    assert has_sure_non_oral_word("후시딘 연 고")
    assert has_sure_non_oral_word("점 안 액")
    assert not has_sure_non_oral_word("다올정 10mg")
