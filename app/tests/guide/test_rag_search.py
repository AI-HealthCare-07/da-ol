"""근거 검색(`app/services/rag_search.py`). 실제 임베딩 대신 `1536`차원 영벡터(`0.0` `1536`개) 중 한 자리만 `1.0`으로 설정한 테스트용 벡터를 사용합니다."""

import asyncio
import json
from unittest.mock import patch

import httpx
import pytest
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.llm.embedding import EMBEDDING_DIM, EmbeddingFailed
from app.models.enums import LlmPurpose, RagSourceType
from app.models.llm_logs import LlmCallLog
from app.models.rag import RagChunk, RagDocument
from app.services import chat_service, rag_search
from app.services.rag_keyword import make_search_text
from app.services.rag_search import RagHit, search_by_keyword, search_by_vector, search_chunks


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


class TestHybridSearch(TestCase):
    """키워드 검색과 임베딩 검색 합치기. 조각은 키워드 검색 대상이 되도록 `MIN_KEYWORD_CHARS`보다 길게 만듭니다."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.key = patch.object(config, "OPENAI_API_KEY", "test-key")
        self.key.start()
        # 다른 테스트의 낱말 집계 사용 방지
        rag_search._chunk_words.clear()
        self.addCleanup(rag_search._chunk_words.clear)
        self.document = await RagDocument.create(source_type=RagSourceType.GUIDELINE, title="가상 생활 자료")
        self.walking = await self.add_chunk(1, "걷기 운동은 매일 조금씩 합니다.")
        self.coffee = await self.add_chunk(2, "커피는 카페인 함량을 확인합니다.")

    async def asyncTearDown(self) -> None:
        self.key.stop()
        await super().asyncTearDown()

    async def add_chunk(self, no: int, content: str, *, long: bool = True, search_text: bool = True) -> RagChunk:
        content = content + " 가상 문장입니다." * 12 if long else content
        return await RagChunk.create(
            rag_document=self.document,
            chunk_no=no,
            content=content,
            embedding=one_hot(no),
            search_text=make_search_text(self.document.title, None, content) if search_text else None,
        )

    async def test_keyword_search_finds_matching_word_only(self):
        hits = await search_by_keyword("커피를 마셔도 돼요?")
        assert [hit.chunk_id for hit in hits] == [self.coffee.id]
        assert (hits[0].title, hits[0].distance) == ("가상 생활 자료", None)
        assert await search_by_keyword("자몽") == []

    async def test_keyword_search_skips_short_and_unfilled_chunks(self):
        await self.add_chunk(3, "커피", long=False)
        await self.add_chunk(4, "커피", search_text=False)
        assert [hit.chunk_id for hit in await search_by_keyword("커피")] == [self.coffee.id]

    async def test_keyword_search_skips_other_source_type(self):
        await RagDocument.filter(id=self.document.id).update(source_type=RagSourceType.DRUG_INFO)
        assert await search_by_keyword("커피") == []

    async def test_chunk_in_both_results_comes_first_once(self):
        # 임베딩은 1번(걷기)이 가장 가깝고 2번(커피)이 다음, 키워드는 2번만 일치
        vector = [0.0] * EMBEDDING_DIM
        vector[1], vector[2] = 1.0, 0.5
        hits = await search_chunks("커피", transport=fake_transport([], vector))
        assert [hit.chunk_id for hit in hits] == [self.coffee.id, self.walking.id]
        assert all(hit.distance is not None for hit in hits)

    async def test_embedding_failure_returns_keyword_hits(self):
        hits = await search_chunks("커피", transport=fake_transport([], one_hot(1), status=500))
        assert [hit.chunk_id for hit in hits] == [self.coffee.id]

    async def test_slow_embedding_returns_keyword_hits_and_saves_log(self):
        async def slow(_request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(5)
            return httpx.Response(500)

        with patch.object(rag_search, "EMBED_TIMEOUT_SEC", 0.05):
            hits = await search_chunks("커피", transport=httpx.MockTransport(slow))
        assert [hit.chunk_id for hit in hits] == [self.coffee.id]
        assert (await LlmCallLog.get(purpose=LlmPurpose.EMBED)).success is False

    async def test_keyword_failure_returns_vector_hits(self):
        with patch.object(rag_search, "rank_by_bm25", side_effect=RuntimeError):
            hits = await search_chunks("커피", transport=fake_transport([], one_hot(1)))
        assert hits[0].chunk_id == self.walking.id

    async def test_crowded_questions_count_words_once(self):
        with (
            patch.object(rag_search, "_chunk_words_lock", asyncio.Lock()),
            patch.object(rag_search, "count_words", wraps=rag_search.count_words) as count,
        ):
            results = await asyncio.gather(*(search_by_keyword("커피") for _ in range(5)))
        assert [[hit.chunk_id for hit in hits] for hits in results] == [[self.coffee.id]] * 5
        assert count.call_count == 1

    async def test_filled_search_text_is_used_right_after_empty_result(self):
        search_text = self.coffee.search_text
        await RagChunk.all().update(search_text=None)
        assert await search_by_keyword("커피") == []
        await RagChunk.filter(id=self.coffee.id).update(search_text=search_text)
        assert [hit.chunk_id for hit in await search_by_keyword("커피")] == [self.coffee.id]


@pytest.mark.parametrize(
    ("keyword_sec", "embed_sec", "expected"),
    [(0.6, 5, "키워드 조각"), (5, 0, "임베딩 조각")],
    ids=["slow_embedding", "slow_keyword"],
)
async def test_slow_side_keeps_other_result_within_chat_limit(keyword_sec, embed_sec, expected):
    """한쪽 검색이 느려도 챗봇 전체 제한 2초 안에 다른 쪽 결과를 반환하는지 실제 제한 시간으로 확인합니다."""

    async def slow_keyword(*_args, **_kwargs) -> list[RagHit]:
        await asyncio.sleep(keyword_sec)
        return [RagHit(1, 1, "가상 자료", None, "키워드 조각", None)]

    async def slow_embed(*_args, **_kwargs) -> list[list[float]]:
        await asyncio.sleep(embed_sec)
        return [one_hot(1)]

    async def vector_result(*_args, **_kwargs) -> list[RagHit]:
        return [RagHit(2, 1, "가상 자료", None, "임베딩 조각", 0.1)]

    with (
        patch.object(rag_search, "search_by_keyword", slow_keyword),
        patch.object(rag_search, "embed_texts", slow_embed),
        patch.object(rag_search, "search_by_vector", vector_result),
    ):
        hits = await chat_service._search_guidelines("커피", 1)
    assert [hit.content for hit in hits] == [expected]
