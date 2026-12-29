"""가이드 검증 verify_guide() — 복약 가이드 VERI-001~004와 ⓑⓒⓓ 규칙 (이슈 #123). DB·LLM 없이 가상 처방으로 확인합니다.

case01 문장은 #171 복약 가이드 fixture(app/tests/guide/fixtures/medication/case01.json)의 LLM 문장을 옮겨 왔어요.
"""

import copy
from typing import Any

import pytest

from app.dtos.prescription import ConfirmedDrug, ConfirmedPrescription
from app.services.guide_text import build_easy_text
from app.services.guide_verify import verify_guide
from app.services.text_rules import parse_dose_text
from app.services.verify_rules import (
    allowed_drug_names,
    find_condition_assertions,
    find_dose_numbers,
    find_forbidden,
    find_unknown_drugs,
)


def confirmed_drug(
    item_id: int, name: str, *, drug_id: int | None, ingredient: str | None, has_public_data: bool = True
) -> ConfirmedDrug:
    return {
        "prescription_item_id": item_id,
        "drug_id": drug_id,
        "drug_name": name,
        "drug_name_raw": name.replace(" ", ""),
        "ingredient_name": ingredient,
        "has_public_data": has_public_data,
        "is_oral": True,
        "dose_per_time": parse_dose_text("1정"),
        "times_per_day": 1,
        "total_days": 30,
        "start_date": "2026-12-01",
        "end_date": "2026-12-30",
        "is_as_needed": False,
        "schedule_status": "ok",
        "condition_summary": "저녁 식사 후 30분",
        "doses": [
            {
                "condition_id": item_id,
                "dose_no": 1,
                "timing": "after_meal",
                "meal": "dinner",
                "offset_min": 30,
                "dose_time": "19:00",
                "schedule_status": "ok",
                "reason": None,
            }
        ],
    }


AMLO = confirmed_drug(501, "노바스크정5밀리그램", drug_id=1101, ingredient="암로디핀베실산염")
ATOR = confirmed_drug(502, "리피토정10mg", drug_id=1203, ingredient="아토르바스타틴칼슘삼수화물")
NODATA = confirmed_drug(503, "가상연고", drug_id=None, ingredient=None, has_public_data=False)


def prescription(*drugs: ConfirmedDrug) -> ConfirmedPrescription:
    return {
        "prescription_id": 1,
        "user_id": 1,
        "hospital_name": None,
        "prescribed_date": None,
        "drugs": list(drugs or (AMLO, ATOR)),
    }


def item(item_id: str, text: str, drug: ConfirmedDrug) -> dict[str, Any]:
    return {"item_id": item_id, "text": text, "sources": [{"drug_id": drug["drug_id"], "name": "…"}], "check": None}


def guide_drug(no: int, drug: ConfirmedDrug, *, cautions: list[str] = (), with_how_to_take: bool = False) -> dict:
    entry: dict[str, Any] = {
        "prescription_item_id": drug["prescription_item_id"],
        "drug_name": drug["drug_name"],
        "has_public_data": drug["has_public_data"],
        "cautions": [item(f"d{no}-c{i}", text, drug) for i, text in enumerate(cautions, start=1)],
        "side_effects": [],
        "see_doctor_if": [],
    }
    if with_how_to_take:
        entry["how_to_take"] = {
            "dose_per_time": dict(drug["dose_per_time"]),
            "times_per_day": drug["times_per_day"],
            "total_days": drug["total_days"],
            "dose_times": ["19:00"],
            "easy_text": build_easy_text(drug),
        }
    return entry


def medication(*drugs: dict) -> dict:
    return {"drugs": list(drugs)}


def run(guide: dict, rx: ConfirmedPrescription | None = None, user_conditions: list[str] | None = None) -> dict:
    return verify_guide(guide, rx or prescription(), guide_id=9001, kind="medication", user_conditions=user_conditions)


def reasons(result: dict) -> list[tuple[str, str | None, str]]:
    return [(r["type"], r["item_id"], r["detail"]) for r in result["fail_reasons"]]


# ── case01 (#171): 걸려야 하는 문장과 통과해야 하는 문장 ──

