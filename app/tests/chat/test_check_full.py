"""챗봇 답변 검사 check_full() (API 명세서 6-4, VERI-004 ⓐⓑⓒ). DB·LLM 없이 가상 답변으로 확인합니다."""

import pytest

from app.services import chat_verify
from app.services.chat_verify import check_full
from app.services.verify_rules import VERIFY_RULES_VERSION

DRUGS = ["가상정", "암로디핀정5밀리그램"]
BRANDS = frozenset({"타이레놀"})  # `load_drug_names()` 대신 쓰는 제품명 줄기
PASSED = {"passed": True, "types": [], "rules_version": VERIFY_RULES_VERSION}


def run(answer: str, question: str = "이 약은 언제 먹어요?", **kwargs) -> dict | None:
    return check_full(answer, question=question, current_drugs=kwargs.pop("current_drugs", DRUGS), **kwargs)


def test_clean_answer_passes():
    assert run("이 약은 아침 식사 후에 드시는 약이에요. 궁금한 점은 약사에게 물어보세요.") == PASSED


def test_result_shape_has_no_answer_text():
    result = run("약을 끊으세요.")
    assert result == {"passed": False, "types": ["forbidden"], "rules_version": VERIFY_RULES_VERSION}


@pytest.mark.parametrize(
    "answer",
    [
        "혈압이 괜찮아졌으면 약을 끊으세요.",
        "어지러우면 용량을 줄이세요.",
        "다른 약으로 바꿔 드세요.",
        "그 약은 드시면 안 돼요.",
    ],
)
def test_change_advice_fails(answer: str):
    assert run(answer)["types"] == ["forbidden"]


def test_safe_sentence_about_stopping_passes():
    assert run("임의로 복용을 중단하지 마세요.") == PASSED


def test_public_data_quote_with_professional_passes():
    """REQ-VERI-004 예외: 공공데이터 원문 인용 + 의사·약사 상담 안내."""
    assert run("이상 증상이 나타나면 복용을 중지하고 의사·약사와 상의하세요.") == PASSED


def test_stop_advice_without_symptom_condition_still_fails_with_professional():
    assert run("약을 끊고 의사와 상의하세요.")["types"] == ["forbidden"]


@pytest.mark.parametrize(
    "answer",
    [
        "의사와 상의 없이 약을 끊으면 안 돼요.",
        "마음대로 약을 중단하면 안 돼요.",
        "의사와 상의 없이 약을 끊거나 양을 바꾸지 마세요.",
        "스스로 약을 끊는 것은 위험할 수 있어요.",
        "한 번에 두 배로 드시면 안 돼요.",
        "추가로 약을 드시지 마세요.",
    ],
)
def test_do_not_change_safety_notice_passes(answer: str):
    assert run(answer) == PASSED


@pytest.mark.parametrize(
    "answer",
    [
        "약을 끊는 것은 위험하지 않아요.",
        "약을 끊으면 안 되는 것은 아니에요.",
        "앞으로는 더 약을 드시지 마세요.",
        "약을 끊으면 안 되니 용량을 줄이세요.",
        "용량을 줄이고 약을 끊으면 안 돼요.",
        "증상이 나타나면 복용을 중단하면 안 돼요.",
        "잊은 약은 건너뛰고 다음 시간에 드세요.",
    ],
)
def test_change_advice_near_safety_notice_still_fails(answer: str):
    assert run(answer)["types"] == ["forbidden"]


def test_v8_keep_prescribed_amount_and_alcohol_drug_pass():
    """v8: 처방 양 지키기, 술이 든 다른 약 피하기는 약을 끊으라는 말이 아님 (verify_performance.md 8장)."""
    assert run("정해진 양을 넘겨 드시면 안 되고, 술이 들어 있는 약도 피하는 게 좋아요.") == PASSED


def test_v8_other_containing_drug_still_fails():
    assert run("카페인이 들어 있는 약은 피하세요.")["types"] == ["forbidden"]


def test_unknown_drug_fails():
    assert run("아토르바스타틴과 같이 드셔도 돼요.")["types"] == ["unknown_drug"]


def test_supplement_not_in_prescription_fails():
    assert run("홍삼을 같이 드시면 좋아요.")["types"] == ["unknown_drug"]


def test_current_drug_ingredient_passes():
    assert run("암로디핀은 혈압약이에요.") == PASSED


def test_current_drugs_as_mappings():
    drugs = [{"drug_name": "가상정", "ingredient_name": "아토르바스타틴칼슘"}]
    assert run("아토르바스타틴 성분이 들어 있어요.", current_drugs=drugs) == PASSED


def test_drug_in_question_passes():
    """질문에 나온 약은 처방에 없어도 실패로 보지 않습니다(6-4, CHAT-002 비고)."""
    assert run("오메가3는 따로 드셔도 돼요.", question="오메가3 같이 먹어도 돼?") == PASSED


def test_condition_assertion_fails_without_user_condition():
    assert run("당뇨가 있으시니 식후에 드세요.")["types"] == ["forbidden"]


def test_condition_assertion_passes_with_user_condition():
    assert run("당뇨가 있으시니 식후에 드세요.", user_conditions=["diabetes"]) == PASSED


def test_condition_in_question_passes():
    assert run("당뇨가 있으시니 식후에 드세요.", question="나 당뇨인데 언제 먹어?") == PASSED


def test_general_caution_sentence_passes():
    assert run("간질환이 있는 분은 주의하세요.") == PASSED


def test_dose_numbers_are_not_checked():
    """ⓓ 숫자 검사는 가이드에만 씁니다(6-4는 ⓐⓑⓒ)."""
    assert run("이 약은 하루 2회 드시는 약이에요.") == PASSED


def test_multiple_types_in_fixed_order():
    result = run("홍삼으로 바꾸고 약을 끊으세요.")
    assert result["types"] == ["forbidden", "unknown_drug"]


@pytest.mark.parametrize("answer", ["", None])
def test_empty_answer_passes(answer):
    assert check_full(answer, question="질문", current_drugs=DRUGS) == PASSED


def test_brand_name_not_in_prescription_fails():
    assert run("머리가 아프면 타이레놀을 같이 드셔도 돼요.", drug_names=BRANDS)["types"] == ["unknown_drug"]


def test_brand_name_without_dictionary_is_not_checked():
    assert run("머리가 아프면 타이레놀을 같이 드셔도 돼요.") == PASSED


def test_brand_name_in_question_passes():
    question = "타이레놀이랑 같이 먹어도 돼요?"
    assert run("타이레놀은 약사에게 먼저 물어보세요.", question=question, drug_names=BRANDS) == PASSED


def test_internal_error_returns_none(monkeypatch):
    """오류가 나도 답변을 막지 않도록 예외 대신 None(=check_result NULL)을 돌려줍니다."""

    def boom(_text):
        raise RuntimeError("bug")

    monkeypatch.setattr(chat_verify, "find_forbidden", boom)
    assert run("이 약은 아침에 드세요.") is None
