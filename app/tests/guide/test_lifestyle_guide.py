"""생활습관 가이드 만들기 (app/services/lifestyle_guide.py). DB·LLM 없이 가상 주의사항과 가짜 응답으로 확인합니다."""

import json
from datetime import date

import pytest

from app.models.enums import DrugDataSource
from app.services.lifestyle_guide import (
    LifestyleDrug,
    LifestyleFormatError,
    apply_lifestyle_fallbacks,
    apply_llm_text,
    build_cards,
    build_content,
    build_user_content,
)

# 허가정보 모양을 흉내 낸 가상 주의사항 (실제 약 아님)
PERMIT_TEXT = """1. 다음 환자에는 투여하지 말 것.
1) 중증의 신장애 환자
2. 일반적 주의
1) 이 약을 복용하는 동안 음주를 피할 것.
2) 자몽주스와 함께 투여 시 혈중 농도가 증가하였다.
"""

# e약은요 모양 (문단 제목 없음)
EASY_TEXT = "매일 세 잔 이상 정기적으로 술을 마시는 사람은 의사 또는 약사와 상의하십시오."


def drug(no, text, source=DrugDataSource.PERMIT):
    return LifestyleDrug(
        prescription_item_id=500 + no,
        drug_id=1200 + no,
        drug_name=f"가상정{no}",
        precautions=text,
        data_source=source,
        data_fetched_at=date(2026, 11, 24),
    )


TOPICS = ["음주", "신장", "공통"]


def test_cards_grouped_by_drug_and_topic_in_topic_order():
    cards = build_cards([drug(1, PERMIT_TEXT), drug(2, EASY_TEXT, DrugDataSource.EASY_DRUG)], TOPICS)
    assert [(c["item_id"], c["topic"], c["drug_name"]) for c in cards] == [
        ("l1", "음주", "가상정1"),
        ("l2", "음주", "가상정2"),
        ("l3", "신장", "가상정1"),
        ("l4", "공통", "가상정1"),
    ]
    assert cards[1]["sources"] == [{"drug_id": 1202, "name": "의약품개요정보(e약은요): 가상정2"}]


def test_contraindication_from_section_title():
    # '투여하지 말 것' 문단에 속한 항목은 금기 카드가 됨
    cards = build_cards([drug(1, PERMIT_TEXT)], TOPICS)
    assert {c["topic"]: c["is_contraindication"] for c in cards} == {"음주": False, "신장": True, "공통": False}
    assert cards[1]["source_text"] == ["1) 중증의 신장애 환자"]


def test_contraindication_card_comes_first_in_same_topic():
    # 같은 주제 안에서는 금기 카드를 처방 약 순서보다 먼저 노출
    easy_contra = "임부는 이 약을 복용하지 마십시오."
    plain = "1. 일반적 주의\n1) 임부에 대한 안전성은 확립되지 않았다."
    cards = build_cards([drug(1, plain), drug(2, easy_contra, DrugDataSource.EASY_DRUG)], ["임신·수유", "공통"])
    assert [(c["drug_name"], c["is_contraindication"]) for c in cards] == [("가상정2", True), ("가상정1", False)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("임부는 이 약을 복용하지 마십시오.", True),
        ("임부는 이 약을 먹지 마십시오.", True),
        ("임부는 이 약을 먹은 후 운전하지 마십시오.", False),
    ],
)
def test_contraindication_from_easy_drug_sentence(text, expected):
    # e약은요는 문단 제목이 없어서 문장으로 금기 판단
    cards = build_cards([drug(1, text, DrugDataSource.EASY_DRUG)], ["임신·수유", "공통"])
    assert cards[0]["is_contraindication"] is expected


def test_no_lines_no_cards():
    assert build_cards([drug(1, "1. 일반적 주의\n1) 정해진 용법을 지킬 것.")], TOPICS) == []


def test_user_content_has_situations_without_numbers():
    # 공통 항목은 회원이 입력하지 않은 상황으로 '회원 상황' 목록에 미포함
    cards = build_cards([drug(1, PERMIT_TEXT)], TOPICS)
    content = build_user_content(cards, TOPICS)
    assert "- 음주: 술을 마신다고 입력함" in content
    assert "- 공통" not in content
    assert 'item_id": "l1"' in content