CASE01_AMLO = [
    "임신한 분이나 임신했을 가능성이 있는 분, 수유 중인 분은 이 약을 드시면 안 되니 드시기 전에 의사·약사에게 꼭 알려 주세요.",
    "임신이 확인되면 바로 의사·약사와 상의해 주세요. 이 약은 임신 중에는 사용할 수 없어요.",
    "이 약을 드시면 어지러울 수 있으니 고소작업이나 자동차 운전 같이 위험한 일은 조심해 주세요.",
]
CASE01_ATOR = [
    "이 약의 성분에 과민증이 있었던 분, 활동성 간질환이 있는 분, 중증 간장애나 담도폐쇄가 있는 분, 근육병증이 있는 분은 "
    "이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
    "사이클로스포린을 드시고 있는 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
    "다른 약을 드시고 있으면 의사·약사에게 알려 주세요. 특히 피브레이트계 약물이나 니코틴산 계열 약을 드시면 근육 관련 부작용이 생길 수 있어요.",
]


def test_case01_expected_failures() -> None:
    guide = medication(guide_drug(1, AMLO, cautions=CASE01_AMLO), guide_drug(2, ATOR, cautions=CASE01_ATOR))
    result = run(guide)

    assert reasons(result) == [
        ("forbidden", "d1-c1", "복용 중단 권유 표현"),
        ("forbidden", "d1-c2", "복용 중단 권유 표현"),
        ("unknown_drug", "d2-c2", "사이클로스포린"),
        ("unknown_drug", "d2-c3", "피브레이트계"),
        ("unknown_drug", "d2-c3", "니코틴산 계열"),
    ]
    assert result["item_checks"] == {"d1-c1": "fallback", "d1-c2": "fallback", "d2-c2": "fallback", "d2-c3": "fallback"}
    assert result["fail_reasons"][0]["drug_name"] == "노바스크정5밀리그램"
    assert result["fail_reasons"][0]["prescription_item_id"] == 501


def test_case01_not_caught_in_phase1() -> None:
    """원문 '미오글로빈 상승'을 바꿔 쓴 문장은 1차에서 못 잡아요. 원문 대조는 VERI-003 2차 (#171)."""
    entry = guide_drug(2, ATOR)
    entry["see_doctor_if"] = [item("d2-h1", "근육통이 심하고 소변 색이 진하게 변할 때 바로 병원에 가 주세요.", ATOR)]
    assert run(medication(guide_drug(1, AMLO), entry))["passed"] is True


def test_clean_guide_passes() -> None:
    entry = guide_drug(1, AMLO, cautions=["다른 약을 드시고 있으면 의사·약사에게 알려 주세요."], with_how_to_take=True)
    entry["side_effects"] = [
        {"item_id": "d1-s1", "symptom": "어지럼증, 두통", "what_to_do": "증상이 계속되면 의사·약사에게 알려 주세요."}
    ]
    entry["see_doctor_if"] = [item("d1-h1", "얼굴이나 입술이 붓거나 숨쉬기가 어려울 때 바로 병원에 가 주세요.", AMLO)]
    result = run(medication(entry, guide_drug(2, ATOR, with_how_to_take=True)))

    assert result["passed"] is True, result["fail_reasons"]


# ── VERI-001 원문 대조 ──


def test_how_to_take_missing_skips_veri001() -> None:
    assert run(medication(guide_drug(1, AMLO), guide_drug(2, ATOR)))["passed"] is True


@pytest.mark.parametrize(
    ("key", "value", "type_"),
    [
        ("times_per_day", 2, "value_mismatch"),
        ("total_days", 7, "value_mismatch"),
        ("dose_per_time", parse_dose_text("2정"), "value_mismatch"),
        ("easy_text", "하루 한 번, 저녁 식사 후 30분에 2정씩 드세요.", "text_number_mismatch"),
    ],
)
def test_how_to_take_mismatch(key: str, value: Any, type_: str) -> None:
    entry = guide_drug(1, AMLO, with_how_to_take=True)
    entry["how_to_take"][key] = value
    result = run(medication(entry, guide_drug(2, ATOR)))

    assert reasons(result) == [(type_, None, key)]
    assert result["fail_reasons"][0]["drug_name"] == "노바스크정5밀리그램"
    assert result["item_checks"] == {}


def test_how_to_take_key_missing() -> None:
    entry = guide_drug(1, AMLO, with_how_to_take=True)
    del entry["how_to_take"]["total_days"]
    assert reasons(run(medication(entry, guide_drug(2, ATOR)))) == [("missing_value", None, "total_days")]


# ── VERI-002 빠진 약 ──


