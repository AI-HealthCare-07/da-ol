"""scripts/rag/compare_rerank.py (GUIDE-003 비교 스크립트) — DB·API 없이 순위 계산과 채점 결과 처리를 확인합니다."""

import json
from types import SimpleNamespace

import httpx

from app.services.rag_keyword import merge_ranks
from app.services.rag_search import RagHit
from scripts.rag import compare_rerank as cr


def hit(chunk_id: int) -> RagHit:
    return RagHit(
        chunk_id=chunk_id, rag_document_id=1, title="제목", section=None, content=f"본문{chunk_id}", distance=None
    )


class FakeApi:
    """본문 숫자를 점수로 돌려주는 가짜 Claude. 전달받은 조각 순서와 관계없이 id가 클수록 높은 점수."""

    def __init__(self, *, stop_reason: str = "end_turn", text: str | None = None):
        self.messages = self
        self._stop_reason = stop_reason
        self._text = text

    async def create(self, **kwargs):
        content = kwargs["messages"][0]["content"]
        bodies = [line for line in content.splitlines() if line.startswith("본문")]
        scores = [{"no": no, "score": int(body.removeprefix("본문"))} for no, body in enumerate(bodies, start=1)]
        text = self._text or json.dumps({"scores": scores})
        return SimpleNamespace(
            stop_reason=self._stop_reason,
            usage=SimpleNamespace(input_tokens=100, output_tokens=10),
            content=[SimpleNamespace(type="text", text=text)],
        )


def test_half_weight_equals_app_order():
    vector_ids, keyword_ids = [1, 2, 3, 4], [3, 5, 1, 6]
    assert cr.merge_weighted(vector_ids, keyword_ids, 0.5) == merge_ranks(vector_ids, keyword_ids, top_k=20)


def test_edge_weights_use_one_search():
    assert cr.merge_weighted([1, 2], [3, 4], 1.0) == [1, 2]
    assert cr.merge_weighted([1, 2], [3, 4], 0.0) == [3, 4]


def test_rerank_keeps_order_on_tie_and_failure():
    assert cr.rerank([1, 2, 3, 4], {"1": 10, "2": 90, "3": 90}) == [2, 3, 1, 4]
    assert cr.rerank([1, 2, 3], None) == [1, 2, 3]


async def test_judge_maps_shuffled_numbers_to_chunk_ids():
    result = await cr.judge_haiku(FakeApi(), "질문", [hit(n) for n in range(1, 21)], seed=0)
    assert result["scores"] == {str(n): n for n in range(1, 21)}
    assert cr.rerank(list(range(1, 21)), result["scores"])[0] == 20


async def test_judge_failure_keeps_error_only():
    cut = await cr.judge_haiku(FakeApi(stop_reason="max_tokens"), "질문", [hit(1)], seed=0)
    broken = await cr.judge_haiku(FakeApi(text="{"), "질문", [hit(1)], seed=0)
    assert (cut["scores"], cut["error"]) == (None, "max_tokens")
    assert (broken["scores"], broken["error"]) == (None, "JSONDecodeError")


def jev_api(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_jev_maps_probabilities_to_chunk_ids():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        documents = body["state"]["documents"]
        assert body["questions"].keys() == documents.keys()
        answers = {key: {"type": "noul", "noul": int(text.split("본문")[1]) / 100} for key, text in documents.items()}
        return httpx.Response(200, json={"answers": answers, "usage": {"input_tokens": 100, "cost": 0.001}})

    async with jev_api(handler) as api:
        result = await cr.judge_jev(api, "질문", [hit(n) for n in range(1, 21)], seed=0)
    assert result["scores"] == {str(n): n / 100 for n in range(1, 21)}
    assert (result["cost"], result["error"]) == (0.001, None)


async def test_jev_failure_keeps_error_only():
    async with jev_api(lambda request: httpx.Response(402, json={"error": {"message": "credits"}})) as api:
        no_credit = await cr.judge_jev(api, "질문", [hit(1)], seed=0)
    async with jev_api(lambda request: httpx.Response(200, json={"answers": {}})) as api:
        no_answer = await cr.judge_jev(api, "질문", [hit(1)], seed=0)
    assert (no_credit["scores"], no_credit["error"]) == (None, "HTTP 402")
    assert (no_answer["scores"], no_answer["error"]) == (None, "KeyError")


def test_report_counts_only_answerable_questions():
    row = {"kind": "same", "vector_ids": [1, 2], "keyword_ids": [3], "hybrid_ids": [1, 3, 2]}
    good = {"scores": {"1": 0, "2": 100, "3": 0}, "cost": 0.001, "latency_ms": 1000, "error": None}
    failed = {"scores": None, "cost": 0.0, "latency_ms": 0, "error": "HTTP 402"}
    judges = {"haiku": good, "jev": failed}
    rows = [
        {**row, "question": "답 있음", "answer_ids": [2], "judges": judges},
        {**row, "question": "답 없음", "answer_ids": [], "judges": judges},
    ]
    text = cr.report(rows)
    assert "## 설정에 사용한 질문 1개" in text
    assert "| 현재 앱 + Claude Haiku 재정렬 | 1/1 | 1/1 | 1.00 |" in text
    assert "| 답 있음 | 3 | 1 | 3 |" in text
    assert "| Jev 1.14 | 0/2 | - | 0.0000 | HTTP 402 |" in text
    assert "답 없음" not in text
