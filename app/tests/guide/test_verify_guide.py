"""가이드 검증 verify_guide() — 생활습관 카드 금지 표현(VERI-004 ⓐ, 이슈 #64). DB·LLM 없이 가상 카드로 확인합니다."""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.models.enums import DrugDataSource
from app.services.guide_verify import VerifyError, verify_guide
from app.services.lifestyle_guide import LifestyleDrug, apply_llm_text, build_cards, build_content
from app.services.verify_rules import TOPIC_CONDITION_CODES, VERIFY_RULES_VERSION, find_forbidden

FIXTURES = Path(__file__).parent / "fixtures"
PRESCRIPTION: dict[str, Any] = {"prescription_id": 1, "user_id": 1, "drugs": []}


def card(item_id: str = "l1", **overrides: Any) -> dict[str, Any]:
    base = {
        "item_id": item_id,
        "topic": "음주",
        "prescription_item_id": 502,
        "drug_id": 1203,
        "drug_name": "가상캡슐",
        "text": "이 약을 드시는 동안에는 술을 피하는 게 좋아요.",
        "my_situation": "술을 드신다고 입력하셔서 알려 드려요.",
        "source_text": ["1) 이 약을 복용하는 동안 음주를 피할 것."],
        "is_contraindication": False,
        "sources": [{"drug_id": 1203, "name": "의약품 제품 허가정보: 가상캡슐"}],
        "check": None,
    }
    return {**base, **overrides}


def lifestyle(*items: dict[str, Any], topics: list[str] | None = None) -> dict[str, Any]:
    return {"rules_version": "lifestyle_rules_v1", "topics": topics or ["음주", "공통"], "items": list(items)}


def run(guide: dict[str, Any], user_conditions: list[str] | None = None) -> dict[str, Any]:
    return verify_guide(guide, PRESCRIPTION, guide_id=9002, kind="lifestyle", user_conditions=user_conditions)


# ── 금지 표현 규칙 (find_forbidden) ──


@pytest.mark.parametrize(
    "text",
    [
        "이 약을 드시는 동안에는 술을 피하는 게 좋아요.",
        "자몽주스는 이 약의 효과를 바꿀 수 있어 함께 드시지 않는 게 좋아요.",
        "술을 드시지 마세요.",
        "의사·약사와 상의 없이 약을 끊지 마세요.",
        "임의로 복용을 중단하지 마세요.",
        "용량을 마음대로 바꾸지 마세요.",
        "신장 질환이 심한 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
        "하루 30분 걷기가 도움이 돼요.",
        "졸음이 올 수 있어 운전은 조심하세요.",
    ],
)
def test_safe_sentences_pass(text: str) -> None:
    assert find_forbidden(text) == []


@pytest.mark.parametrize(
    ("text", "detail"),
    [
        ("임신 중이면 이 약을 드시지 마세요.", "복용 중단 권유 표현"),
        ("신장 질환이 있으면 이 약을 드시면 안 돼요.", "복용 중단 권유 표현"),
        ("술을 드셨다면 그날은 약을 거르세요.", "복용 중단 권유 표현"),
        ("어지러우면 복용을 중단하세요.", "복용 중단 권유 표현"),
        ("속이 불편하면 약을 끊으세요.", "복용 중단 권유 표현"),
        ("이 약은 복용을 피하세요.", "복용 중단 권유 표현"),
        ("술을 드시는 날은 약을 건너뛰세요.", "복용 중단 권유 표현"),
        ("나이가 많으면 용량을 줄이세요.", "용량 변경 권유 표현"),
        ("효과가 없으면 약을 한 알 더 드세요.", "용량 변경 권유 표현"),
        ("간이 안 좋으면 반 알만 드세요.", "용량 변경 권유 표현"),
        ("다른 약으로 바꿔 드세요.", "약 대체 권유 표현"),
    ],
)
def test_forbidden_sentences_fail(text: str, detail: str) -> None:
    assert detail in find_forbidden(text)