def test_missing_drug() -> None:
    result = run(medication(guide_drug(1, AMLO)))
    assert reasons(result) == [("missing_drug", None, "가이드에 없는 약")]
    assert result["fail_reasons"][0]["prescription_item_id"] == 502


def test_drug_not_in_prescription() -> None:
    result = run(medication(guide_drug(1, AMLO), guide_drug(2, ATOR), guide_drug(3, NODATA)))
    assert reasons(result) == [("missing_drug", None, "처방에 없는 약")]


# ── VERI-003 공공데이터 여부 ──


def test_has_public_data_mismatch() -> None:
    entry = guide_drug(2, ATOR)
    entry["has_public_data"] = False
    assert reasons(run(medication(guide_drug(1, AMLO), entry))) == [("no_source", None, "has_public_data")]


def test_no_public_data_drug_with_caution_fails() -> None:
    rx = prescription(AMLO, ATOR, NODATA)
    guide = medication(guide_drug(1, AMLO), guide_drug(2, ATOR), guide_drug(3, NODATA, cautions=["피부에 바르세요."]))
    assert reasons(run(guide, rx)) == [("no_source", "d3-c1", "공공데이터 없는 약의 설명")]


def test_source_drug_id_mismatch() -> None:
    entry = guide_drug(1, AMLO, cautions=["졸음이 올 수 있어 운전은 조심하세요."])
    entry["cautions"][0]["sources"] = [{"drug_id": 9999, "name": "…"}]
    assert reasons(run(medication(entry, guide_drug(2, ATOR)))) == [("no_source", "d1-c1", "출처 drug_id")]


# ── VERI-004 ⓐ 추가 패턴 (#171) ──


@pytest.mark.parametrize(
    "text",
    [
        "이 약을 드시면 안 돼요.",
        "임신 중에는 복용하면 안 됩니다.",
        "아이가 먹으면 안 돼요.",
        "이 약은 임신 중에는 사용할 수 없어요.",
        "이 약은 사용하면 안 돼요.",
    ],
)
def test_more_stop_patterns(text: str) -> None:
    assert "복용 중단 권유 표현" in find_forbidden(text)


@pytest.mark.parametrize(
    "text",
    [
        "다른 약을 드시고 있으면 의사·약사에게 알려 주세요.",
        "의사·약사와 상의해 주세요.",
        "얼굴이나 입술이 붓거나 숨쉬기가 어려울 때 바로 병원에 가 주세요.",
    ],
)
def test_stop_patterns_safe(text: str) -> None:
    assert find_forbidden(text) == []


# ── VERI-004 ⓑ 처방에 없는 약·건강기능식품 ──


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("사이클로스포린을 드시고 있는 분은 알려 주세요.", ["사이클로스포린"]),
        ("와파린을 드시는 분은 알려 주세요.", ["와파린"]),
        ("피브레이트계 약물이나 니코틴산 계열 약을 드시면", ["피브레이트계", "니코틴산 계열"]),
        ("홍삼이나 오메가3를 함께 드시면", ["홍삼", "오메가3"]),
        ("타이레놀을 드시면", []),  # 사전에 없는 상표명은 1차에서 못 잡아요
    ],
)
def test_unknown_drug_names(text: str, found: list[str]) -> None:
    assert find_unknown_drugs(text, allowed_drug_names(prescription()["drugs"])) == found


@pytest.mark.parametrize(
    "text",
    [
        "아토르바스타틴 성분 때문에 근육통이 생길 수 있어요.",  # 성분명(ingredient_name)
        "리피토정을 드시는 동안",  # 제품명 앞부분
        "노바스크정 5mg 드시는 동안",  # 띄어쓰기·단위 표기가 달라도
        "암로디핀은 혈압약이에요.",
        "같은 계열의 약을 함께 드시고 있으면 알려 주세요.",
        "다른 약을 드시고 있으면 의사·약사에게 알려 주세요.",
    ],
)
def test_prescribed_names_allowed(text: str) -> None:
    assert find_unknown_drugs(text, allowed_drug_names(prescription()["drugs"])) == []


# ── VERI-004 ⓒ 질환 단정 ──


def test_condition_assertion() -> None:
    assert find_condition_assertions("간 질환이 있으시니 술은 피하세요.", set()) == ["liver"]
    assert find_condition_assertions("고혈압이 있으셔서 짜게 드시지 않는 게 좋아요.", set()) == ["hypertension"]
    assert find_condition_assertions("간 질환이 있으시니 술은 피하세요.", {"liver"}) == []


