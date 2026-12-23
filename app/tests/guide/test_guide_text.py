"""먹는 법 문장 build_easy_text() (app/services/guide_text.py)와 7-1 how_to_take. DB 없이 가상 약 값으로 확인합니다."""

from app.dtos.prescription import ConfirmedDose, ConfirmedDrug
from app.services.guide_query import _how_to_take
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


def drug(
    doses: list[ConfirmedDose], *, times_per_day: int | None = None, dose_text: str = "1정", is_oral: bool | None = True
) -> ConfirmedDrug:
    return {
        "prescription_item_id": 1,
        "drug_id": None,
        "drug_name": "가상정",
        "drug_name_raw": "가상정",
        "ingredient_name": None,
        "has_public_data": False,
        "is_oral": is_oral,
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


def test_not_oral_drug_says_use_not_take():
    # 공공데이터에서 못 찾은 연고: 이름에 "연고"가 있어서 "사용하세요"
    ointment = drug([dose(1, "after_meal", "breakfast", 0), dose(2, "bedtime")], dose_text="적당량", is_oral=None)
    ointment |= {"drug_name": "가상연고", "drug_name_raw": "가상연고"}
    assert build_easy_text(ointment) == "하루 두 번(아침 식사 후, 자기 전) 적당량 사용하세요."

    # 공공데이터에는 먹는 약으로 잘못 들어간 점안액: 이름이 먼저라 "사용하세요"
    eye_drop = drug([dose(1, "bedtime")], dose_text="1방울", is_oral=True)
    eye_drop |= {"drug_name": "가상점안액", "drug_name_raw": "가상점안액", "has_public_data": True}
    assert build_easy_text(eye_drop) == "하루 한 번, 자기 전에 1방울씩 사용하세요."

    # OCR이 띄어 읽은 이름도 공백을 빼고 봄(text_rules.has_non_oral_hint_word)
    spaced = drug([dose(1, "bedtime")], dose_text="적당량", is_oral=None)
    spaced |= {"drug_name": "가상크 림", "drug_name_raw": "가상크 림"}
    assert build_easy_text(spaced) == "하루 한 번, 자기 전에 적당량 사용하세요."

    # 이름 뒤에 '주 1회'가 붙은 먹는 약은 '정주'로 보지 않아서 그대로 "드세요"
    weekly = drug([dose(1, "after_meal", "breakfast", 30)], is_oral=None)
    weekly |= {"drug_name": "가상정", "drug_name_raw": "가상정 주1회"}
    assert build_easy_text(weekly) == "하루 한 번, 아침 식사 후 30분에 1정씩 드세요."


def test_unmatched_tablet_says_take():
    # OCR이 이름을 잘못 읽어 못 찾은 알약도 이름에 "정"이 있으면 "드세요"
    d = drug([dose(1, "after_meal", "breakfast", 30)], is_oral=None)
    assert build_easy_text(d) == "하루 한 번, 아침 식사 후 30분에 1정씩 드세요."


def test_unmatched_without_clue_says_use():
    # 이름·단위에 먹는 약 단서가 없으면(액, mL) "사용하세요"
    d = drug([dose(1, None)], dose_text="10mL", is_oral=None)
    d |= {"drug_name": "가상액", "drug_name_raw": "가상액"}
    assert build_easy_text(d) == "하루 한 번, 10mL씩 사용하세요. 사용하시는 시간은 의사·약사에게 확인해 주세요."


def test_unmatched_vaginal_tablet_says_use():
    # 공공데이터와 일치하지 않는 약 이름에 '질정'이 있으면 "사용하세요"를 출력합니다(질에 넣는 약에 "드세요" 출력 방지).
    d = drug([dose(1, "bedtime")], is_oral=None)
    d |= {"drug_name": "카네스텐질정", "drug_name_raw": "카네스텐질정"}
    assert build_easy_text(d) == "하루 한 번, 자기 전에 1정씩 사용하세요."


def test_matched_donepezil_says_take():
    # 공공데이터와 일치하는 약 이름에 '질정'이 있어도 데이터(is_oral=True)를 따라 "드세요"를 출력합니다.
    d = drug([dose(1, "bedtime")], is_oral=True)
    d |= {"drug_name": "도네페질정", "drug_name_raw": "도네페질정", "has_public_data": True}
    assert build_easy_text(d) == "하루 한 번, 자기 전에 1정씩 드세요."


def test_how_to_take_as_needed():
    d = drug([], times_per_day=3) | {"is_as_needed": True, "schedule_status": None}
    how_to_take = _how_to_take(d)
    assert how_to_take["as_needed"] is True
    assert how_to_take["dose_times"] == []
    assert _how_to_take(drug([dose(1, "bedtime")]))["as_needed"] is False


def test_how_to_take_skipped_meals():
    # 점심을 먹지 않는 일과: 점심 회차는 시각 없이 skipped_meals로, 끼니를 모르는 회차는 제외 (7-1 비고)
    breakfast = dose(1, "after_meal", "breakfast", 30) | {"dose_time": "08:30"}
    lunch = dose(2, "after_meal", "lunch", 30) | {"schedule_status": "needs_check", "reason": "meal_skipped"}
    unknown = dose(3, None) | {"schedule_status": "needs_check", "reason": "timing_unknown"}
    how_to_take = _how_to_take(drug([breakfast, lunch, unknown]))
    assert (how_to_take["dose_times"], how_to_take["skipped_meals"]) == (["08:30"], ["lunch"])
    assert _how_to_take(drug([dose(1, "bedtime")]))["skipped_meals"] == []


def test_how_to_take_unconfirmed_dose_nos():
    # 끼니를 모르는 회차(meal_unknown)와 복용법을 모르는 회차(timing_unknown)만 번호로 안내 (7-1 비고, #359 리뷰)
    needs_check = {"schedule_status": "needs_check"}
    lunch = dose(1, "after_meal", "lunch", 30) | {"dose_time": "13:00"}
    no_meal = dose(2, "after_meal", None, 30) | needs_check | {"reason": "meal_unknown"}
    dinner = dose(3, "after_meal", "dinner", 30) | needs_check | {"reason": "meal_skipped"}
    no_timing = dose(4, None) | needs_check | {"reason": "timing_unknown"}
    how_to_take = _how_to_take(drug([lunch, no_meal, dinner, no_timing]))
    assert how_to_take["dose_times"] == ["13:00"]
    assert how_to_take["skipped_meals"] == ["dinner"]
    assert how_to_take["unconfirmed_dose_nos"] == [2, 4]
    assert _how_to_take(drug([lunch]))["unconfirmed_dose_nos"] == []
