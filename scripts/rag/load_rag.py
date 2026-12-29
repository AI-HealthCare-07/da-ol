"""RAG 줄 파일(JSON Lines)의 조각을 임베딩해 rag_documents·rag_chunks 테이블에 넣기.

- build_rag_rows.py로 만든 파일을 읽습니다.
- 조각마다 OpenAI 임베딩(text-embedding-3-small)을 만듭니다. 레포 맨 위 .env의 `OPENAI_API_KEY`가 필요합니다.
- 키워드 검색용 낱말(`search_text`)도 함께 저장합니다(GUIDE-003).
- 같은 `source_url` 문서가 이미 있으면 지우고 다시 넣습니다(조각은 CASCADE로 함께 삭제). 그래서 다시 실행해도 됩니다.
- 파일에 없는 문서는 삭제하지 않습니다. `rag_sources.csv`에서 자료를 제외하거나 등급을 변경한 뒤에는 `TRUNCATE rag_documents RESTART IDENTITY CASCADE;` 후 다시 적재합니다.
- docker의 db가 켜져 있어야 합니다.

실행 (레포 맨 위에서):
  uv run python -m scripts.rag.load_rag <build_rag_rows.py로 만든 파일 경로>
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path

from tortoise import Tortoise
from tortoise.transactions import in_transaction

from app.core import config
from app.core.db.databases import TORTOISE_ORM
from app.core.llm.embedding import embed_texts
from app.models.enums import RagSourceType
from app.models.rag import RagChunk, RagDocument
from app.services.rag_keyword import make_search_text


async def save_document(row: dict, vectors: list[list[float]]) -> None:
    async with in_transaction():
        await RagDocument.filter(source_url=row["source_url"]).delete()
        document = await RagDocument.create(
            source_type=RagSourceType(row["source_type"]),
            title=row["title"],
            publisher=row["publisher"],
            published_at=date.fromisoformat(row["published_at"]) if row["published_at"] else None,
            source_url=row["source_url"],
        )
        await RagChunk.bulk_create(
            [
                RagChunk(
                    rag_document=document,
                    chunk_no=chunk["chunk_no"],
                    section=chunk["section"],
                    content=chunk["content"],
                    embedding=vector,
                    embedding_model=config.EMBEDDING_MODEL,
                    search_text=make_search_text(row["title"], chunk["section"], chunk["content"]),
                )
                for chunk, vector in zip(row["chunks"], vectors, strict=True)
            ]
        )


async def load(rows_file: Path) -> int:
    rows = [json.loads(line) for line in rows_file.open(encoding="utf-8") if line.strip()]
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        for no, row in enumerate(rows, start=1):
            vectors = await embed_texts([chunk["content"] for chunk in row["chunks"]])
            await save_document(row, vectors)
            print(f"{no}/{len(rows)} {row['title'][:40]} — 조각 {len(vectors)}개")
        documents = await RagDocument.all().count()
        chunks = await RagChunk.all().count()
        print(f"완료: DB rag_documents {documents}개, rag_chunks {chunks}개")
        return 0
    finally:
        await Tortoise.close_connections()


def main() -> int:
    if len(sys.argv) != 2:
        print("사용법: uv run python -m scripts.rag.load_rag <rag_rows 파일 경로>")
        return 1
    rows_file = Path(sys.argv[1]).expanduser()
    if not rows_file.exists():
        print(f"파일이 없어요: {rows_file}")
        return 1
    return asyncio.run(load(rows_file))


if __name__ == "__main__":
    sys.exit(main())
