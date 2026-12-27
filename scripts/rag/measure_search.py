"""근거 검색 방식 비교 (GUIDE-003). 임베딩·키워드·하이브리드 검색이 정답 조각을 상위 5개 안에 찾는지 확인합니다.

- 질문: `scripts/rag/search_questions.jsonl` 25개(가상 질문). 정답은 답이 실제로 들어 있는 조각의 `source_url`과 `chunk_no`입니다.
- `kind`: `same`(자료와 같은 낱말), `reworded`(돌려 말한 질문), `none`(자료에 답이 없는 질문), `user`(자료를 보지 않고 작성한 질문)
- 정답이 없는 질문은 적중 수에서 제외합니다. `user` 질문은 검색 설정을 정할 때 사용하지 않았으므로 따로 집계합니다.
- 질문을 임베딩 요청 1회로 처리합니다. 레포 맨 위 .env의 `OPENAI_API_KEY`와 docker의 db가 필요하고, `search_text`가 채워져 있어야 합니다.

실행 (레포 맨 위에서):
  uv run python -m scripts.rag.measure_search
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from tortoise import Tortoise

from app.core.db.databases import TORTOISE_ORM
from app.core.llm.embedding import embed_texts
from app.models.rag import RagChunk
from app.services.rag_search import CANDIDATE_K, TOP_K, RagHit, merge_hits, search_by_keyword, search_by_vector

QUESTIONS_FILE = Path(__file__).with_name("search_questions.jsonl")


def answer_rank(hits: list[RagHit], answer_ids: set[int]) -> int | None:
    """정답 조각이 처음 나오는 순위(1부터). 없으면 None."""
    return next((rank for rank, hit in enumerate(hits, start=1) if hit.chunk_id in answer_ids), None)


async def measure() -> None:
    questions = [json.loads(line) for line in QUESTIONS_FILE.open(encoding="utf-8") if line.strip()]
    chunks = await RagChunk.all().values("id", "chunk_no", url="rag_document__source_url")
    chunk_ids = {(chunk["url"], chunk["chunk_no"]): chunk["id"] for chunk in chunks}
    vectors = await embed_texts([question["question"] for question in questions])

    found = {is_user: dict.fromkeys(("임베딩", "키워드", "하이브리드"), 0) for is_user in (False, True)}
    answerable = {False: 0, True: 0}
    print("| 질문 | 구분 | 임베딩 | 키워드 | 하이브리드 |\n| --- | --- | --- | --- | --- |")
    for question, vector in zip(questions, vectors, strict=True):
        vector_hits = await search_by_vector(vector, top_k=CANDIDATE_K)
        keyword_hits = await search_by_keyword(question["question"], top_k=CANDIDATE_K)
        # 정답 조각이 DB에 없으면 KeyError로 중단(자료가 다른 DB에서 잘못된 숫자 방지)
        answer_ids = {chunk_ids[(a["source_url"], no)] for a in question["answers"] for no in a["chunk_nos"]}
        ranks = {
            "임베딩": answer_rank(vector_hits, answer_ids),
            "키워드": answer_rank(keyword_hits, answer_ids),
            "하이브리드": answer_rank(merge_hits(vector_hits, keyword_hits, top_k=CANDIDATE_K), answer_ids),
        }
        if answer_ids:
            is_user = question["kind"] == "user"
            answerable[is_user] += 1
            for name, rank in ranks.items():
                found[is_user][name] += rank is not None and rank <= TOP_K
        cells = " | ".join(str(rank or "-") for rank in ranks.values())
        print(f"| {question['question']} | {question['kind']} | {cells} |")
    print(f"\n상위 {TOP_K}개 안에 정답")
    for is_user, label in ((False, "설정에 사용한 질문"), (True, "새 질문")):
        print(f"- {label}: " + ", ".join(f"{name} {n}/{answerable[is_user]}" for name, n in found[is_user].items()))


async def main() -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        await measure()
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())