def test_apply_llm_text_and_content():
    cards = build_cards([drug(1, PERMIT_TEXT)], TOPICS)
    llm = {
        "items": [
            {
                "item_id": "l1",
                "text": "이 약을 드시는 동안에는 술을 피하는 게 좋아요.",
                "my_situation": "술을 드신다고 입력하셔서 알려 드려요.",
            },
            {
                "item_id": "l2",
                "text": "신장 질환이 심한 분은 의사·약사에게 꼭 알려 주세요.",
                "my_situation": "신장 질환이 있다고 입력하셔서 알려 드려요.",
            },
            {"item_id": "l3", "text": "자몽주스와 함께 드시지 않는 게 좋아요.", "my_situation": "LLM이 잘못 쓴 값"},
        ]
    }
    apply_llm_text(cards, json.dumps(llm, ensure_ascii=False))
    content = build_content(cards, TOPICS)
    assert content["rules_version"] == "lifestyle_rules_v1"
    # 모든 회원 공통 출력 항목은 my_situation을 None 처리(LLM 기재 실수 방지)
    assert content["items"][2]["my_situation"] is None
    assert not any(k.startswith("_") for k in content["items"][0])
    assert content["sources"] == [
        {"drug_id": 1201, "name": "의약품 제품 허가정보: 가상정1", "data_fetched_at": "2026-11-24"}
    ]


@pytest.mark.parametrize(
    "llm_text",
    [
        "JSON이 아님",
        # LLM이 특정 카드(l2) 누락
        json.dumps({"items": [{"item_id": "l1", "text": "-", "my_situation": None}]}),
        # LLM이 없는 카드(l9) 임의 생성
        json.dumps({"items": [{"item_id": "l9", "text": "-", "my_situation": None}]}),
        # LLM이 문장을 비워 둠 (verify_guide()가 나머지 카드를 검사하지 않는 경우 방지)
        json.dumps(
            {
                "items": [
                    {"item_id": "l1", "text": " ", "my_situation": None},
                    {"item_id": "l2", "text": "-", "my_situation": None},
                ]
            }
        ),
        # LLM이 같은 카드(l1)를 두 번 작성
        json.dumps(
            {
                "items": [
                    {"item_id": "l1", "text": "-", "my_situation": None},
                    {"item_id": "l1", "text": "-", "my_situation": None},
                    {"item_id": "l2", "text": "-", "my_situation": None},
                ]
            }
        ),
    ],
)
def test_apply_llm_text_rejects_wrong_shape(llm_text):
    cards = build_cards([drug(1, PERMIT_TEXT)], ["음주", "공통"])
    with pytest.raises(LifestyleFormatError):
        apply_llm_text(cards, llm_text)


def test_lifestyle_fallbacks_follow_table():
    # 필터링 카드 처리(명세 `7-1` 비고 표): 일반 카드 제외, 금기 카드 고정 문구 적용, 잔여 카드의 약물명만 출처에 표기
    contra = "1. 다음 환자에는 투여하지 말 것.\n1) 중증의 신장애 환자\n2) 자몽주스를 마시는 환자"
    cards = build_cards([drug(1, contra), drug(2, EASY_TEXT, DrugDataSource.EASY_DRUG)], TOPICS)
    for card in cards:
        card["text"], card["my_situation"] = "LLM 문장", "LLM 상황"
    content = build_content(cards, TOPICS)

    result = apply_lifestyle_fallbacks(content, {"l1": "fallback", "l2": "fallback", "l3": "fallback"})

    assert [(i["item_id"], i["text"], i["my_situation"], i["check"]) for i in result["items"]] == [
        ("l2", "이 약은 신장 관련 주의가 필요해요. 의사·약사에게 꼭 알려 주세요", None, "fallback"),
        ("l3", "이 약은 함께 주의할 점이 있어요. 의사·약사에게 꼭 알려 주세요", None, "fallback"),
    ]
    assert [source["drug_id"] for source in result["sources"]] == [1201]


def test_lifestyle_fallbacks_can_empty_items():
    cards = build_cards([drug(2, EASY_TEXT, DrugDataSource.EASY_DRUG)], TOPICS)

    result = apply_lifestyle_fallbacks(build_content(cards, TOPICS), {"l1": "fallback"})

    assert (result["items"], result["sources"]) == ([], [])
