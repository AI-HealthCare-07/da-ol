"""복약 가이드 캐시 (REQ-NFR-013). 같은 입력이면 저장된 가이드 내용을 다시 씁니다.

- 키(`guides.input_hash`)에는 가이드 내용을 정하는 값만 넣습니다: 프롬프트 버전, 모델, 내용 규칙 버전, 약 순서대로 약·공공데이터 원문.
  회원 정보·용량·횟수·날짜는 넣지 않습니다(가이드 내용에 들어가지 않음). 그래서 회원 구분 없이 다시 씁니다.
- 다시 쓴 내용도 지금 처방으로 검증(`verify_guide`)을 다시 거칩니다. 그래서 검증 결과(`check`)는 비워서 넘깁니다.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from app.core.llm.prompts import PromptRef
from app.models.enums import GuideStatus, GuideType
from app.models.guides import Guide
from app.services.medication_guide import MEDICATION_CONTENT_VERSION, MEDICATION_EFFORT, MedicationDrug

# 대체(completed_with_replacements)는 그 처방의 검증으로 문장이 바뀌거나 빠져 있어서 다시 쓰지 않음
REUSABLE_STATUSES = (GuideStatus.COMPLETED,)
ITEM_KEYS = ("cautions", "side_effects", "see_doctor_if")


def _drug_key(drug: MedicationDrug) -> dict[str, Any]:
    return {
        "drug_id": drug.drug_id,
        "drug_name": drug.drug_name,
        "has_public_data": drug.has_public_data,
        "data_source": drug.data_source.value if drug.data_source else None,
        "data_fetched_at": drug.data_fetched_at.isoformat() if drug.data_fetched_at else None,
        "precautions": drug.precautions,
        "side_effects": drug.side_effects,
    }


def guide_input_hash(drugs: list[MedicationDrug], *, prompt: PromptRef, model: str) -> str:
    """복약 가이드 입력 해시(sha256, 64자). 약 순서가 바뀌면 다른 키입니다(item_id가 약 순서로 정해짐)."""
    key = {
        "kind": prompt.kind.value,
        "version": prompt.version,
        "model": model,
        "effort": MEDICATION_EFFORT,
        "content_version": MEDICATION_CONTENT_VERSION,
        "drugs": [_drug_key(d) for d in drugs],
    }
    raw = json.dumps(key, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def find_cached_content(input_hash: str, *, exclude_guide_id: int) -> tuple[int, dict[str, Any]] | None:
    """같은 키로 검증까지 통과한(completed) 복약 가이드 중 가장 최근 것의 `(guide_id, content)`. 없으면 None."""
    guide = (
        await Guide.filter(
            input_hash=input_hash,
            guide_type=GuideType.MEDICATION,
            status__in=REUSABLE_STATUSES,
            content__isnull=False,
        )
        .exclude(id=exclude_guide_id)
        .order_by("-updated_at", "-id")
        .first()
    )
    if guide is None:
        return None
    return guide.id, guide.content


def reuse_content(content: dict[str, Any], drugs: list[MedicationDrug]) -> dict[str, Any]:
    """저장된 내용을 지금 처방에 맞게 옮겨 씁니다. 원본은 바꾸지 않습니다.

    약 순서대로 `prescription_item_id`를 지금 처방 값으로 바꾸고, 항목의 `check`는 다시 검증하도록 비웁니다.
    """
    if len(content["drugs"]) != len(drugs):
        raise ValueError("cached guide drug count mismatch")
    out = copy.deepcopy(content)
    for entry, drug in zip(out["drugs"], drugs, strict=True):
        entry["prescription_item_id"] = drug.prescription_item_id
        for key in ITEM_KEYS:
            for item in entry[key]:
                item["check"] = None
    return out