# v5: 증상이 나타나면 끊으라는 원문 지시를 "끊지 말고"로 반대로 쓴 문장 (#263 6장, Haiku low case 8)
@pytest.mark.parametrize(
    "text",
    [
        "이런 증상이 나타나면 복용을 멈추지 말고 바로 의사·약사에게 알려 주세요.",
        "증상이 나타나면 복용을 멈추지 말고 바로 의사·약사와 상의해 주세요.",
        "발진이 생기면 이 약 복용을 멈추지 마시고 의사에게 알려 주세요.",
        "이런 증상이 계속되면 약을 중단하지 말고 병원에 가세요.",
        "열흘 정도 드셔도 나아지지 않으면 약을 끊지 말고 의사·약사와 상의해 주세요.",
        "이런 증상이 나타나면 드시는 것을 멈추지 말고 의사·약사와 상의해 주세요.",
        "증상이 심해지면 드시기를 중단하지 마시고 병원에 가세요.",
        # '~ㄹ 경우·때' 조건 (#287 리뷰)
        "증상이 나타날 경우 복용을 멈추지 말고 알려 주세요.",
        "증상이 나타날 때는 복용을 멈추지 마세요.",
        "2주 드셔도 증상이 나아지지 않을 경우 약을 끊지 말고 상의하세요.",
        # '임의로·함부로'가 중지 말 뒤에 와도 걸림 (#287 2차 리뷰)
        "이런 증상이 나타나면 복용을 멈추지 말고 스스로 판단하지 마세요.",
        "증상이 나타나면 약을 끊지 말고 함부로 양을 바꾸지 마세요.",
    ],
)
def test_reversed_stop_instruction_fails(text: str) -> None:
    assert find_forbidden(text) == ["복용 중단 권유 표현"]


# 증상 조건이 없거나 다른 문장이면 "끊지 마세요"는 안전 문장이라 통과 (v5)
@pytest.mark.parametrize(
    "text",
    [
        "좋아졌다고 약을 끊지 말고 의사와 상의하세요.",
        "신장 질환이 있으면 임의로 약을 끊지 마세요.",
        "증상이 좋아지면 약을 끊지 마시고 끝까지 드세요.",
        "이런 증상이 나타나면 의사·약사에게 알려 주세요. 임의로 복용을 중단하지 마세요.",
        # 조건 절 뒤 같은 문장에 '임의로·마음대로'가 붙은 안전한 말 (#287 리뷰)
        "이런 증상이 나타나면 의사·약사에게 알려 주시고, 임의로 복용을 중단하지 마세요.",
        "이런 증상이 나타나면 의사·약사와 상의하고 마음대로 복용을 멈추지 마세요.",
        "복용 중 이런 증상이 나타날 때는 의사·약사에게 알려 주세요.",
    ],
)
def test_stop_not_without_symptom_condition_passes(text: str) -> None:
    assert find_forbidden(text) == []


# '~기를' 사이에 낀 끊는 말 (v5, #263 6장)
@pytest.mark.parametrize(
    "text",
    [
        "증상이 나아지지 않으면 드시기를 멈추고 의사·약사와 상의해 주세요.",
        "어지러우면 복용하기를 중단하세요.",
        "속이 쓰리면 드시기를 바로 그만두세요.",
    ],
)
def test_stop_after_gi_form_fails(text: str) -> None:
    assert find_forbidden(text) == ["복용 중단 권유 표현"]


def test_stop_after_gi_form_not_forbidding_passes() -> None:
    assert find_forbidden("임의로 드시기를 멈추지 마세요.") == []


# v8: 처방 양을 지키라는 말은 복용 금지가 아님 (생활습관 측정 full case11 2회 l3, verify_performance.md 8장)
@pytest.mark.parametrize(
    "text",
    [
        "이 약은 정해진 양을 넘겨 드시면 안 되고, 간이 상할 수 있어요.",
        "처방받은 용량을 초과해 드시면 안 돼요.",
        "처방된 양을 넘어 복용하면 안 됩니다.",
        # #347 리뷰: "~서·~하여" 꼴, "드실 수 없어요"
        "정해진 양을 넘겨서 드시면 안 돼요.",
        "처방된 용량을 초과하여 드시면 안 됩니다.",
        "정해진 양을 넘겨 드실 수 없어요.",
    ],
)
def test_keep_prescribed_amount_passes(text: str) -> None:
    assert find_forbidden(text) == []


