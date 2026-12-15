"""근거 검색(`app/services/rag_search.py`). 실제 임베딩 대신 `1536`차원 영벡터(`0.0` `1536`개) 중 한 자리만 `1.0`으로 설정한 테스트용 벡터를 사용합니다."""

import json

import httpx
import pytest
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.llm.embedding import EMBEDDING_DIM, EmbeddingFailed
from app.models.enums import LlmPurpose, RagSourceType
from app.models.llm_logs import LlmCallLog
from app.models.rag import RagChunk, RagDocument
from app.services import rag_search
from app.services.rag_search import search_by_vector, search_chunks


def one_hot(index: int) -> list[float]:
    """index 자리만 1이고 나머지는 0인 1536차원 벡터 (테스트용 임베딩)."""
    vector = [0.0] * EMBEDDING_DIM
    vector[index] = 1.0
    return vector


def fake_transport(requests: list, vector: list[float], *, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "fail"}})
        body = {"data": [{"index": 0, "embedding": vector}], "usage": {"prompt_tokens": 7, "total_tokens": 7}}
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler)


class TestRagSearch(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.document = await RagDocument.create(source_type=RagSourceType.GUIDELINE, title="가상 고혈압 식생활 자료")
        for no in range(1, 8):
            await RagChunk.create(
                rag_document=self.document,
                chunk_no=no,
                section=f"{no}장",
                content=f"{no}번 조각",
                embedding=one_hot(no),
            )
        drug_document = await RagDocument.create(source_type=RagSourceType.DRUG_INFO, title="가상 약 설명 자료")
        await RagChunk.create(rag_document=drug_document, chunk_no=1, content="약 설명 조각", embedding=one_hot(9))

    async def test_returns_nearest_first_with_title_and_distance(self):
        question = [0.0] * EMBEDDING_DIM
        question[2] = 1.0
        question[3] = 0.5

        hits = await search_by_vector(question)

        assert [hit.content for hit in hits[:2]] == ["2번 조각", "3번 조각"]
        assert hits[0].title == "가상 고혈압 식생활 자료"
        assert hits[0].rag_document_id == self.document.id
        assert hits[0].section == "2장"
        assert hits[0].distance < hits[1].distance

    async def test_returns_top_k(self):
        assert len(await search_by_vector(one_hot(1))) == 5
        assert len(await search_by_vector(one_hot(1), top_k=2)) == 2

    async def test_searches_guideline_only_by_default(self):
        hits = await search_by_vector(one_hot(9), top_k=10)
        assert len(hits) == 7
        assert "약 설명 조각" not in [hit.content for hit in hits]

        drug_hits = await search_by_vector(one_hot(9), source_type=RagSourceType.DRUG_INFO)
        assert [hit.content for hit in drug_hits] == ["약 설명 조각"]

    async def test_filters_by_max_distance(self):
        original = rag_search.MAX_DISTANCE
        rag_search.MAX_DISTANCE = 0.5
        try:
            hits = await search_by_vector(one_hot(4))
        finally:
            rag_search.MAX_DISTANCE = original

        assert [hit.content for hit in hits] == ["4번 조각"]

    async def test_search_chunks_masks_question_and_saves_log(self):
        original = config.OPENAI_API_KEY
        config.OPENAI_API_KEY = "test-key"
        requests: list = []
        try:
            hits = await search_chunks(
                "홍길동님 연락처 010-1234-5678, 혈압약 먹을 때 음식", transport=fake_transport(requests, one_hot(6))
            )
        finally:
            config.OPENAI_API_KEY = original

        assert requests[0]["input"] == ["홍길동님 연락처 [연락처], 혈압약 먹을 때 음식"]
        assert hits[0].content == "6번 조각"
        log = await LlmCallLog.get(purpose=LlmPurpose.EMBED)
        assert (log.model, log.input_tokens, log.output_tokens, log.success) == (config.EMBEDDING_MODEL, 7, 0, True)

    async def test_search_chunks_saves_log_on_failure(self):
        original = config.OPENAI_API_KEY
        config.OPENAI_API_KEY = "test-key"
        try:
            with pytest.raises(EmbeddingFailed):
                await search_chunks("혈압약 먹을 때 음식", transport=fake_transport([], one_hot(6), status=500))
        finally:
            config.OPENAI_API_KEY = original

        log = await LlmCallLog.get(purpose=LlmPurpose.EMBED)
        assert (log.input_tokens, log.success) == (0, False)
