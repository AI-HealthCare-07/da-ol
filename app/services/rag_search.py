"""근거 검색(GUIDE-003, 명세 7-6 ④)을 수행합니다. 질문 임베딩과 `rag_chunks.embedding`의 코사인 거리로 인접 청크를 조회합니다.

- `langchain-postgres`는 자체 테이블(`langchain_pg_embedding`)을 사용하므로 재사용하지 않으며, `rag_chunks`를 SQL로 직접 조회합니다.(`12/14` #262 리뷰, `12/08`회의 `pgvector`결정 유지).
- 1차 자료는 식단·운동 등 생활 지침(`source_type = guideline`)이므로 약과 연계되지 않습니다. 약 정보 근거는 `drugs`를 직접 조회합니다.
- 질문은 `mask_text()`로 가린 뒤 임베딩합니다. OpenAI 전송도 외부 전송이므로 AGENTS 7장·NFR-004를 준수합니다(#262 리뷰).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.core.llm.embedding import embed_texts
from app.models.enums import RagSourceType
from app.models.rag import RagChunk
from app.services.text_rules import mask_text

TOP_K = 5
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


@dataclass(frozen=True)
class RagHit:
    """검색된 조각 1개. `title`은 `sources`의 `name`, `distance`는 코사인 거리(0에 가까울수록 유사)."""

    chunk_id: int
    rag_document_id: int
    title: str
    section: str | None
    content: str
    distance: float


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
    return [hit for hit in hits if hit.distance <= MAX_DISTANCE]


async def search_chunks(
    question: str,
    *,
    user_id: int | None = None,
    top_k: int = TOP_K,
    source_type: RagSourceType = RagSourceType.GUIDELINE,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[RagHit]:
    """질문을 가리고 임베딩한 뒤 인접 청크를 조회합니다. 임베딩 호출은 `llm_call_logs`에 기록하고, 실패 시 `EmbeddingFailed`를 그대로 전달합니다."""
    [vector] = await embed_texts([mask_text(question)], transport=transport, log_call=True, user_id=user_id)
    return await search_by_vector(vector, top_k=top_k, source_type=source_type)
