"""OpenAI 임베딩 호출 (RAG 근거 조각·질문 벡터, `ARCHITECTURE` `D10`).

- 모델은 `EMBEDDING_MODEL`(`text-embedding-3-small`, `1536`차원)을 사용합니다. `rag_chunks.embedding`이 `vector(1536)`이므로 모델 변경 시 차원부터 확인합니다.
- SDK 없이 `httpx`로 `POST /v1/embeddings`를 호출합니다. 테스트에서는 `transport`에 목업 응답을 주입합니다.
- `log_call=True`이면 요청마다 `llm_call_logs`에 `purpose=embed`로 기록합니다. 앱 실행 중 호출(7-6 질문 검색, 6-6 근거 대조)은 기록하고 적재 스크립트는 기록하지 않습니다(#262 리뷰, 11/30 회의).
"""

from __future__ import annotations

import logging
import time

import httpx

from app.core import config
from app.models.enums import LlmPurpose, SignupType
from app.models.llm_logs import LlmCallLog
from app.models.users import User

logger = logging.getLogger(__name__)

EMBEDDINGS_URL = "https://api.openai.com/v1/embeddings"
EMBEDDING_DIM = 1536
BATCH_SIZE = 100  # 요청 1회당 전송 문자열 수
TIMEOUT_SEC = 30.0


class EmbeddingFailed(Exception):  # noqa: N818
    """임베딩 호출 실패. 메시지에 입력 문자열을 포함하지 않습니다."""


async def embed_texts(
    texts: list[str],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    log_call: bool = False,
    user_id: int | None = None,
) -> list[list[float]]:
    """문자열 목록을 입력과 동일한 순서의 임베딩 벡터 목록으로 변환합니다. `BATCH_SIZE` 단위로 분할 호출합니다."""
    if not config.OPENAI_API_KEY:
        raise EmbeddingFailed("OPENAI_API_KEY가 비어 있습니다")
    # LlmClient와 같음: 호출 전에 한 번 정해 데모 임베딩 비용도 구분함(USER-014, 명세 7장)
    is_demo = log_call and user_id is not None and await User.filter(id=user_id, signup_type=SignupType.DEMO).exists()
    vectors: list[list[float]] = []
    headers = {"Authorization": f"Bearer {config.OPENAI_API_KEY}"}
    async with httpx.AsyncClient(headers=headers, timeout=TIMEOUT_SEC, transport=transport) as client:
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start : start + BATCH_SIZE]
            response: httpx.Response | None = None
            success = False
            started = time.monotonic()
            try:
                try:
                    response = await client.post(EMBEDDINGS_URL, json={"model": config.EMBEDDING_MODEL, "input": batch})
                except httpx.HTTPError as e:  # 타임아웃·연결 실패
                    raise EmbeddingFailed(type(e).__name__) from None
                if response.status_code != 200:
                    raise EmbeddingFailed(f"status={response.status_code}")
                try:
                    data = sorted(response.json()["data"], key=lambda item: item["index"])
                    shape_ok = len(data) == len(batch) and all(len(item["embedding"]) == EMBEDDING_DIM for item in data)
                except (ValueError, KeyError, TypeError):
                    raise EmbeddingFailed("응답 형식 오류") from None
                if not shape_ok:
                    raise EmbeddingFailed("응답 개수 또는 차원 불일치")
                success = True
            finally:
                if log_call:
                    await _save_log(
                        response if success else None,
                        user_id=user_id,
                        is_demo=is_demo,
                        latency_ms=int((time.monotonic() - started) * 1000),
                        success=success,
                    )
            vectors += [item["embedding"] for item in data]
    return vectors


async def _save_log(
    response: httpx.Response | None, *, user_id: int | None, is_demo: bool, latency_ms: int, success: bool
) -> None:
    """임베딩 호출 1건을 기록합니다. 입력 토큰은 `usage.prompt_tokens`, 출력 토큰은 0입니다. 기록 실패는 호출 결과에 영향을 주지 않습니다."""
    try:
        usage = (response.json().get("usage") or {}) if response is not None else {}
        if user_id is not None and not await User.filter(id=user_id).exists():
            user_id = None  # LlmClient와 같음: 호출 중 회원이 지워지면 외래 키 오류로 기록이 사라짐
        await LlmCallLog.create(
            user_id=user_id,
            purpose=LlmPurpose.EMBED,
            model=config.EMBEDDING_MODEL,
            input_tokens=usage.get("prompt_tokens", 0) or 0,
            output_tokens=0,
            latency_ms=latency_ms,
            success=success,
            is_demo=is_demo,
        )
    except Exception as e:
        logger.warning("embedding call log save failed: error=%s", type(e).__name__)
