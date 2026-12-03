"""생활습관 가이드 만들기 (API 명세서 7-1 lifestyle, 7-7 처리 순서 3~4, 이슈 #71). 담당: AI B 유정

- build_cards(drugs, topics): 약마다 줄을 골라 (약, 주제) 카드로 묶고 코드 칸을 채웁니다. LLM 칸(text·my_situation)은 비워 둡니다.
- LifestyleWriter.write(cards, topics): 카드를 프롬프트 guide_lifestyle_v1과 함께 보내 text·my_situation을 받습니다.
- apply_llm_text(cards, llm_text): LLM 응답(JSON 글자)을 카드에 붙입니다. 모양이 틀리면 LifestyleFormatError.
- build_content(cards, topics): 7-1 lifestyle.content 모양으로 만듭니다.

검증(verify_guide, 채민님)과 guides 행 저장은 run_guide_generation()에서 합니다(12/04).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.llm.client import LlmClient
from app.core.llm.prompts import GUIDE_LIFESTYLE_V1
from app.models.enums import DrugDataSource, LlmPurpose
from app.services.lifestyle_rules import LIFESTYLE_RULES_VERSION, select_lifestyle_lines

LIFESTYLE_MAX_TOKENS = 4096

# 출처 이름 앞부분 (명세 7-1 예시 "의약품 제품 허가정보: 가상캡슐")
SOURCE_LABELS = {
    DrugDataSource.EASY_DRUG: "의약품개요정보(e약은요)",
    DrugDataSource.PERMIT: "의약품 제품 허가정보",
}

# 금기 줄: 허가정보 '투여하지 말 것' 문단이거나, e약은요 "복용하지·먹지 마십시오" 같은 문장 (명세 7-1 is_contraindication)
CONTRA_SECTION = re.compile(r"투여하지\s?말")
CONTRA_TEXT = re.compile(r"(복용하|투여하|사용하|먹)지\s?(마|말)")

# LLM에 알려 줄 회원 상황. 약 용량·횟수 숫자는 넣지 않습니다(검사에서 '회' 같은 단위의 앞 숫자를 제외시킴).
TOPIC_SITUATIONS = {
    "음주": "술을 마신다고 입력함",
    "흡연": "담배를 피운다고 입력함",
    "임신·수유": "임신 중이거나 수유 중이라고 입력함",
    "신장": "건강 프로필에 신장 질환이 있음",
    "간": "건강 프로필에 간 질환이 있음",
    "65세 이상": "만 65세 이상",
}


@dataclass(frozen=True)
class LifestyleDrug:
    """처방 약 하나와 그 약의 주의사항. 공공데이터와 일치하지 않은 약(drug_id 없음)은 넘기지 않습니다."""

    prescription_item_id: int
    drug_id: int
    drug_name: str
    precautions: str | None
    data_source: DrugDataSource
    data_fetched_at: date


class LifestyleFormatError(Exception):
    """LLM 응답이 카드와 맞지 않음(JSON이 아님, 카드가 빠짐, 없는 item_id). 부르는 쪽이 failed로 처리합니다."""


def build_cards(drugs: list[LifestyleDrug], topics: list[str]) -> list[dict[str, Any]]:
    """카드 하나 = 약 하나 × 주제 하나. 순서는 주제 순서 → 금기 카드 먼저 → 처방 약 순서."""
    grouped: dict[tuple[int, str], dict[str, Any]] = {}
    for drug_index, drug in enumerate(drugs):
        for line in select_lifestyle_lines(drug.precautions, topics):
            topic = next(t for t in topics if t in line.topics)  # 여러 주제에 걸리면 앞 주제 카드에만
            card = grouped.setdefault(
                (drug_index, topic),
                {
                    "item_id": None,  # 정렬 후 l1, l2 …로 채움
                    "topic": topic,
                    "prescription_item_id": drug.prescription_item_id,
                    "drug_id": drug.drug_id,
                    "drug_name": drug.drug_name,
                    "text": None,
                    "my_situation": None,
                    "source_text": [],
                    "is_contraindication": False,
                    "sources": [
                        {"drug_id": drug.drug_id, "name": f"{SOURCE_LABELS[drug.data_source]}: {drug.drug_name}"}
                    ],
                    "check": None,
                    "_order": drug_index,
                    "_fetched": drug.data_fetched_at.isoformat(),
                },
            )
            card["source_text"].append(line.text)
            if CONTRA_SECTION.search(line.section or "") or CONTRA_TEXT.search(line.text):
                card["is_contraindication"] = True

    cards = sorted(
        grouped.values(), key=lambda c: (topics.index(c["topic"]), not c["is_contraindication"], c["_order"])
    )
    for no, card in enumerate(cards, start=1):
        card["item_id"] = f"l{no}"
    return cards


def build_user_content(cards: list[dict[str, Any]], topics: list[str]) -> str:
    situations = [f"- {t}: {TOPIC_SITUATIONS[t]}" for t in topics if t in TOPIC_SITUATIONS]
    card_list = [
        {
            "item_id": c["item_id"],
            "topic": c["topic"],
            "drug_name": c["drug_name"],
            "is_contraindication": c["is_contraindication"],
            "source_text": c["source_text"],
        }
        for c in cards
    ]
    return "\n".join(
        [
            "회원 상황",
            *(situations or ["없음"]),
            "",
            f"카드 목록 ({len(cards)}개)",
            json.dumps(card_list, ensure_ascii=False, indent=1),
        ]
    )


def lifestyle_schema() -> dict:
    """structured outputs 모양: {"items": [{"item_id", "text", "my_situation"}]}"""
    item = {
        "type": "object",
        "properties": {
            "item_id": {"type": "string"},
            "text": {"type": "string"},
            "my_situation": {"type": ["string", "null"]},
        },
        "required": ["item_id", "text", "my_situation"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"items": {"type": "array", "items": item}},
        "required": ["items"],
        "additionalProperties": False,
    }


def apply_llm_text(cards: list[dict[str, Any]], llm_text: str) -> None:
    """LLM이 쓴 text·my_situation을 카드에 붙입니다. 공통 카드의 my_situation은 LLM 값과 상관없이 None."""
    try:
        rows = json.loads(llm_text)["items"]
        written = {row["item_id"]: row for row in rows}
    except (ValueError, KeyError, TypeError) as e:
        raise LifestyleFormatError(type(e).__name__) from None
    if len(rows) != len(cards) or set(written) != {c["item_id"] for c in cards}:
        raise LifestyleFormatError("item_id mismatch")
    for card in cards:
        row = written[card["item_id"]]
        card["text"] = row["text"]
        card["my_situation"] = None if card["topic"] == "공통" else row["my_situation"]


def build_content(cards: list[dict[str, Any]], topics: list[str]) -> dict[str, Any]:
    """7-1 lifestyle.content. 화면 하단 sources는 카드 출처에서 겹치는 약을 뺀 목록입니다."""
    sources: dict[int, dict[str, Any]] = {}
    for card in cards:
        sources.setdefault(card["drug_id"], {**card["sources"][0], "data_fetched_at": card["_fetched"]})
    return {
        "rules_version": LIFESTYLE_RULES_VERSION,
        "topics": topics,
        "items": [{k: v for k, v in c.items() if not k.startswith("_")} for c in cards],
        "sources": list(sources.values()),
    }


class LifestyleWriter:
    def __init__(self, client: LlmClient):
        self._client = client

    async def write(self, cards: list[dict[str, Any]], topics: list[str], *, user_id: int | None) -> str:
        return await self._client.complete(
            purpose=LlmPurpose.GUIDE,
            prompt=GUIDE_LIFESTYLE_V1,
            user_content=build_user_content(cards, topics),
            user_id=user_id,
            max_tokens=LIFESTYLE_MAX_TOKENS,
            json_schema=lifestyle_schema(),
        )
