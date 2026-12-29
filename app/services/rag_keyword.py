"""키워드 검색(GUIDE-003, 명세 7-6 ④)에 사용하는 낱말 분리와 점수 계산을 담당합니다. DB 조회는 `rag_search.py`에서 수행합니다.

- 낱말 분리: 형태소 분석기 Kiwi로 명사·동사·형용사·어근·접두사·외국어만 추출합니다. 조사·어미가 달라도 같은 낱말로 비교합니다(`커피는`·`커피를` → `커피`).
- 점수: BM25. 드문 낱말이 일치할수록, 조각이 짧을수록 높습니다.
- 합치기: RRF(Reciprocal Rank Fusion). 코사인 거리와 BM25 점수는 단위가 달라 순위만 사용합니다.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache
from typing import NamedTuple

from kiwipiepy import Kiwi  # type: ignore[import-untyped]

# 일반명사·고유명사·접두사(`저`혈당·`고`혈당 구분)·어근·동사·형용사·외국어. 규칙·불규칙 표시(`VV-R`, `VV-I`)는 앞부분만 비교
WORD_TAGS = frozenset({"NNG", "NNP", "XPN", "XR", "VV", "VA", "SL"})
# BM25 기본값. K1: 같은 낱말 반복의 반영 정도, B: 조각 길이의 반영 정도
BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60  # RRF 기본값. 클수록 1위와 아래 순위의 점수 차이가 감소
# `mask_text()`가 개인정보 자리에 넣는 표시. 질문 내용이 아니므로 검색 낱말에서 제외
MASK_LABEL = re.compile(r"\[(?:이름|환자번호|면허번호|주민번호|이메일|연락처)\]")
# 병원 방문·약 복용·약 정보 낱말. 이 낱말만으로는 찾을 생활 지침 주제 판단 불가
VISIT_WORDS = frozenset({"병원", "진료", "의사", "약사", "약국", "약", "처방", "처방전", "복용", "부작용", "효능"})
# `VISIT_WORDS`와 함께 나와도 주제 판단에 도움이 되지 않는 일상 낱말
PLAIN_WORDS = frozenset(
    "오늘 내일 모레 내일모레 글피 어제 지난주 이번 다음 주 달 날 주말 평일 오전 오후 "
    "월요일 화요일 수요일 목요일 금요일 토요일 일요일 "
    "예약 가 오 되 하 받 먹 괜찮 좋 말 알리 있 때 주의 사항 점".split()
)
# 질문에서 복용 중이 아닌 약을 찾았을 때만 더 제외하는 약 정보 낱말("아미오다론 하루에 몇 번 먹어?")
DRUG_INFO_WORDS = frozenset("효과 하루 용량 법 방법 성분 정보 설명 사용법 시간 며칠 식후 얼마".split())
# 음식을 묻는 표현(`먹`과 묻는 말이 함께 있음, 순서 무관). Kiwi가 `뭐`를 낱말로 추출하지 않아 원문에서 확인
FOOD_QUESTION = re.compile(r"^(?=.*먹).*(?:뭐|뭘|머|멀|무엇|무얼|아무|어떤)", re.DOTALL)


class ChunkWords(NamedTuple):
    """조각 1개의 낱말 집계. BM25 점수 계산에 사용합니다."""

    chunk_id: int
    length: int
    counts: Counter[str]


@lru_cache(maxsize=1)
def get_kiwi() -> Kiwi:
    """Kiwi 분석기를 프로세스에서 1번만 생성합니다. 생성에 약 1초가 걸려 서버 시작 때 미리 호출합니다(`app/main.py`).

    추가 사전 3개는 불러오지 않습니다. 프로세스당 메모리가 약 520 MiB에서 약 290 MiB로 감소하고, 비교 질문의 상위 5개 적중 수는 동일합니다.
    """
    return Kiwi(num_workers=1, load_default_dict=False, load_multi_dict=False, load_typo_dict=False)


def split_words(text: str) -> list[str]:
    """글에서 검색에 사용할 낱말만 순서대로 추출합니다. 영문은 소문자로 통일합니다.

    마스킹 표시(`[이름]` 등)는 뒤의 조사(`은`·`의`·`가`)의 낱말 오인 추출 방지를 위해 낱말을 나눈 뒤 표시 위치의 낱말을 제외합니다.
    """
    masked = {index for label in MASK_LABEL.finditer(text) for index in range(*label.span())}
    return [
        token.form.replace(" ", "").lower()
        for token in get_kiwi().tokenize(text)
        if token.tag.split("-")[0] in WORD_TAGS and token.start not in masked
    ]


def has_guideline_topic(question: str, *, asked_drug: bool = False) -> bool:
    """생활 지침에서 찾을 주제가 있는 질문인지 확인합니다. "내일 병원 가도 돼?"처럼 병원·약과 일상 낱말뿐이면 False입니다.

    병원·약 낱말이 없거나 음식을 묻는 질문("약 먹는데 뭐 먹으면 좋아?")은 식단 등 생활 지침 질문일 수 있어 True입니다.
    asked_drug는 질문에서 복용 중이 아닌 약을 찾았는지 여부입니다. Kiwi가 "약 하루에"의 "약"을 관형사(대략)로 분류해 낱말만으로는 약 질문 판단 불가.
    """
    if FOOD_QUESTION.search(question):
        return True
    words = set(split_words(question))
    plain = VISIT_WORDS | PLAIN_WORDS | (DRUG_INFO_WORDS if asked_drug else frozenset())
    return not ((asked_drug or words & VISIT_WORDS) and words <= plain)


def make_search_text(title: str, section: str | None, content: str) -> str:
    """`rag_chunks.search_text`에 저장할 글. 문서 제목·소제목·본문의 낱말을 공백으로 연결합니다."""
    return " ".join(split_words("\n".join(part for part in (title, section, content) if part)))


def count_words(search_texts: Sequence[tuple[int, str]]) -> list[ChunkWords]:
    """`(조각 id, search_text)` 목록을 조각별 낱말 집계로 변환합니다."""
    documents = [(chunk_id, text.split()) for chunk_id, text in search_texts]
    return [ChunkWords(chunk_id, len(words), Counter(words)) for chunk_id, words in documents]


def rank_by_bm25(query_words: Sequence[str], chunks: Sequence[ChunkWords], *, top_k: int) -> list[int]:
    """조각별 낱말 집계에서 질문 낱말과 일치하는 조각 id를 BM25 점수순으로 최대 `top_k`개 반환합니다."""
    query = set(query_words)
    if not query or not chunks:
        return []
    average_length = sum(chunk.length for chunk in chunks) / len(chunks) or 1.0
    document_count = {word: sum(word in chunk.counts for chunk in chunks) for word in query}
    idf = {word: math.log(1 + (len(chunks) - count + 0.5) / (count + 0.5)) for word, count in document_count.items()}
    scores: dict[int, float] = {}
    for chunk_id, length, counts in chunks:
        found = {word: counts[word] for word in query if word in counts}
        if found:
            length_weight = BM25_K1 * (1 - BM25_B + BM25_B * length / average_length)
            scores[chunk_id] = sum(idf[word] * n * (BM25_K1 + 1) / (n + length_weight) for word, n in found.items())
    return sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))[:top_k]


def merge_ranks(*rankings: Sequence[int], top_k: int) -> list[int]:
    """여러 순위 목록을 RRF 점수(`1 / (RRF_K + 순위)`의 합)로 합쳐 조각 id를 최대 `top_k`개 반환합니다. 중복은 1번만 넣습니다."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (RRF_K + rank)
    return sorted(scores, key=lambda chunk_id: -scores[chunk_id])[:top_k]
