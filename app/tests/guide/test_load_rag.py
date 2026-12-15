"""RAG 적재 저장 (scripts/rag/load_rag.py `save_document()`). 다시 실행하면 같은 `source_url` 문서를 새 조각으로 바꾸고, 벡터 수가 다르면 기존 문서를 그대로 두는지 확인합니다."""

import pytest
from tortoise.contrib.test import TestCase

from app.models.rag import RagChunk, RagDocument
from scripts.rag.load_rag import save_document

URL = "https://www.korea.kr/x"


def row(*contents: str) -> dict:
    """가상 문서 1건. 조각 글은 넘긴 순서대로 chunk_no 1부터."""
    return {
        "source_type": "guideline",
        "title": "가상 문서",
        "publisher": None,
        "published_at": "2021-04-14",
        "source_url": URL,
        "chunks": [{"chunk_no": no, "section": None, "content": content} for no, content in enumerate(contents, 1)],
    }


def vectors(count: int) -> list[list[float]]:
    return [[float(no)] * 1536 for no in range(count)]


class TestSaveDocument(TestCase):
    async def test_rerun_replaces_document_and_chunks(self):
        await save_document(row("가", "나"), vectors(2))
        await save_document(row("다"), vectors(1))

        assert await RagDocument.filter(source_url=URL).count() == 1
        assert await RagChunk.all().values_list("content", flat=True) == ["다"]

    async def test_vector_count_mismatch_keeps_previous_document(self):
        await save_document(row("가", "나"), vectors(2))

        with pytest.raises(ValueError):
            await save_document(row("다", "라"), vectors(1))

        assert await RagDocument.filter(source_url=URL).count() == 1
        assert sorted(await RagChunk.all().values_list("content", flat=True)) == ["가", "나"]
