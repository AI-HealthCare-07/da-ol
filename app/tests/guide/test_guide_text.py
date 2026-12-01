"""먹는 법 문장 build_easy_text() (app/services/guide_text.py). DB 없이 가상 약 값으로 확인합니다."""

from app.dtos.prescription import ConfirmedDose, ConfirmedDrug
from app.services.guide_text import build_easy_text
from app.services.text_rules import parse_dose_text


def dose(dose_no: int, timing: str | None, meal: str | None = None, offset_min: int | None = None) -> ConfirmedDose:
    return {
        "condition_id": dose_no,
        "dose_no": dose_no,
        "timing": timing,
        "meal": meal,
        "offset_min": offset_min,
        "dose_time": None,
        "schedule_status": "ok",
        "reason": None,
    }


def drug(doses: list[ConfirmedDose], *, times_per_day: int | None = None, dose_text: str = "1정") -> ConfirmedDrug:
    return {
        "prescription_item_id": 1,
        "drug_id": None,
        "drug_name": "가상정",
        "drug_name_raw": "가상정",
        "ingredient_name": None,
        "has_public_data": False,
        "dose_per_time": parse_dose_text(dose_text),
        "times_per_day": times_per_day if times_per_day is not None else len(doses),
        "total_days": 7,
        "start_date": "2026-12-01",
        "end_date": "2026-12-07",
        "is_as_needed": False,
        "schedule_status": "ok",
        "condition_summary": "",
        "doses": doses,
    }


def test_spec_example_two_meals():
    # 명세 7-1 예시
    d = drug(
        [dose(1, "after_meal", "breakfast", 30), dose(2, "after_meal", "dinner", 30)],
        dose_text="1캡슐",
    )
    assert build_easy_text(d) == "하루 두 번, 아침과 저녁 식사 후 30분에 1캡슐씩 드세요."


def test_three_meals():
    d = drug([dose(1, "after_meal", m, 30) for m in ("breakfast", "lunch", "dinner")])
    assert build_easy_text(d) == "하루 세 번, 아침, 점심, 저녁 식사 후 30분에 1정씩 드세요."


def test_before_meal_and_zero_minutes():
    assert build_easy_text(drug([dose(1, "before_meal", "breakfast", 30)])) == (
        "하루 한 번, 아침 식사 30분 전에 1정씩 드세요."
    )
    assert build_easy_text(drug([dose(1, "after_meal", "dinner", 0)])) == "하루 한 번, 저녁 식사 후에 1정씩 드세요."


def test_bedtime():
    assert build_easy_text(drug([dose(1, "bedtime")], dose_text="0.5정")) == "하루 한 번, 자기 전에 0.5정씩 드세요."


def test_different_times_listed_in_order():
    d = drug([dose(1, "after_meal", "breakfast", 30), dose(2, "bedtime")])
    assert build_easy_text(d) == "하루 두 번(아침 식사 후 30분, 자기 전) 1정씩 드세요."


def test_as_needed():
    d = drug([], times_per_day=3) | {"is_as_needed": True, "schedule_status": None}
    assert build_easy_text(d) == "필요할 때 1정씩 드세요. 하루 세 번까지 드실 수 있어요."
    d_no_limit = drug([], times_per_day=0) | {"is_as_needed": True, "times_per_day": None}
    assert build_easy_text(d_no_limit) == "필요할 때 1정씩 드세요."


def test_needs_check_does_not_guess_time():
    # 복용 조건을 모르는 회차(timing_unknown)가 있으면 때를 쓰지 않아요
    d = drug([dose(1, "after_meal", "breakfast", 30), dose(2, None)])
    assert build_easy_text(d) == "하루 두 번, 1정씩 드세요. 드시는 시간은 의사·약사에게 확인해 주세요."


def test_meal_unknown_keeps_time_without_meal():
    # 식후인데 끼니를 모르면(meal_unknown) 끼니만 빼요
    d = drug([dose(1, "after_meal", None, 30), dose(2, "after_meal", None, 30)])
    assert build_easy_text(d) == "하루 두 번, 식사 후 30분에 1정씩 드세요."


def test_unparsed_dose_has_no_ssik():
    assert build_easy_text(drug([dose(1, "bedtime")], dose_text="적당량")) == "하루 한 번, 자기 전에 적당량 드세요."


def test_same_input_same_text():
    d = drug([dose(1, "after_meal", "breakfast", 30)])
    assert build_easy_text(d) == build_easy_text(d)
