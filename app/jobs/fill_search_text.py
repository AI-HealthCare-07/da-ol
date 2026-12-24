"""`rag_chunks.search_text`(키워드 검색용 낱말)를 채우는 작업 (GUIDE-003)

- 이미 적재된 조각의 `search_text`만 저장합니다. 임베딩은 다시 만들지 않으므로 OpenAI를 호출하지 않습니다.
- 기본적으로 빈 조각을 채우므로 이후에는 여러 번 재실행해도 채워진 조각은 유지됩니다. 다만, 낱말 분리 규칙(`rag_keyword.py`)을 변경했을 때는 `--all`로 모두 다시 채워야 합니다.
- `scripts/`는 배포 이미지에 포함되지 않아 이 파일은 `app/jobs`에 배치합니다.

실행: `uv run python -m app.jobs.fill_search_text` (모두 다시: `--all`)
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from tortoise import Tortoise

from app.core.db.databases import TORTOISE_ORM
from app.models.rag import RagChunk
from app.services.rag_keyword import make_search_text

logger = logging.getLogger(__name__)


async def fill_search_text(*, rewrite: bool = False) -> int:
    """`search_text`를 저장하고 저장한 조각 수를 반환합니다. `rewrite=True`이면 이미 채워진 조각도 다시 저장합니다."""
    chunks = RagChunk.all() if rewrite else RagChunk.filter(search_text__isnull=True)
    rows = await chunks.values("id", "section", "content", title="rag_document__title")
    for row in rows:
        search_text = make_search_text(row["title"], row["section"], row["content"])
        await RagChunk.filter(id=row["id"]).update(search_text=search_text)
    return len(rows)


async def main(*, rewrite: bool = False) -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        count = await fill_search_text(rewrite=rewrite)
        logger.info("search_text filled: chunks=%d", count)
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="rag_chunks.search_text 채우기 (GUIDE-003)")
    parser.add_argument("--all", action="store_true", help="이미 채워진 조각도 다시 저장")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main(rewrite=parser.parse_args().all))