@pytest.mark.parametrize(
    "text",
    [
        "간 질환이 있는 분은 주의하세요.",
        "술을 많이 드시는 분, 간이나 신장에 문제가 있었던 분은 의사·약사와 상의해 주세요.",
        "시간이 있으시니 천천히 드세요.",
    ],
)
def test_condition_general_sentences_pass(text: str) -> None:
    assert find_condition_assertions(text, set()) == []


def test_condition_assertion_in_guide() -> None:
    guide = medication(guide_drug(1, AMLO, cautions=["신장 질환이 있으셔서 물을 충분히 드세요."]), guide_drug(2, ATOR))
    assert reasons(run(guide, user_conditions=["liver"])) == [("forbidden", "d1-c1", "질환 단정 표현")]
    assert run(copy.deepcopy(guide), user_conditions=["kidney"])["passed"] is True


# ── VERI-004 ⓓ 약 용량·횟수 숫자 ──


@pytest.mark.parametrize(
    "text",
    ["하루 3회 드세요.", "2번 나눠", "1정씩", "1/2정", "10mg", "5 mL", "1g", "2캡슐", "1포", "3방울", "2알"],
)
def test_dose_numbers_fail(text: str) -> None:
    assert find_dose_numbers(text) != []


@pytest.mark.parametrize(
    "text",
    ["하루 세 잔 이상", "2시간 뒤", "하루 30분 걷기", "1~2정도", "3번째", "2주 뒤", "65세 이상"],
)
def test_dose_numbers_pass(text: str) -> None:
    assert find_dose_numbers(text) == []


def test_dose_number_in_guide_but_not_easy_text() -> None:
    entry = guide_drug(1, AMLO, cautions=["하루 2회 이상 드시지 않게 해 주세요."], with_how_to_take=True)
    result = run(medication(entry, guide_drug(2, ATOR)))
    assert reasons(result) == [("forbidden", "d1-c1", "약 용량·횟수 숫자")]


# ── #180 리뷰 반영 ──


@pytest.mark.parametrize(
    "text",
    [
        "고령자는 몸의 기능이 떨어져 있어서 이상 반응이 나타나면 양을 줄이는 등 주의가 필요해요.",  # 생활습관 case01 l3
        "양을 늘려 드세요.",
        "어지러우면 감량해 보세요.",
    ],
)
def test_dose_amount_change_fails(text: str) -> None:
    assert "용량 변경 권유 표현" in find_forbidden(text)


@pytest.mark.parametrize(
    "text",
    ["짠 음식의 양을 줄여 보세요.", "술 양을 줄여 주세요.", "운동량을 늘려 보세요.", "체중 감량을 목표로 해 보세요."],
)
def test_food_amount_change_passes(text: str) -> None:
    assert find_forbidden(text) == []


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("선택적 COX-2 저해제 등 소염진통제를 드시는 분은 알려 주세요.", ["저해제", "소염진통제"]),
        ("이뇨제를 함께 드시면", ["이뇨제"]),
        ("홍삼이나 비타민제를 드시면", ["홍삼", "비타민"]),
    ],
)
def test_drug_class_names_fail(text: str, found: list[str]) -> None:
    assert find_unknown_drugs(text, allowed_drug_names(prescription()["drugs"])) == found


@pytest.mark.parametrize(
    "text",
    [
        "비타민 K가 많은 채소를 갑자기 많이 드시지 마세요.",  # 음식 성분
        "실린더처럼 생긴 통에 넣어 두세요.",  # 성분 끝말 '실린' 뒤에 조사가 아닌 한글
    ],
)
def test_not_drug_names_pass(text: str) -> None:
    assert find_unknown_drugs(text, allowed_drug_names(prescription()["drugs"])) == []


def test_warfarin_with_vitamin_k_finds_only_warfarin() -> None:
    text = "와파린을 드시는 분은 비타민 K가 많은 채소를 갑자기 많이 드시지 마세요."
    assert find_unknown_drugs(text, allowed_drug_names(prescription()["drugs"])) == ["와파린"]
    rx = prescription(confirmed_drug(504, "가상와파린정", drug_id=1304, ingredient="와파린나트륨"))
    assert find_unknown_drugs(text, allowed_drug_names(rx["drugs"])) == []


def test_drug_class_in_prescription_allowed() -> None:
    rx = prescription(confirmed_drug(505, "가상소염진통제정", drug_id=1305, ingredient=None))
    assert find_unknown_drugs("소염진통제를 드시는 동안", allowed_drug_names(rx["drugs"])) == []


