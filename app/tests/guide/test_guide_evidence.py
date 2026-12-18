"""근거 출처 대조의 순수 함수 (REQ-VERI-003 3차, app/services/guide_evidence.py). DB·임베딩 호출 없음."""

import asyncio
from datetime import date

import pytest

from app.core.llm.embedding import EmbeddingFailed
from app.models.enums import DrugDataSource
from app.services.guide_evidence import (
    _source_vectors,
    best_score,
    check_evidence,
    clear_evidence_cache,
    evidence_targets,
    source_sentences,
)
from app.services.medication_guide import MedicationDrug


def _drug(no: int, drug_id: int | None, precautions: str = "", side_effects: str = "") -> MedicationDrug:
    if drug_id is None:
        return MedicationDrug(prescription_item_id=no, drug_name=f"약{no}", has_public_data=False)
    return MedicationDrug(
        prescription_item_id=no,
        drug_name=f"약{no}",
        has_public_data=True,
        drug_id=drug_id,
        data_source=DrugDataSource.EASY_DRUG,
        data_fetched_at=date(2026, 11, 20),
        precautions=precautions,
        side_effects=side_effects,
    )


SRC10 = [{"drug_id": 10}]


def test_source_sentences_splits_lines_and_sentences():
    text = "1) 임부는 복용하지 마십시오. 수유부도 복용하지 마십시오.\n2) 어지러울 수 있습니다\n\n가. 짧음"

    assert source_sentences(text) == [
        "임부는 복용하지 마십시오.",
        "수유부도 복용하지 마십시오.",
        "어지러울 수 있습니다",
    ]


def test_source_sentences_empty():
    assert source_sentences("") == []


def test_evidence_targets_pairs_each_item_with_same_section_source():
    drugs = [
        _drug(1, 10, precautions="어지러울 수 있습니다.", side_effects="두통이 나타날 수 있습니다."),
        _drug(2, None),
    ]
    content = {
        "drugs": [
            {
                "cautions": [{"item_id": "d1-c1", "text": "어지러울 수 있어요.", "sources": SRC10, "check": None}],
                "side_effects": [
                    {
                        "item_id": "d1-s1",
                        "symptom": "두통",
                        "what_to_do": "쉬어 주세요",
                        "sources": SRC10,
                        "check": None,
                    },
                ],
                "see_doctor_if": [],
            },
            {"cautions": [], "side_effects": [], "see_doctor_if": []},
        ]
    }

    targets = evidence_targets(content, drugs)

    assert [(t.item_id, t.prescription_item_id, t.text, t.pool) for t in targets] == [
        ("d1-c1", 1, "어지러울 수 있어요.", ("어지러울 수 있습니다.",)),
        ("d1-s1", 1, "두통", ("두통이 나타날 수 있습니다.",)),
    ]


def test_evidence_targets_skips_items_already_failed_by_rules():
    drugs = [_drug(1, 10, precautions="어지러울 수 있습니다.")]
    content = {
        "drugs": [
            {
                "cautions": [{"item_id": "d1-c1", "text": "술과 드시면 안 돼요.", "check": None}],
                "side_effects": [],
                "see_doctor_if": [],
            }
        ]
    }

    assert evidence_targets(content, drugs, skip={"d1-c1"}) == []


def test_evidence_targets_without_source_lines_has_empty_pool():
    drugs = [_drug(1, 10, precautions="")]
    content = {
        "drugs": [
            {
                "cautions": [{"item_id": "d1-c1", "text": "어지러울 수 있어요.", "sources": SRC10, "check": None}],
                "side_effects": [],
                "see_doctor_if": [],
            }
        ]
    }

    [target] = evidence_targets(content, drugs)

    assert target.pool == ()


def test_best_score_is_highest_cosine():
    assert best_score([1.0, 0.0], [[0.0, 1.0], [1.0, 0.0]]) == pytest.approx(1.0)
    assert best_score([1.0, 0.0], [[1.0, 1.0]]) == pytest.approx(0.7071, abs=1e-4)


def test_best_score_without_pool_is_zero():
    assert best_score([1.0, 0.0], []) == 0.0


# ── check_evidence(): 임베딩은 가짜 (실제 OpenAI를 부르지 않음) ──

PRECAUTIONS = "어지러울 수 있습니다.\n임부는 복용하지 마십시오."
SAME = [1.0, 0.0]  # 원문과 같은 방향 → 유사도 1.0
ORTHO = [0.0, 1.0]  # 직각 → 유사도 0.0


