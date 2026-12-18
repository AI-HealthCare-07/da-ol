"""근거 출처 대조 (REQ-VERI-003 3차, API 명세서 6-6). 담당: AI A 채민

복약 가이드의 LLM 문장(주의할 점·부작용 증상·병원 갈 증상)을 그 약의 공공데이터 원문 문장과 임베딩 유사도로 대조합니다.
문장마다 같은 칸 원문 문장 중 가장 높은 코사인 값이 `HIGH` 이상이면 `verified`를 붙입니다. 문장은 지우지 않습니다(12/15 측정 결과, docs/verify_performance.md 7장).
`check_evidence()`만 임베딩을 부르고, 나머지 함수는 DB·임베딩을 부르지 않는 순수 함수입니다(측정 스크립트 scripts/llm/measure_evidence.py와 같이 씀).
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from array import array
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from app.core.llm.embedding import BATCH_SIZE, embed_texts
from app.services.medication_guide import MedicationDrug, build_drug_sources

logger = logging.getLogger(__name__)

# 가이드 칸 → (대조할 문장 키, DrugSources 칸). 부작용 what_to_do는 원문에 없는 대처 안내라 대조하지 않음(VERI-004로만 검사)
SECTIONS = {
    "cautions": ("text", "caution"),
    "side_effects": ("symptom", "side_effect"),
    "see_doctor_if": ("text", "see_doctor"),
}
# 근거 없는 예(같은 약 다른 칸 원문)의 최고 점수 0.718보다 위. 측정: scripts/llm/measure_evidence.py, docs/verify_performance.md 7장
HIGH = 0.75
EVIDENCE_TIMEOUT_SEC = 5.0  # NFR-014 5초. 넘으면 표시 없이 저장
MIN_SENTENCE_CHARS = 6  # "가. 짧음" 같은 제목 조각은 근거로 쓰지 않음
_BULLET = re.compile(r"^\s*(?:\(\d+\)|\d+\)|\d+\.|[가-하]\.|[-·*○●])\s*")
_SENTENCE_END = re.compile(r"(?<=[.;])\s+")


@dataclass(frozen=True)
class EvidenceTarget:
    """대조할 가이드 문장 하나와 같은 칸 원문 문장들."""

    item_id: str
    prescription_item_id: int
    text: str
    pool: tuple[str, ...]
    source_key: tuple[int, Any] = (0, None)  # (drug_id, data_fetched_at): 원문 문장 임베딩 캐시 키


def source_sentences(text: str) -> list[str]:
    """원문을 줄·문장 단위로 나눕니다. 번호(1)·가.)를 떼고 짧은 조각은 뺍니다. e약은요는 줄이 문단이라 문장으로 나눠야 유사도가 희석되지 않습니다."""
    sentences: list[str] = []
    for line in text.splitlines():
        for part in _SENTENCE_END.split(_BULLET.sub("", line.strip())):
            part = part.strip()
            if len(part) >= MIN_SENTENCE_CHARS:
                sentences.append(part)
    return sentences


def evidence_targets(
    content: dict[str, Any], drugs: list[MedicationDrug], *, skip: Iterable[str] = ()
) -> list[EvidenceTarget]:
    """대조할 문장 목록. 공공데이터와 이어지지 않은 약, 규칙 검사에 이미 걸린 항목(`skip`·`check`가 있는 항목),
    출처가 그 약의 공공데이터가 아닌 항목은 뺍니다(2차 '출처 확인됨' 조건과 같음).

    `content`는 `build_content()`가 `drugs` 순서대로 만든 것이라 같은 순서로 짝짓습니다(`apply_fallbacks()`와 같음).
    """
    skipped = set(skip)
    targets: list[EvidenceTarget] = []
    for drug, entry in zip(drugs, content["drugs"], strict=True):
        if drug.drug_id is None:
            continue
        sources = build_drug_sources(drug)
        for section, (text_key, source_field) in SECTIONS.items():
            pool = tuple(source_sentences(getattr(sources, source_field)))
            for item in entry[section]:
                cited = item.get("sources")
                if item["item_id"] in skipped or item.get("check") is not None:
                    continue
                if not cited or not all(c.get("drug_id") == drug.drug_id for c in cited):
                    continue
                targets.append(
                    EvidenceTarget(
                        item["item_id"],
                        drug.prescription_item_id,
                        item[text_key],
                        pool,
                        (drug.drug_id, drug.data_fetched_at),
                    )
                )
    return targets


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0


def best_score(vector: Sequence[float], pool_vectors: Sequence[Sequence[float]]) -> float:
    """원문 문장 중 가장 높은 코사인 값. 원문이 없으면 0.0(근거 없음)."""
    return max((_cosine(vector, other) for other in pool_vectors), default=0.0)


# 원문 문장 임베딩 캐시: (drug_id, data_fetched_at) → {문장: 벡터}. 공공데이터를 다시 받으면 data_fetched_at이 바뀌어 새로 잽니다
# 벡터는 array("f")(약 6KB, list[float]의 8분의 1)로, 약 수는 MAX_CACHED_DRUGS까지(가장 오래 안 쓴 약부터 지움, #283 리뷰)
MAX_CACHED_DRUGS = 200  # 원문 임베딩을 들고 있는 약 수 상한(약 하나 약 0.4MB)
_source_vectors: dict[tuple[int, Any], dict[str, array]] = {}


def clear_evidence_cache() -> None:
    _source_vectors.clear()


async def _vectors(
    targets: list[EvidenceTarget], user_id: int | None
) -> tuple[dict[str, array], dict[tuple[int, Any], dict[str, array]]]:
    """가이드 문장과 캐시에 없는 원문 문장을 임베딩합니다. 100개 묶음을 한꺼번에 보냅니다(차례로 보내면 약이 많을 때 5초 초과).

    반환하는 원문 캐시는 이번에 쓰는 약의 것만 담고, 기다리기 전에 잡아 둔 dict입니다. 기다리는 사이 다른 가이드가
    `_source_vectors`에서 이 약을 지워도(워커는 가이드를 동시에 만듦) 이 dict는 그대로라 `KeyError`가 나지 않습니다(#283 리뷰).
    """
    held = {t.source_key: _source_vectors.get(t.source_key, {}) for t in targets}
    missing = {(t.source_key, sentence) for t in targets for sentence in t.pool if sentence not in held[t.source_key]}
    texts = list(dict.fromkeys(t.text for t in targets))
    sources = sorted({sentence for _, sentence in missing})
    inputs = texts + sources
    chunks = [inputs[i : i + BATCH_SIZE] for i in range(0, len(inputs), BATCH_SIZE)]
    # 묶음마다 `llm_call_logs`에 `purpose=embed`로 한 줄씩 남김(명세 6-6, #290 리뷰)
    results = await asyncio.gather(*(embed_texts(chunk, log_call=True, user_id=user_id) for chunk in chunks))
    by_text = dict(zip(inputs, (array("f", v) for chunk in results for v in chunk), strict=True))
    for key, sentence in missing:
        held[key][sentence] = by_text[sentence]
    for key, vectors in held.items():  # 이번에 쓰는 약은 맨 뒤로(지워지지 않게)
        _source_vectors.pop(key, None)
        _source_vectors[key] = vectors
    while len(_source_vectors) > MAX_CACHED_DRUGS:  # 가장 오래 안 쓴 약부터
        del _source_vectors[next(iter(_source_vectors))]
    return by_text, held


async def check_evidence(
    content: dict[str, Any], drugs: list[MedicationDrug], *, user_id: int | None = None
) -> dict[str, Any]:
    """유사도가 `HIGH` 이상인 복약 문장에 `check: "verified"`를 붙입니다(명세 6-6). 문장은 바꾸지 않습니다.

    임베딩 실패·키 없음·`EVIDENCE_TIMEOUT_SEC` 초과면 표시 없이 그대로 돌려줍니다(가이드를 실패로 만들지 않음).
    임베딩 호출은 `llm_call_logs`에 `purpose=embed`, 그 가이드 회원 `user_id`로 남습니다.
    """
    targets = evidence_targets(content, drugs)
    if not targets:
        return content
    try:
        async with asyncio.timeout(EVIDENCE_TIMEOUT_SEC):
            by_text, cache = await _vectors(targets, user_id)
    except Exception as e:  # 표시만 못 붙임
        logger.warning("guide evidence check skipped: error=%s", type(e).__name__)
        return content
    items = {item["item_id"]: item for entry in content["drugs"] for section in SECTIONS for item in entry[section]}
    verified = 0
    for target in targets:
        pool = [cache[target.source_key][sentence] for sentence in target.pool]
        if best_score(by_text[target.text], pool) >= HIGH:
            items[target.item_id]["check"] = "verified"
            verified += 1
    logger.info("guide evidence checked: items=%s verified=%s", len(targets), verified)
    return content