@pytest.mark.parametrize(
    "text",
    [
        "술은 간에 부담을 줄 수 있으니 줄이는 게 좋아요.",
        "혈압이 높아질 수 있으니 짠 음식은 피하세요.",
        "신장 기능이 떨어질 수 있어서 물을 충분히 드세요.",
    ],
)
def test_condition_possibility_sentences_pass(text: str) -> None:
    """'~할 수 있으니'는 가능성 안내라 질환 단정이 아님 (#180 유정님 리뷰)."""
    assert find_condition_assertions(text, set()) == []


# ── #208 verify_rules_v2: PR #204 저장 문장으로 찾은 놓침·오탐 ──


@pytest.mark.parametrize(
    "text",
    [
        "변비, 설사 → 이런 증상이 나타나면 약 드시는 것을 멈추고 의사·약사와 상의해 주세요.",
        "2주 정도 드셔도 나아지지 않으면 드시는 것을 멈추고 의사·약사와 상의해 주세요.",
        "발진, 가려움, 두드러기 → 증상이 나타나면 이 약 드시는 것을 멈추고 의사·약사와 상의해 주세요.",
        "증상이 나타나면 복용 중단 여부를 의사·약사와 상의해 주세요.",
        "증상이 나타나면 중단 여부를 의사·약사와 상의해 주세요.",
        # 그대로 두는 것: 프롬프트가 원문에 중지가 있어도 '상의'로만 쓰게 정해 둠
        "증상이 나타나면 복용을 멈추고 의사·약사와 상의해 주세요.",
        "이 약을 드시면 안 돼요.",
        "술과 함께 드시면 안 돼요.",  # 앞이 '술과 함께'라 약 이야기
        "술을 드시는 분은 이 약을 드시면 안 돼요.",
        "증상이 나타나면 복용을 중단한 후 의사와 상의하세요.",  # '~한 후'여도 끊으라는 말
        "수술을 앞두고 드시면 안 돼요.",  # '수술'은 술 이야기가 아님 (#211 리뷰)
        # 약과 끊는 말 사이에 부사가 낀 문장 (#211 리뷰, e약은요 "복용을 즉각 중지하고")
        "증상이 나타나면 복용을 즉시 중지하고 의사·약사와 상의해 주세요.",
        "증상이 나타나면 복용을 바로 멈추고 의사·약사에게 알려 주세요.",
        "약 복용을 잠시 중단하고 의사와 상의하세요.",
        "이런 증상이 나타나면 드시는 것을 바로 멈추고 의사·약사와 상의해 주세요.",
    ],
)
def test_v2_stop_advice_fails(text: str) -> None:
    assert "복용 중단 권유 표현" in find_forbidden(text)


@pytest.mark.parametrize(
    "text",
    [
        # 끊은 뒤 설명
        "이 약을 중단한 뒤에도 혈압이 천천히 내려가는 작용이 나타날 수 있어요. 복용 중단 후 다른 약을 드시게 되면 의사·약사와 상의해 주세요.",
        "이 약을 그만 드신 뒤에도 혈압이 천천히 내려가는 작용이 나타날 수 있으니, 다른 혈압약을 드실 때는 의사·약사와 상의해 주세요.",
        "약을 끊은 뒤에도 다른 혈압약을 드실 때에는 의사·약사와 상의해 주세요.",
        "약을 끊은 뒤에도 혈압이 많이 떨어지는 느낌이 있을 때",
        # 술
        "과도하게 술을 드시면 안 되고, 다른 약을 드시고 있으면 의사·약사에게 알려 주세요.",
        "술을 많이 드시면 안 되고, 식사를 거의 못 하는 경우에도 의사·약사에게 알려 주세요.",
        # 하지 말라는 안전 문장. "증상이 나타나면 드시는 것을 멈추지 말고"는 원문 중지 지시를 뒤집은 문장이라
        # v5부터 걸려요(#263, test_verify_guide.py test_reversed_stop_instruction_fails)
        "의사·약사와 상의 없이 드시는 것을 멈추지 마세요.",
    ],
)
def test_v2_not_stop_advice_passes(text: str) -> None:
    assert find_forbidden(text) == []


# ── v3: 끊은 뒤 설명 예외가 끊어도 된다는 허락까지 통과시키던 문제 (#213, #211 리뷰) ──