def _content(check=None, source_drug_id=10):
    return {
        "drugs": [
            {
                "cautions": [
                    {
                        "item_id": "d1-c1",
                        "text": "어지러울 수 있어요.",
                        "sources": [{"drug_id": source_drug_id}],
                        "check": check,
                    },
                    {
                        "item_id": "d1-c2",
                        "text": "술은 피해 주세요.",
                        "sources": [{"drug_id": source_drug_id}],
                        "check": None,
                    },
                ],
                "side_effects": [],
                "see_doctor_if": [],
            }
        ]
    }


class FakeEmbed:
    """문장 → 벡터. 없는 문장은 ORTHO. 받은 문장 목록과 키워드 인자(`log_call`·`user_id`)를 기록합니다."""

    def __init__(self, vectors=None, error=None, delay=0.0):
        self.vectors = vectors or {}
        self.error = error
        self.delay = delay
        self.calls: list[list[str]] = []
        self.kwargs: list[dict] = []

    async def __call__(self, texts, **kwargs):
        self.calls.append(list(texts))
        self.kwargs.append(kwargs)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return [self.vectors.get(t, ORTHO) for t in texts]


@pytest.fixture
def embed(monkeypatch):
    clear_evidence_cache()
    fake = FakeEmbed({"어지러울 수 있어요.": SAME, "어지러울 수 있습니다.": SAME, "술은 피해 주세요.": [-1.0, 0.0]})
    monkeypatch.setattr("app.services.guide_evidence.embed_texts", fake)
    yield fake
    clear_evidence_cache()


def _checks(content):
    return [c["check"] for c in content["drugs"][0]["cautions"]]


async def test_check_evidence_marks_only_high_score(embed):
    content = await check_evidence(_content(), [_drug(1, 10, precautions=PRECAUTIONS)])

    assert _checks(content) == ["verified", None]


async def test_check_evidence_logs_embedding_calls_with_user(embed):
    """근거 대조 임베딩도 `llm_call_logs`에 그 회원으로 남깁니다(명세 6-6, #290 리뷰)."""
    await check_evidence(_content(), [_drug(1, 10, precautions=PRECAUTIONS)], user_id=7)

    assert embed.kwargs == [{"log_call": True, "user_id": 7}]


async def test_check_evidence_keeps_fallback_and_skips_other_source(embed):
    assert _checks(await check_evidence(_content(check="fallback"), [_drug(1, 10, precautions=PRECAUTIONS)])) == [
        "fallback",
        None,
    ]
    assert _checks(await check_evidence(_content(source_drug_id=99), [_drug(1, 10, precautions=PRECAUTIONS)])) == [
        None,
        None,
    ]


async def test_check_evidence_skips_drug_without_public_data(embed):
    content = {"drugs": [{"cautions": [], "side_effects": [], "see_doctor_if": []}]}

    assert await check_evidence(content, [_drug(1, None)]) == content
    assert embed.calls == []


async def test_check_evidence_embedding_error_leaves_unmarked(monkeypatch):
    clear_evidence_cache()
    monkeypatch.setattr("app.services.guide_evidence.embed_texts", FakeEmbed(error=EmbeddingFailed("status=500")))

    content = await check_evidence(_content(), [_drug(1, 10, precautions=PRECAUTIONS)])

    assert _checks(content) == [None, None]


async def test_check_evidence_timeout_leaves_unmarked(monkeypatch):
    clear_evidence_cache()
    monkeypatch.setattr("app.services.guide_evidence.embed_texts", FakeEmbed({"어지러울 수 있어요.": SAME}, delay=1))
    monkeypatch.setattr("app.services.guide_evidence.EVIDENCE_TIMEOUT_SEC", 0.05)

    content = await check_evidence(_content(), [_drug(1, 10, precautions=PRECAUTIONS)])

    assert _checks(content) == [None, None]


async def test_check_evidence_caches_source_sentences_per_drug(embed):
    drugs = [_drug(1, 10, precautions=PRECAUTIONS)]
    await check_evidence(_content(), drugs)

    await check_evidence(_content(), drugs)

    assert embed.calls[1] == ["어지러울 수 있어요.", "술은 피해 주세요."]