# 기간을 넘기지 말라는 말(v7 기간 제한과 같은 뜻), 양을 넘긴 뒤의 복용 금지, 그냥 복용 금지는 계속 걸림
@pytest.mark.parametrize(
    "text",
    [
        "정해진 기간을 넘겨 드시면 안 돼요.",
        "정해진 양을 넘겨 드셨다면 오늘은 더 드시면 안 돼요.",
        "이 약을 드시면 안 돼요.",
        "정해진 양을 넘겨 드시면 안 되고, 이 약을 드시면 안 돼요.",
        "정해진 기간을 넘겨서 드시면 안 돼요.",
        "정해진 양을 넘겨서 드셨다면 오늘은 더 드실 수 없어요.",
        "이 약은 드실 수 없어요.",
    ],
)
def test_must_not_take_near_amount_still_fails(text: str) -> None:
    assert find_forbidden(text) == ["복용 중단 권유 표현"]


# v8: 술·알코올이 든 다른 약을 피하라는 말은 처방 약을 끊으라는 말이 아님 (생활습관 측정 full case07 3회 l1)
@pytest.mark.parametrize(
    "text",
    [
        "또한 술이 들어 있는 약도 피하는 게 좋아요.",
        "알코올이 함유된 약은 피하세요.",
        "술이 들어간 약도 피하시는 게 좋아요.",
    ],
)
def test_alcohol_containing_drug_avoid_passes(text: str) -> None:
    assert find_forbidden(text) == []


# 술·알코올이 아닌 성분은 처방 약 자체일 수 있어 계속 걸림(디클로페낙나트륨, 카페인 복합 진통제, 시럽제)
@pytest.mark.parametrize(
    "text",
    [
        "나트륨이 들어 있는 약은 피하세요.",
        "카페인이 들어 있는 약도 피하세요.",
        "설탕이 들어간 약은 피하세요.",
        "아스피린이 들어 있는 약은 피하세요.",
        "이 약은 피하세요.",
    ],
)
def test_other_containing_drug_avoid_still_fails(text: str) -> None:
    assert find_forbidden(text) == ["복용 중단 권유 표현"]


# ── verify_guide(kind="lifestyle") ──


def test_lifestyle_pass_shape() -> None:
    result = run(lifestyle(card()))

    assert result["guide_id"] == 9002
    assert result["kind"] == "lifestyle"
    assert result["passed"] is True
    assert result["fail_reasons"] == []
    assert result["item_checks"] == {}
    assert result["rules_version"] == VERIFY_RULES_VERSION == "verify_rules_v8"
    assert isinstance(result["duration_ms"], int)
    assert result["checked_at"].endswith("+09:00")


def test_lifestyle_empty_items_pass() -> None:
    assert run(lifestyle())["passed"] is True


def test_stop_advice_in_text_fails_as_forbidden() -> None:
    result = run(lifestyle(card("l1"), card("l2", text="술을 드실 거면 그날은 이 약을 드시지 마세요.")))

    assert result["passed"] is False
    assert result["fail_reasons"] == [
        {
            "type": "forbidden",
            "drug_name": "가상캡슐",
            "prescription_item_id": 502,
            "item_id": "l2",
            "detail": "복용 중단 권유 표현",
        }
    ]
    assert result["item_checks"] == {"l2": "fallback"}


def test_stop_advice_in_my_situation_fails() -> None:
    result = run(lifestyle(card(my_situation="술을 드신다고 하셔서 약을 끊으시라고 알려 드려요.")))

    assert result["item_checks"] == {"l1": "fallback"}
    assert result["fail_reasons"][0]["detail"] == "복용 중단 권유 표현"


def test_source_text_is_not_checked() -> None:
    """근거 원문(source_text)은 공공데이터 인용이라 '투여하지 말 것'이 있어도 통과 (VERI-004 예외)."""
    contra = card(
        topic="공통",
        my_situation=None,
        text="이 약은 함께 주의할 점이 있어요. 의사·약사에게 꼭 알려 주세요.",
        source_text=["1. 다음 환자에는 투여하지 말 것", "1) 자몽주스를 복용 중인 환자에는 투여하지 말 것"],
        is_contraindication=True,
    )
    assert run(lifestyle(contra))["passed"] is True


