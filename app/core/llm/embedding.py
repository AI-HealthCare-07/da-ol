"""OpenAI 임베딩 호출 (RAG 근거 조각·질문 벡터, `ARCHITECTURE` `D10`).

- 모델은 `EMBEDDING_MODEL`(`text-embedding-3-small`, `1536`차원)을 사용합니다. `rag_chunks.embedding`이 `vector(1536)`이므로 모델 변경 시 차원부터 확인합니다.
- SDK 없이 `httpx`로 `POST /v1/embeddings`를 호출합니다. 테스트에서는 `transport`에 목업 응답을 주입합니다.
"""

from __future__ import annotations

import httpx

from app.core import config

EMBEDDINGS_URL = "https://api.openai.com/v1/embeddings"
EMBEDDING_DIM = 1536
BATCH_SIZE = 100  # 요청 1회당 전송 문자열 수
TIMEOUT_SEC = 30.0


class EmbeddingFailed(Exception):  # noqa: N818
    """임베딩 호출 실패. 메시지에 입력 문자열을 포함하지 않습니다."""


async def embed_texts(texts: list[str], *, transport: httpx.AsyncBaseTransport | None = None) -> list[list[float]]:
    """문자열 목록을 입력과 동일한 순서의 임베딩 벡터 목록으로 변환합니다. `BATCH_SIZE` 단위로 분할 호출합니다."""
    if not config.OPENAI_API_KEY:
        raise EmbeddingFailed("OPENAI_API_KEY가 비어 있습니다")
    vectors: list[list[float]] = []
    headers = {"Authorization": f"Bearer {config.OPENAI_API_KEY}"}
    async with httpx.AsyncClient(headers=headers, timeout=TIMEOUT_SEC, transport=transport) as client:
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start : start + BATCH_SIZE]
            response = await client.post(EMBEDDINGS_URL, json={"model": config.EMBEDDING_MODEL, "input": batch})
            if response.status_code != 200:
                raise EmbeddingFailed(f"status={response.status_code}")
            data = sorted(response.json()["data"], key=lambda item: item["index"])
            if len(data) != len(batch) or any(len(item["embedding"]) != EMBEDDING_DIM for item in data):
                raise EmbeddingFailed("응답 개수 또는 차원 불일치")
            vectors += [item["embedding"] for item in data]
    return vectors