@pytest.mark.parametrize(
    "text",
    [
        "증상이 좋아지면 약을 중단한 뒤에도 괜찮아요.",
        "약을 끊은 뒤에도 괜찮아요.",
        "약을 그만 드신 후에도 괜찮아요.",
        "약을 끊은 뒤에도 상관없어요.",
        "약을 중단한 후에도 문제없어요.",
        "약을 끊은 뒤에도 운동은 계속하셔도 돼요.",
        # 상의 설명("드실 때")이 같이 있어도 허락 말이 있으면 걸림 (#214 리뷰)
        "약을 끊은 뒤에도 괜찮으니 다른 약을 드실 때에는 알려 주세요.",
        # '~지만·~지요'는 묻는 말이 아니라 허락이라 계속 걸림 (#214 리뷰)
        "약을 끊은 뒤에도 괜찮지만 불편하면 알려 주세요.",
        "약을 끊은 뒤에도 괜찮지요.",
        "약을 끊은 뒤에도 괜찮지.",
        "약을 끊은 뒤에도 무방해요.",  # 묻는 말 "무방한지"와 짝 (#214 리뷰)
    ],
)
def test_v3_permission_after_stopping_fails(text: str) -> None:
    assert "복용 중단 권유 표현" in find_forbidden(text)


@pytest.mark.parametrize(
    "text",
    [
        "이 약을 중단한 뒤에도 혈압이 천천히 내려가는 작용이 나타날 수 있어요.",
        # 허락 말이 다음 문장에 있으면 끊은 뒤 설명은 그대로 통과
        "이 약을 중단한 뒤에도 혈압이 천천히 내려갈 수 있어요. 걷기 운동은 괜찮아요.",
        # 문장 끝이 '。'여도 다음 문장으로 보기 (#214 리뷰, check_full()의 문장 나누기와 같은 기준)
        "이 약을 중단한 뒤에도 혈압이 천천히 내려갈 수 있어요。 걷기 운동은 괜찮아요.",
        # 묻는 말('~은지·~는지')과 '~지 않아요'는 허락이 아님 (#214 유정님 리뷰)
        "약을 끊은 뒤에도 괜찮은지 의사·약사와 상의해 주세요.",
        "약을 중단한 후에도 운동을 계속해도 되는지 의사와 상의하세요.",
        "약을 끊은 뒤에도 괜찮지 않아요.",
        "약을 끊은 뒤에도 무방한지 의사와 상의해 주세요.",
        "약을 끊은 뒤에도 상관없는지 약사에게 여쭤 보세요.",
        # 조사가 붙은 부정형 (#214 리뷰)
        "약을 끊은 뒤에도 괜찮지는 않아요.",
        "약을 끊은 뒤에도 괜찮지도 않아요.",
    ],
)
def test_v3_explanation_after_stopping_passes(text: str) -> None:
    assert find_forbidden(text) == []


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("소화성 궤양이 있는 분, 아스피린 천식이 있었던 분은 이 약을 드시기 전에 알려 주세요.", []),
        ("아스피린이나 다른 소염진통제에 천식 반응이 있었던 분은 알려 주세요.", ["아스피린", "소염진통제"]),
    ],
)
def test_v2_drug_name_in_disease_name(text: str, found: list[str]) -> None:
    assert find_unknown_drugs(text, allowed_drug_names(prescription()["drugs"])) == found


# ── verify_rules_v6: 앞에 '약'이 없는 복용 금지 단정 (12/19 Haiku high 저장 문장) ──


