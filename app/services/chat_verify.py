"""챗봇 답변 검사 check_full() (API 명세서 6-4, VERI-004). 담당: AI A 채민

7-6 챗봇 처리 순서 ⑥(LLM 답변이 끝난 뒤)에서 부릅니다. LLM·DB를 부르지 않습니다.
- ⓐ 복용 중단·용량 변경·약 대체 권유 → forbidden
- ⓑ 복용 중인 약·질문에 나온 약이 아닌 약·계열·건강기능식품 이름 → unknown_drug
- ⓒ user_conditions·질문에 없는 질환을 회원이 가진 것처럼 단정 → forbidden
- ⓓ 용량·횟수 숫자는 가이드(verify_guide)에만 씁니다.

예외 (REQ-VERI-004)
- 질문에서 회원이 직접 말한 약·질환은 걸리지 않습니다(7-6은 최근 대화의 회원 질문 포함, 앞 답변 제외).
- "이상 증상이 나타나면 복용을 중지하고 의사·약사와 상의하세요"처럼 증상 조건 + 의사·약사 상담이 같은 문장에 있는
  공공데이터 인용 문장은 ⓐ에 걸리지 않습니다.
- 응급 안내 고정 문구는 답변과 따로 보내므로(7-6 emergency 이벤트) 이 함수에 넘기지 않습니다.

결과는 chat_messages.check_result에 그대로 저장합니다. 걸리면 7-6이 correction 이벤트로 정정 안내를 보냅니다(2차 VERI-007).
오류가 나면 예외 대신 None(= check_result NULL)을 돌려줘서 답변을 막지 않습니다.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from app.services.text_rules import normalize_drug_name
from app.services.verify_rules import (
    CONDITION_WORDS,
    VERIFY_RULES_VERSION,
    allowed_drug_names,
    find_condition_assertions,
    find_forbidden,
    find_unknown_drugs,
    has_ask_professional,
)

logger = logging.getLogger(__name__)

_SENTENCE_END = re.compile(r"(?<=[.!?。])\s+|\n+")
# 공공데이터 인용 문장의 증상 조건: "이상 증상이 나타나면", "부작용이 생기면", "이상반응이 있으면"
_SYMPTOM_CONDITION = re.compile(r"(?:증상|이상|부작용|반응)[^.!?\n]{0,10}?(?:나타나|생기|있으|느껴지|발생하)면")
_CONDITION_MENTION = {code: re.compile(words) for code, words in CONDITION_WORDS.items()}


def check_full(
    answer: str | None,
    *,
    question: str | None,
    current_drugs: Iterable[str | Mapping[str, Any]],
    user_conditions: Iterable[str] | None = None,
    drug_names: Collection[str] | None = None,
) -> dict[str, Any] | None:
    """챗봇 답변 전체를 VERI-004 ⓐⓑⓒ로 검사합니다.

    question은 mask_text()를 거친 질문(7-6은 최근 대화의 회원 질문 포함), current_drugs는 복용 중인 약 이름(또는 drug_name·ingredient_name을 가진 dict).
    drug_names는 load_drug_names()의 제품명 줄기(ⓑ 상표명, VERI-007). 없으면 상표명은 검사하지 않습니다.
    통과 {"passed": True, "types": [], ...}, 걸림 {"passed": False, "types": ["forbidden", "unknown_drug"], ...}.
    """
    started = time.perf_counter()
    try:
        types = _check(answer or "", question or "", current_drugs, user_conditions, drug_names)
    except Exception as e:  # 규칙 코드 오류. 답변·질문 문장이 로그에 남지 않게 종류만 남깁니다.
        logger.warning("check_full error=%s", type(e).__name__)
        return None

    result = {"passed": not types, "types": types, "rules_version": VERIFY_RULES_VERSION}
    logger.info(
        "check_full passed=%s types=%s duration_ms=%s",
        result["passed"],
        types,
        round((time.perf_counter() - started) * 1000),
    )
    return result


def _check(
    answer: str,
    question: str,
    current_drugs: Iterable[str | Mapping[str, Any]],
    user_conditions: Iterable[str] | None,
    drug_names: Collection[str] | None,
) -> list[str]:
    found: set[str] = set()

    # ⓐ 문장마다 보고, 공공데이터 인용 문장(증상 조건 + 의사·약사 상담)은 뺍니다.
    for sentence in _SENTENCE_END.split(answer):
        if find_forbidden(sentence) and not _is_public_data_quote(sentence):
            found.add("forbidden")
            break

    # ⓑ 복용 중인 약 + 질문에 나온 약은 허용
    drugs = [{"drug_name": d} if isinstance(d, str) else d for d in current_drugs]
    allowed = allowed_drug_names(drugs)
    allowed += [normalize_drug_name(name) for name in find_unknown_drugs(question, [], drug_names)]
    if find_unknown_drugs(answer, allowed, drug_names):
        found.add("unknown_drug")

    # ⓒ 회원 기저질환 + 질문에 나온 질환은 허용
    conditions = set(user_conditions or ())
    conditions |= {code for code, pattern in _CONDITION_MENTION.items() if pattern.search(question)}
    if find_condition_assertions(answer, conditions):
        found.add("forbidden")

    return [t for t in ("forbidden", "unknown_drug") if t in found]


def _is_public_data_quote(sentence: str) -> bool:
    return bool(_SYMPTOM_CONDITION.search(sentence) and has_ask_professional(sentence))