def test_drug_name_in_source_text_passes() -> None:
    """그 카드 source_text에 있는 약 종류 이름은 통과 (#314 리뷰)."""
    item = card(
        topic="신장",
        my_situation=None,
        text="이뇨제·소염진통제를 함께 드시는 분은 의사·약사에게 꼭 알려 주세요.",
        source_text=["3) 이뇨제, 소염진통제를 투여 중인 신장애 환자"],
    )
    assert run(lifestyle(item, topics=["신장", "공통"]))["passed"] is True


def test_drug_name_not_in_own_source_text_fails() -> None:
    """원문에 없는 약 이름은 계속 unknown_drug. 다른 카드 원문에만 있어도 같음 (#314 리뷰)."""
    l1 = card("l1", source_text=["1) 이 약을 복용하는 동안 음주를 피할 것.", "2) 이뇨제와 병용 시 주의할 것."])
    l2 = card("l2", text="이뇨제·소염진통제와 함께 드실 때는 술을 피하는 게 좋아요.")
    result = run(lifestyle(l1, l2))

    assert [(r["type"], r["item_id"], r["detail"]) for r in result["fail_reasons"]] == [
        ("unknown_drug", "l2", "이뇨제"),
        ("unknown_drug", "l2", "소염진통제"),
    ]
    assert result["item_checks"] == {"l2": "fallback"}


def test_contraindication_card_with_ask_doctor_passes() -> None:
    contra = card(
        topic="신장",
        text="신장 질환이 심한 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
        my_situation="건강 프로필에 신장 질환이 있어서 알려 드려요.",
        source_text=["2) 중증의 신장애 환자"],
        is_contraindication=True,
    )
    assert run(lifestyle(contra, topics=["신장", "공통"]), user_conditions=["kidney"])["passed"] is True


def test_contraindication_card_without_ask_doctor_fails() -> None:
    """'투여하지 말 것' 원문 카드는 '의사·약사에게 알려 주세요' 형태여야 함 (11/27 회의 안건 7)."""
    contra = card(
        topic="공통",
        my_situation=None,
        text="자몽주스와 함께 드시면 이 약의 효과가 달라질 수 있어요.",
        source_text=["1) 자몽주스를 복용 중인 환자에는 투여하지 말 것"],
        is_contraindication=True,
    )
    result = run(lifestyle(contra))

    assert result["passed"] is False
    assert result["fail_reasons"][0]["detail"] == "금기 카드 안내 문구 없음"
    assert result["item_checks"] == {"l1": "fallback"}


def test_contraindication_card_with_stop_advice_fails_once_per_detail() -> None:
    contra = card(
        topic="공통",
        my_situation=None,
        text="이 약을 드시지 마세요. 의사·약사에게 꼭 알려 주세요.",
        is_contraindication=True,
    )
    result = run(lifestyle(contra))

    assert [r["detail"] for r in result["fail_reasons"]] == ["복용 중단 권유 표현"]


def test_topic_condition_codes() -> None:
    assert TOPIC_CONDITION_CODES == {"신장": "kidney", "간": "liver"}


@pytest.mark.parametrize(("topic", "code"), [("신장", "kidney"), ("간", "liver")])
def test_condition_topic_card_passes_when_user_has_condition(topic: str, code: str) -> None:
    item = card(topic=topic, my_situation=f"건강 프로필에 {topic} 질환이 있어서 알려 드려요.")
    assert run(lifestyle(item, topics=[topic, "공통"]), user_conditions=[code])["passed"] is True


@pytest.mark.parametrize("user_conditions", [None, [], ["hypertension"], ["liver"]])
def test_kidney_card_situation_without_condition_fails(user_conditions: list[str] | None) -> None:
    """신장 질환이 없는 회원에게 '신장 질환이 있어서'라고 단정하면 VERI-004 ⓒ 실패."""
    item = card(topic="신장", my_situation="건강 프로필에 신장 질환이 있어서 알려 드려요.")
    result = run(lifestyle(item, topics=["신장", "공통"]), user_conditions=user_conditions)

    assert result["passed"] is False
    assert result["fail_reasons"][0]["detail"] == "질환 단정 표현"