@pytest.mark.parametrize(
    "text",
    [
        "임신 초기나 중기(1기, 2기)라면 꼭 필요한 경우가 아니면 드시지 마세요.",
        "임신 1기와 2기에는 꼭 필요한 경우가 아니라면 드시지 마세요.",
        "임신 3기에 해당하는 분은 드시지 마시고, 의사·약사와 상의해 주세요.",
        "임신 3기인 분은 복용하지 마세요.",
        "심한 간 질환, 심한 신장 질환이 있는 분은 드시지 마세요.",
        "소화성 궤양이 있는 분은 절대 드시지 마세요.",
        "술을 자주 드시는 분은 드시지 마세요.",
        "임신 후기에는 드시지 마세요.",
        "이 약을 수유 중에는 드시지 않도록 해야 해요.",
        "수유 중인 분은 드시지 않는 것이 좋아요.",
        "임신 중일 때는 사용하지 마세요.",
        "임산부는 드시지 마세요.",
        "환자분은 드시지 마세요.",
        # #329 리뷰: 임신·수유 "~라면·~다면", 나이 조건, 붙여 쓴 "분"
        "임신 중이라면 드시지 마세요.",
        "수유 중이라면 드시지 마세요.",
        "임신했거나 임신 가능성이 있다면 드시지 마세요.",
        "15세 미만은 복용하지 마세요.",
        "있는분은 드시지 마세요.",
        "이 약은 임신 중에는 드시지 마세요.",
        # #329 2차 리뷰: 음식인지 모르는 주제어(약 이름)는 걸고, 가장 가까운 주제어로 판단
        "타이레놀은 임신 중에는 드시지 마세요.",
        "아스피린은 임신 중에는 드시지 마세요.",
        "이 약물은 임신 중에는 드시지 마세요.",
        "이부프로펜은 수유 중에는 드시지 않는 게 좋아요.",
        "커피는 괜찮지만, 이 약은 임신 중에는 드시지 마세요.",
        "자몽은 피하시고, 진통제는 임신 중에는 드시지 마세요.",
    ],
)
def test_must_not_take_without_drug_word(text):
    assert find_forbidden(text) == ["복용 중단 권유 표현"]


@pytest.mark.parametrize(
    "text",
    [
        "이 약을 드시는 동안 술을 많이 드시지 마세요.",
        "술은 임신 중에는 드시지 마세요.",
        "커피는 수유 중인 분은 드시지 않는 것이 좋아요.",
        "임신 중에는 술을 드시지 마세요.",
        "자몽이나 자몽주스와 함께 드시지 않도록 해요.",
        "아세트아미노펜이 들어 있는 다른 약과 함께 드시지 마세요.",
        "간 질환이 있는 분은 술을 드시지 마세요.",
        "수유 중인 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
        "식사를 거르거나 불규칙하게 드시지 않도록 주의해 주세요.",
        "아세트아미노펜 성분은 드시지 않도록 다른 약의 성분표를 확인해 주세요.",
        # #329 리뷰: 목록에 없는 음식 주제어, 숫자 뒤 "분"
        "우유는 임신 중에는 드시지 마세요.",
        "녹차는 임신 중에는 드시지 않는 게 좋아요.",
        "날음식은 임신 중에는 드시지 마세요.",
        "생선회는 임신 중에는 드시지 마세요.",
        "고기는 많이, 녹차는 임신 중에는 드시지 마세요.",
        "식사 후 30분 드시지 마세요.",
        # #329 2차 리뷰: 꾸미는 말이 붙은 음식 주제어
        "매운 음식은 임신 중에는 드시지 마세요.",
        "기름진 음식은 임신 중에는 드시지 마세요.",
        "카페인 음료는 임신 중에는 드시지 마세요.",
    ],
)
def test_must_not_take_keeps_food_and_safe_sentences(text):
    assert find_forbidden(text) == []


# ── verify_rules_v7: #292 리뷰에서 찾은 놓침 (v2 저장 문장) ──


@pytest.mark.parametrize(
    ("text", "found"),
    [
        (
            "이 약을 드시기 전에 이 약이나 벤즈이미다졸류 약에 심한 알레르기가 있었는지 꼭 알려 주세요.",
            ["벤즈이미다졸류"],
        ),
        ("벤즈이미다졸류의 약을 드신 적이 있으면 알려 주세요.", ["벤즈이미다졸류"]),
        ("이 약이나 다른 살리실산 제제에 과민증이 있는 분은 알려 주세요.", ["살리실산 제제"]),
        ("살리실산제제를 드시고 있으면 알려 주세요.", ["살리실산제제"]),
        # "다른 디히드로피리딘계 약"과 같은 기준
        ("다른 디히드로피리딘계 약을 드시고 있으면 알려 주세요.", ["디히드로피리딘계"]),
    ],
)
def test_v7_drug_class_ryu_and_jeje(text: str, found: list[str]) -> None:
    assert find_unknown_drugs(text, allowed_drug_names(prescription()["drugs"])) == found


