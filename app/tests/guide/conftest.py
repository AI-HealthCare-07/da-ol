"""가이드 테스트 공통 설정.

근거 대조(`check_evidence()`, VERI-003)가 실제 OpenAI 임베딩을 부르지 않게 기본으로 실패하는 가짜를 넣습니다.
로컬 `.env`에 키가 있어도 마찬가지입니다. '출처 확인됨'을 보는 테스트는 `patch`로 다른 가짜를 넣습니다.
"""

from collections.abc import Iterator
from unittest.mock import patch

import pytest

from app.core.llm.embedding import EmbeddingFailed
from app.services.guide_evidence import clear_evidence_cache


async def _no_embedding(texts: list[str], **_: object) -> list[list[float]]:
    raise EmbeddingFailed("tests do not call OpenAI")


@pytest.fixture(autouse=True)
def fake_embedding() -> Iterator[None]:
    clear_evidence_cache()
    with patch("app.services.guide_evidence.embed_texts", _no_embedding):
        yield
    clear_evidence_cache()
