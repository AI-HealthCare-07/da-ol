"""키워드 검색(GUIDE-003, 명세 7-6 ④)에 사용하는 낱말 분리와 점수 계산을 담당합니다. DB 조회는 `rag_search.py`에서 수행합니다.

- 낱말 분리: 형태소 분석기 Kiwi로 명사·동사·형용사·어근·접두사·외국어만 추출합니다. 조사·어미가 달라도 같은 낱말로 비교합니다(`커피는`·`커피를` → `커피`).
- 점수: BM25. 드문 낱말이 일치할수록, 조각이 짧을수록 높습니다.
- 합치기: RRF(Reciprocal Rank Fusion). 코사인 거리와 BM25 점수는 단위가 달라 순위만 사용합니다.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache

from kiwipiepy import Kiwi  # type: ignore[import-untyped]

# 일반명사·고유명사·접두사(`저`혈당·`고`혈당 구분)·어근·동사·형용사·외국어. 규칙·불규칙 표시(`VV-R`, `VV-I`)는 앞부분만 비교
WORD_TAGS = frozenset({"NNG", "NNP", "XPN", "XR", "VV", "VA", "SL"})
# BM25 기본값. K1: 같은 낱말 반복의 반영 정도, B: 조각 길이의 반영 정도
BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60  # RRF 기본값. 클수록 1위와 아래 순위의 점수 차이가 감소


@lru_cache(maxsize=1)
def get_kiwi() -> Kiwi:
    """Kiwi 분석기를 프로세스에서 1번만 생성합니다. 생성에 약 1초가 걸려 서버 시작 때 미리 호출합니다(`app/main.py`).

    추가 사전 3개는 불러오지 않습니다. 프로세스당 메모리가 약 520 MiB에서 약 290 MiB로 감소하고, 비교 질문의 상위 5개 적중 수는 동일합니다.
    """
    return Kiwi(num_workers=1, load_default_dict=False, load_multi_dict=False, load_typo_dict=False)


def split_words(text: str) -> list[str]:
    """글에서 검색에 사용할 낱말만 순서대로 추출합니다. 영문은 소문자로 통일합니다."""
    return [
        token.form.replace(" ", "").lower()
        for token in get_kiwi().tokenize(text)
        if token.tag.split("-")[0] in WORD_TAGS
    ]


def make_search_text(title: str, section: str | None, content: str) -> str:
    """`rag_chunks.search_text`에 저장할 글. 문서 제목·소제목·본문의 낱말을 공백으로 연결합니다."""
    return " ".join(split_words("\n".join(part for part in (title, section, content) if part)))


def rank_by_bm25(query_words: Sequence[str], search_texts: Sequence[tuple[int, str]], *, top_k: int) -> list[int]:
    """`(조각 id, search_text)` 목록에서 질문 낱말과 일치하는 조각 id를 BM25 점수순으로 최대 `top_k`개 반환합니다."""
    query = set(query_words)
    if not query or not search_texts:
        return []
    documents = [(chunk_id, text.split()) for chunk_id, text in search_texts]
    average_length = sum(len(words) for _, words in documents) / len(documents) or 1.0
    counts = [(chunk_id, len(words), Counter(word for word in words if word in query)) for chunk_id, words in documents]
    document_count = Counter(word for _, _, found in counts for word in found)
    idf = {word: math.log(1 + (len(documents) - count + 0.5) / (count + 0.5)) for word, count in document_count.items()}
    scores: dict[int, float] = {}
    for chunk_id, length, found in counts:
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