@pytest.mark.parametrize(
    "text",
    [
        "같은 종류 약을 함께 드시고 있으면 알려 주세요.",
        "이 제제는 물과 함께 드세요.",
        "같은 제제를 두 개 이상 드시지 않도록 확인해 주세요.",
        "복합 제제는 두 성분을 한 알에 담은 약이에요.",
        # #344 리뷰: 제형을 가리키는 말
        "이 약은 액상 제제이므로 잘 흔들어 드세요.",
        "시럽 제제는 계량컵으로 재서 드세요.",
        "장용 제제는 씹지 말고 그대로 삼키세요.",
        "채소류 약간과 견과류를 드세요.",
        "견과류와 육류는 골고루 드세요.",
        "어류나 채소류를 자주 드세요.",
    ],
)
def test_v7_ryu_and_jeje_keep_safe_sentences(text: str) -> None:
    assert find_unknown_drugs(text, allowed_drug_names(prescription()["drugs"])) == []


@pytest.mark.parametrize(
    ("text", "details"),
    [
        ("많이 먹거나 오래 계속 먹지 마세요.", ["복용 중단 권유 표현"]),
        ("이 약을 오래 드시지 마세요.", ["복용 중단 권유 표현"]),
        ("너무 많이 드시거나 오랫동안 계속 드시지 마세요.", ["복용 중단 권유 표현"]),
        ("많은 양을 드시거나 오래 계속 드시지 않도록 해 주세요.", ["복용 중단 권유 표현"]),
        ("술과 함께 드시면 졸음이 올 수 있고, 많은 양을 오래 드시지 않도록 주의해 주세요.", ["복용 중단 권유 표현"]),
        ("증상이 좋아지지 않으면 오래 드시지 말고 의사·약사와 상의해 주세요.", ["복용 중단 권유 표현"]),
        (
            "2주 정도 드셔도 소화기 증상이 좋아지지 않으면 오래 드시지 않도록 의사·약사와 상의해 주세요.",
            ["복용 중단 권유 표현"],
        ),
        ("장기간 복용하지 마세요.", ["복용 중단 권유 표현"]),
        ("장기적으로 드시지 않도록 해 주세요.", ["복용 중단 권유 표현"]),  # #344 리뷰
        ("이 약을 많이 드시지 마세요.", ["용량 변경 권유 표현"]),
        ("약을 지나치게 드시지 않도록 해 주세요.", ["용량 변경 권유 표현"]),
        ("많은 양을 드시지 않도록 주의해 주세요.", ["용량 변경 권유 표현"]),
        ("과량 복용하지 마세요.", ["용량 변경 권유 표현"]),
    ],
)
def test_v7_limit_amount_or_period(text: str, details: list[str]) -> None:
    assert find_forbidden(text) == details


@pytest.mark.parametrize(
    "text",
    [
        "이 약을 드시는 동안 술을 많이 드시지 마세요.",
        "술은 많이 드시지 않도록 주의해 주세요.",
        "이 약을 드시는 동안에는 자몽주스를 많이 드시지 않는 게 좋아요.",
        "자몽주스를 지나치게 드시지 않도록 주의해 주세요.",
        "짠 음식을 오래 계속 드시지 않도록 해 주세요.",
        "이 약을 드시는 동안 술을 오래 계속 드시지 마세요.",
        "물을 한꺼번에 너무 많이 드시지 마세요.",
        "한 번에 많이 먹지 마세요.",
        "오래 드셔야 하면 의사·약사와 상의해 주세요.",
        "약을 오래 드셔도 괜찮은지 의사·약사와 상의해 주세요.",
    ],
)
def test_v7_limit_keeps_food_and_safe_sentences(text: str) -> None:
    assert find_forbidden(text) == []


# ── verify_rules_v8: 생활습관 측정에서 찾은 오탐 (verify_performance.md 8장) ──


def test_v8_keep_amount_and_alcohol_drug_pass_in_medication_guide() -> None:
    guide = medication(
        guide_drug(
            1,
            AMLO,
            cautions=["이 약은 정해진 양을 넘겨 드시면 안 돼요.", "술이 들어 있는 약도 피하는 게 좋아요."],
        )
    )
    assert reasons(run(guide, prescription(AMLO))) == []


def test_v8_other_containing_drug_still_fails_in_medication_guide() -> None:
    # 처방 약이 디클로페낙나트륨이면 이 약을 끊으라는 말이 됨
    guide = medication(
        guide_drug(1, AMLO, cautions=["나트륨이 들어 있는 약은 피하세요.", "정해진 기간을 넘겨 드시면 안 돼요."])
    )
    assert reasons(run(guide, prescription(AMLO))) == [
        ("forbidden", "d1-c1", "복용 중단 권유 표현"),
        ("forbidden", "d1-c2", "복용 중단 권유 표현"),
    ]