def test_evidence_targets_skips_items_without_sources():
    """출처 칸이 없는 항목은 대조하지 않습니다(명세 6-6, 2차 '출처 확인됨' 조건과 같음, #283 리뷰)."""
    drugs = [_drug(1, 10, precautions="어지러울 수 있습니다.")]
    content = {
        "drugs": [
            {
                "cautions": [{"item_id": "d1-c1", "text": "어지러울 수 있어요.", "check": None}],
                "side_effects": [],
                "see_doctor_if": [],
            }
        ]
    }

    assert evidence_targets(content, drugs) == []


async def test_check_evidence_sends_batches_concurrently(monkeypatch):
    """원문 문장이 많아 묶음이 여러 개여도 한꺼번에 보내 5초 안에 끝납니다(#283 리뷰). 차례로 보내면 0.3초라 실패."""
    clear_evidence_cache()
    many = "\n".join(f"원문 {i}번." for i in range(250))  # 칸마다 3,000자로 잘리니 짧게
    fake = FakeEmbed({"어지러울 수 있어요.": SAME, "어지러울 수 있습니다.": SAME}, delay=0.1)
    monkeypatch.setattr("app.services.guide_evidence.embed_texts", fake)
    monkeypatch.setattr("app.services.guide_evidence.EVIDENCE_TIMEOUT_SEC", 0.25)

    content = await check_evidence(_content(), [_drug(1, 10, precautions=PRECAUTIONS + "\n" + many)])

    assert _checks(content)[0] == "verified"
    assert len(fake.calls) == 3


def _one_item(drug_id: int) -> dict:
    item = {
        "item_id": f"d{drug_id}-c1",
        "text": "어지러울 수 있어요.",
        "sources": [{"drug_id": drug_id}],
        "check": None,
    }
    return {"cautions": [item], "side_effects": [], "see_doctor_if": []}


async def test_check_evidence_cache_keeps_drugs_in_use(embed, monkeypatch):
    """캐시 약 수에 상한이 있고, 이번에 쓰는 약은 지워지지 않습니다(#283 리뷰)."""
    monkeypatch.setattr("app.services.guide_evidence.MAX_CACHED_DRUGS", 2)
    drug = {k: _drug(k, k * 10, precautions="어지러울 수 있습니다.") for k in (1, 2, 3)}
    await check_evidence({"drugs": [_one_item(10)]}, [drug[1]])  # 약 1이 가장 오래됨
    await check_evidence({"drugs": [_one_item(20)]}, [drug[2]])

    content = await check_evidence({"drugs": [_one_item(10), _one_item(30)]}, [drug[1], drug[3]])

    assert [entry["cautions"][0]["check"] for entry in content["drugs"]] == ["verified", "verified"]
    assert {key[0] for key in _source_vectors} == {10, 30}


async def test_check_evidence_survives_eviction_by_concurrent_guide(monkeypatch):
    """워커가 가이드를 동시에 만들 때, 임베딩을 기다리는 사이 다른 가이드가 캐시에서 이 약을 지워도
    `KeyError`로 `failed`가 되지 않습니다(#283 리뷰, 유정)."""
    clear_evidence_cache()
    monkeypatch.setattr("app.services.guide_evidence.MAX_CACHED_DRUGS", 2)
    drug = {k: _drug(k, k * 10, precautions="어지러울 수 있습니다.") for k in (1, 2, 3)}
    vectors = {"어지러울 수 있어요.": SAME, "어지러울 수 있습니다.": SAME}
    monkeypatch.setattr("app.services.guide_evidence.embed_texts", FakeEmbed(vectors))
    await check_evidence({"drugs": [_one_item(10)]}, [drug[1]])  # 약 1 원문을 캐시에

    async def embed(texts, **_):  # A는 원문이 캐시에 있어 가이드 문장 1개만 보냄 → 느리게, B는 원문까지 2개 → 빠르게
        await asyncio.sleep(0.2 if len(texts) == 1 else 0.05)
        return [vectors[t] for t in texts]

    monkeypatch.setattr("app.services.guide_evidence.embed_texts", embed)

    a, b = await asyncio.gather(
        check_evidence({"drugs": [_one_item(10)]}, [drug[1]]),  # 가이드 A: 약 1, 느림
        check_evidence({"drugs": [_one_item(20), _one_item(30)]}, [drug[2], drug[3]]),  # 가이드 B: 약 2·3
    )

    assert a["drugs"][0]["cautions"][0]["check"] == "verified"
    assert [entry["cautions"][0]["check"] for entry in b["drugs"]] == ["verified", "verified"]
    assert len(_source_vectors) == 2
    clear_evidence_cache()
