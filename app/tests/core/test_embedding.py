"""OpenAI 임베딩 호출 (app/core/llm/embedding.py). 실제 API 대신 httpx 가짜 응답을 씁니다."""

import json

import httpx
import pytest

from app.core import config
from app.core.llm import embedding
from app.core.llm.embedding import EMBEDDING_DIM, EmbeddingFailed, embed_texts


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "test-key")


def fake_transport(requests: list, *, status: int = 200, dim: int = EMBEDDING_DIM) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        # 순서를 뒤집어 반환해 index 기준 정렬 확인
        data = [{"index": i, "embedding": [float(i)] * dim} for i in range(len(body["input"]))][::-1]
        return httpx.Response(status, json={"data": data})

    return httpx.MockTransport(handler)


async def test_embed_texts_keeps_order_and_batches(monkeypatch):
    monkeypatch.setattr(embedding, "BATCH_SIZE", 2)
    requests: list = []
    vectors = await embed_texts(["a", "b", "c"], transport=fake_transport(requests))
    assert [body["input"] for body in requests] == [["a", "b"], ["c"]]
    assert requests[0]["model"] == config.EMBEDDING_MODEL
    assert [v[0] for v in vectors] == [0.0, 1.0, 0.0]


async def test_embed_texts_fails_on_error_status():
    with pytest.raises(EmbeddingFailed, match="status=401"):
        await embed_texts(["a"], transport=fake_transport([], status=401))


async def test_embed_texts_fails_on_wrong_dimension():
    with pytest.raises(EmbeddingFailed):
        await embed_texts(["a"], transport=fake_transport([], dim=3))


async def test_embed_texts_needs_key(monkeypatch):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "")
    with pytest.raises(EmbeddingFailed):
        await embed_texts(["a"])


async def test_embed_texts_fails_on_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout", request=request)

    with pytest.raises(EmbeddingFailed, match="ConnectTimeout"):
        await embed_texts(["a"], transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "content",
    [
        b"not json",
        b'{"data": [{"index": 0}]}',
        b'{"data": null}',
        b'{"data": [{"index": 0, "embedding": null}]}',
    ],
)
async def test_embed_texts_fails_on_broken_response(content):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=content))
    with pytest.raises(EmbeddingFailed, match="응답 형식 오류"):
        await embed_texts(["a"], transport=transport)
