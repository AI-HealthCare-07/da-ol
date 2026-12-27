"""챗봇 추천 질문(API 명세서 7-4, `REQ-CHAT-001`)을 생성합니다.

- `get_suggestions(user_id)`: 복용 중인 약 이름을 틀 문장에 넣은 질문 2개와 공통 질문 1개를 반환합니다.
- 복용 중인 약은 챗봇 답변(7-6)과 같은 함수로 조회하며, LLM은 호출하지 않습니다.
- 질문에 넣을 약이 없으면 기본 질문 3개를 반환합니다.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.core import config
from app.services.chat_service import CurrentDrug, chat_day, load_current_drugs
from app.services.text_rules import has_non_oral_hint_word

# 약 이름을 넣는 틀 문장. 약 이름 뒤에 조사 미사용(받침에 따라 은/는이 달라짐)
DRUG_QUESTIONS = ("{name} 먹고 술 마셔도 되나요?", "{name} 식전에 먹어도 되나요?")
COMMON_QUESTION = "함께 피해야 할 음식이 있나요?"
# 질문에 넣을 약이 없는 회원의 기본 질문. 생활 지침 자료(RAG)에 내용이 있는 주제만 사용
DEFAULT_QUESTIONS = (
    "걷기 운동은 하루에 얼마나 하면 좋나요?",
    "짜게 먹는 습관은 어떻게 줄이나요?",
    "혈압 관리에 좋은 생활 습관이 있나요?",
)


async def get_suggestions(user_id: int) -> dict[str, Any]:
    """7-4 추천 질문 3개를 반환합니다."""
    today, day = await chat_day(user_id, datetime.now(config.TIMEZONE))
    names = question_names(await load_current_drugs(user_id, today, day))
    if not names:
        return {"questions": [{"text": text, "drug_name": None} for text in DEFAULT_QUESTIONS]}
    # 약이 1개면 두 질문 모두 같은 약 사용
    pairs = zip(DRUG_QUESTIONS, (names[0], names[-1]), strict=True)
    questions: list[dict[str, Any]] = [{"text": text.format(name=name), "drug_name": name} for text, name in pairs]
    return {"questions": [*questions, {"text": COMMON_QUESTION, "drug_name": None}]}


def question_names(drugs: list[CurrentDrug]) -> list[str]:
    """추천 질문에 넣을 약 이름을 최대 2개 반환합니다. 괄호 속 성분명은 제외하고, 같은 이름은 한 번만 사용합니다.

    공공데이터와 연결되지 않은 약(답변 근거 없음)과 먹는 약인지 분명하지 않은 약("먹고"와 맞지 않음)은 제외합니다.
    먹는 약 기준은 가이드의 "드세요" 기준과 같습니다(`is_oral`이 True이고 이름에 크림·점안액 같은 말이 없음).
    """
    names = [
        re.split(r"[(\[]", d.name)[0].strip()
        for d in drugs
        if d.drug and d.drug.is_oral is True and not has_non_oral_hint_word(d.name)
    ]
    return list(dict.fromkeys(name for name in names if name))[: len(DRUG_QUESTIONS)]