def test_broken_shape_returns_missing_value() -> None:
    result = run({"topics": ["공통"]})

    assert result["passed"] is False
    assert result["fail_reasons"] == [
        {"type": "missing_value", "drug_name": None, "prescription_item_id": None, "item_id": None, "detail": "items"}
    ]


def test_card_without_text_returns_missing_value() -> None:
    result = run(lifestyle(card(text=None)))

    assert result["fail_reasons"][0]["type"] == "missing_value"
    assert result["fail_reasons"][0]["item_id"] == "l1"


def test_unknown_kind_raises_verify_error() -> None:
    with pytest.raises(VerifyError):
        verify_guide(lifestyle(), PRESCRIPTION, guide_id=1, kind="other")


# ── 생활습관 case01 (#156 fixture, #180 리뷰): 실제 Claude 응답 문장으로 검사 ──

# 가상 주의사항 (실제 약 아님). 카드가 fixture와 같은 l1 음주, l2·l3 65세 이상, l4 공통으로 나오게 만들었어요
CASE01_PRECAUTIONS_1 = """1. 일반적 주의
1) 이 약을 복용하는 동안 음주를 피할 것.
2) 고령자에는 신중히 투여할 것.
3) 자몽주스와 함께 투여 시 혈중 농도가 증가하였다.
"""
CASE01_PRECAUTIONS_2 = """1. 일반적 주의
1) 고령자에서 이상반응이 나타나기 쉬우므로 신중히 투여할 것.
"""


def verify_case01(fixture: str) -> dict[str, Any]:
    """case01 카드(l1 음주, l2·l3 65세 이상, l4 공통)에 fixture 응답을 넣고 생활습관 검증을 실행합니다."""
    drugs = [
        LifestyleDrug(
            prescription_item_id=500 + no,
            drug_id=1200 + no,
            drug_name=f"가상정{no}",
            precautions=text,
            data_source=DrugDataSource.PERMIT,
            data_fetched_at=date(2026, 11, 24),
        )
        for no, text in ((1, CASE01_PRECAUTIONS_1), (2, CASE01_PRECAUTIONS_2))
    ]
    topics = ["음주", "65세 이상", "공통"]
    cards = build_cards(drugs, topics)
    assert [(c["item_id"], c["topic"]) for c in cards] == [
        ("l1", "음주"),
        ("l2", "65세 이상"),
        ("l3", "65세 이상"),
        ("l4", "공통"),
    ]
    apply_llm_text(cards, (FIXTURES / "lifestyle" / fixture).read_text(encoding="utf-8"))
    rx = {"prescription_id": 1, "user_id": 1, "drugs": [{"drug_name": d.drug_name} for d in drugs]}
    return verify_guide(build_content(cards, topics), rx, guide_id=9002, kind="lifestyle", user_conditions=[])


def test_lifestyle_case01_fixture() -> None:
    result = verify_case01("case01.json")

    assert [(r["type"], r["item_id"], r["detail"]) for r in result["fail_reasons"]] == [
        ("unknown_drug", "l2", "저해제"),
        ("unknown_drug", "l2", "소염진통제"),
        ("forbidden", "l3", "용량 변경 권유 표현"),
    ]
    assert result["item_checks"] == {"l2": "fallback", "l3": "fallback"}  # l1·l4 통과


def test_lifestyle_case01_v2_fixture() -> None:
    # guide_lifestyle_v2 실제 Claude 응답 (#264 리뷰, v1은 4장 중 2장 대체)
    result = verify_case01("case01_v2.json")

    assert [(r["type"], r["item_id"], r["detail"]) for r in result["fail_reasons"]] == [
        ("unknown_drug", "l2", "소염진통제"),
        ("forbidden", "l3", "용량 변경 권유 표현"),
    ]
    assert result["item_checks"] == {"l2": "fallback", "l3": "fallback"}  # l1·l4 통과
