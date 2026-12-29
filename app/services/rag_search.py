"""근거 검색(GUIDE-003, 명세 7-6 ④)을 수행합니다. 임베딩 검색과 키워드 검색 결과를 합쳐 상위 청크를 반환합니다(하이브리드 검색).

- 임베딩 검색: 질문 임베딩과 `rag_chunks.embedding`의 코사인 거리순.
- 키워드 검색: 질문 낱말과 `rag_chunks.search_text`의 BM25 점수순(`rag_keyword.py`). `search_text`가 모두 비어 있으면 임베딩 검색 결과만 사용합니다.
- 두 검색은 동시에 시작하고 각각 1.5초까지만 대기합니다. 한쪽이 실패하거나 시간을 초과하면 다른 쪽 결과만 반환합니다.
- `langchain-postgres`는 자체 테이블(`langchain_pg_embedding`)을 사용하므로 재사용하지 않으며, `rag_chunks`를 SQL로 직접 조회합니다.(`12/14` #262 리뷰, `12/08`회의 `pgvector`결정 유지).
- 1차 자료는 식단·운동 등 생활 지침(`source_type = guideline`)이므로 약과 연계되지 않습니다. 약 정보 근거는 `drugs`를 직접 조회합니다.
- 질문은 `mask_text()`로 가린 뒤 임베딩합니다. OpenAI 전송도 외부 전송이므로 AGENTS 7장·NFR-004를 준수합니다(#262 리뷰).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

import httpx

from app.core.llm.embedding import EmbeddingFailed, embed_texts
from app.models.enums import RagSourceType
from app.models.rag import RagChunk
from app.services.rag_keyword import ChunkWords, count_words, merge_ranks, rank_by_bm25, split_words
from app.services.text_rules import mask_text

logger = logging.getLogger(__name__)

TOP_K = 5
CANDIDATE_K = 20  # 합치기 전 검색 방식별 후보 수
MIN_KEYWORD_CHARS = 100  # 키워드 검색 대상 조각의 최소 글자 수. 제목만 있는 짧은 조각이 BM25 상위에 오는 것을 방지
EMBED_TIMEOUT_SEC = 1.5  # 질문 임베딩 대기 상한. 챗봇 검색 상한 2초보다 짧게 지정(키워드 검색 결과 반환 목적)
KEYWORD_TIMEOUT_SEC = 1.5  # 키워드 검색 대기 상한. 임베딩 검색 결과 반환 목적
KEYWORD_CACHE_SEC = 60.0  # 조각별 낱말 집계 보관 시간. `search_text`를 바꾸면 최대 1분 뒤 반영
# 거리 기준값: 테스트 질문 실측 후 결정. None이면 미적용
MAX_DISTANCE: float | None = None

SEARCH_SQL = """
SELECT c.id, c.rag_document_id, d.title, c.section, c.content, c.embedding <=> $1::vector AS distance
FROM rag_chunks c
JOIN rag_documents d ON d.id = c.rag_document_id
WHERE d.source_type = $2
ORDER BY c.embedding <=> $1::vector
LIMIT $3
"""

KEYWORD_SQL = """
SELECT c.id, c.search_text
FROM rag_chunks c
JOIN rag_documents d ON d.id = c.rag_document_id
WHERE d.source_type = $1 AND c.search_text IS NOT NULL AND length(c.content) >= $2
"""

# 조각별 낱말 집계(프로세스마다 보관). 값은 (만료 시각, 집계)
_chunk_words: dict[RagSourceType, tuple[float, list[ChunkWords]]] = {}
_chunk_words_lock = asyncio.Lock()  # 질문이 몰려도 DB 조회와 집계는 1번만 실행


@dataclass(frozen=True)
class RagHit:
    """검색된 조각 1개. `title`은 `sources`의 `name`, `distance`는 코사인 거리(0에 가까울수록 유사), 키워드 검색으로만 찾은 조각은 None."""

    chunk_id: int
    rag_document_id: int
    title: str
    section: str | None
    content: str
    distance: float | None


async def search_by_vector(
    vector: list[float], *, top_k: int = TOP_K, source_type: RagSourceType = RagSourceType.GUIDELINE
) -> list[RagHit]:
    """임베딩 벡터와 가까운 조각을 `source_type` 문서에서 거리순으로 최대 `top_k`개 반환합니다."""
    value = RagChunk._meta.fields_map["embedding"].to_db_value(vector, RagChunk)
    # 연결 이름은 앱("default")과 테스트("models")가 달라서, 모델에 묶인 연결을 씀
    rows = await RagChunk._meta.db.execute_query_dict(SEARCH_SQL, [value, source_type.value, top_k])
    hits = [
        RagHit(
            chunk_id=row["id"],
            rag_document_id=row["rag_document_id"],
            title=row["title"],
            section=row["section"],
            content=row["content"],
            distance=float(row["distance"]),
        )
        for row in rows
    ]
    if MAX_DISTANCE is None:
        return hits
    return [hit for hit in hits if hit.distance is not None and hit.distance <= MAX_DISTANCE]


async def _load_chunk_words(source_type: RagSourceType) -> list[ChunkWords]:
    """키워드 검색 대상 조각의 낱말 집계를 반환합니다. `KEYWORD_CACHE_SEC` 동안 보관하며, 대상 조각이 없으면 보관하지 않습니다."""
    async with _chunk_words_lock:
        expires_at, chunks = _chunk_words.get(source_type, (0.0, []))
        if time.monotonic() < expires_at:
            return chunks
        rows = await RagChunk._meta.db.execute_query_dict(KEYWORD_SQL, [source_type.value, MIN_KEYWORD_CHARS])
        chunks = await asyncio.to_thread(count_words, [(row["id"], row["search_text"]) for row in rows])
        if chunks:
            _chunk_words[source_type] = (time.monotonic() + KEYWORD_CACHE_SEC, chunks)
        return chunks


async def search_by_keyword(
    question: str, *, top_k: int = TOP_K, source_type: RagSourceType = RagSourceType.GUIDELINE
) -> list[RagHit]:
    """질문과 낱말이 일치하는 조각을 BM25 점수순으로 최대 `top_k`개 반환합니다."""
    chunks = await _load_chunk_words(source_type)
    if not chunks:
        return []
    # 낱말 분리와 점수 계산은 CPU 작업이라 별도 스레드에서 실행(다른 요청 대기 방지)
    ids = await asyncio.to_thread(lambda: rank_by_bm25(split_words(question), chunks, top_k=top_k))
    if not ids:
        return []
    found = await RagChunk.filter(id__in=ids).values(
        "id", "rag_document_id", "section", "content", title="rag_document__title"
    )
    hits = {
        row["id"]: RagHit(
            chunk_id=row["id"],
            rag_document_id=row["rag_document_id"],
            title=row["title"],
            section=row["section"],
            content=row["content"],
            distance=None,
        )
        for row in found
    }
    return [hits[chunk_id] for chunk_id in ids if chunk_id in hits]


def merge_hits(vector_hits: list[RagHit], keyword_hits: list[RagHit], *, top_k: int = TOP_K) -> list[RagHit]:
    """두 검색 결과를 순위로 합칩니다(RRF). 양쪽에 모두 있는 조각은 `distance`가 있는 임베딩 검색 결과를 사용합니다."""
    hits = {hit.chunk_id: hit for hit in [*keyword_hits, *vector_hits]}
    ids = merge_ranks([hit.chunk_id for hit in vector_hits], [hit.chunk_id for hit in keyword_hits], top_k=top_k)
    return [hits[chunk_id] for chunk_id in ids]


async def search_chunks(
    question: str,
    *,
    user_id: int | None = None,
    top_k: int = TOP_K,
    source_type: RagSourceType = RagSourceType.GUIDELINE,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[RagHit]:
    """질문을 가린 뒤 키워드 검색과 임베딩 검색 결과를 합쳐 반환합니다. 임베딩 호출은 `llm_call_logs`에 기록합니다.

    임베딩 실패 또는 시간 초과 시 키워드 검색 결과만 반환하고, 그 결과도 없으면 `EmbeddingFailed`·`TimeoutError`를 그대로 전달합니다.
    """
    masked = mask_text(question)
    keyword_task = asyncio.create_task(_keyword_candidates(masked, max(top_k, CANDIDATE_K), source_type))
    try:
        try:
            async with asyncio.timeout(EMBED_TIMEOUT_SEC):
                [vector] = await embed_texts([masked], transport=transport, log_call=True, user_id=user_id)
        except (EmbeddingFailed, TimeoutError) as e:
            keyword_hits = await keyword_task
            if not keyword_hits:
                raise
            logger.warning("question embedding failed, keyword search only: error=%s", type(e).__name__)
            return keyword_hits[:top_k]
        vector_hits = await search_by_vector(vector, top_k=max(top_k, CANDIDATE_K), source_type=source_type)
        return merge_hits(vector_hits, await keyword_task, top_k=top_k)
    finally:
        keyword_task.cancel()  # 전체 2초 초과로 중단될 때 남은 작업 정리


async def _keyword_candidates(question: str, top_k: int, source_type: RagSourceType) -> list[RagHit]:
    """키워드 검색 후보. 실패하거나 시간을 초과해도 임베딩 검색으로 답하도록 빈 목록을 반환합니다."""
    try:
        async with asyncio.timeout(KEYWORD_TIMEOUT_SEC):
            return await search_by_keyword(question, top_k=top_k, source_type=source_type)
    except Exception as e:  # 시간 초과, DB 조회·낱말 분리 오류
        logger.warning("keyword search failed: error=%s", type(e).__name__)
        return []
