"""가이드 검증 verify_guide() (API 명세서 6장 [내부] verify_guide()). 담당: AI A 채민

7-7 run_guide_generation()의 5단계(status = verifying)에서 가이드마다 한 번 부릅니다. LLM을 부르지 않습니다.
- kind="lifestyle": LLM이 쓴 text·my_situation만 검사합니다. source_text(공공데이터 원문)는 건너뜁니다.
  - VERI-004 ⓐ 복용 중단·용량 변경·약 대체 권유 (이슈 #64)
  - 금기 카드(is_contraindication)는 "의사·약사에게 알려 주세요" 안내가 있어야 함 (11/27 회의 안건 7)
  - VERI-004 ⓒ 신장·간 주제 카드의 my_situation은 user_conditions에 그 질환이 있을 때만
- kind="medication": LLM이 쓴 cautions·side_effects·see_doctor_if 문장에 VERI-004 ⓐ만 검사합니다.
  VERI-001~003, VERI-004 ⓑⓒⓓ는 이슈 #123에서 더합니다.

규칙 위반은 예외 없이 passed: false로 돌려줍니다. 틀린 문장에는 item_checks에 "fallback"을 표시만 하고,
문장 바꾸기·카드 빼기는 가이드 생성 쪽이 7-1 비고 표대로 합니다.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from app.core import config
from app.services.verify_rules import (
    CONDITION_ASSERTION,
    NO_ASK_PROFESSIONAL,
    TOPIC_CONDITION_CODES,
    VERIFY_RULES_VERSION,
    find_forbidden,
    has_ask_professional,
)

logger = logging.getLogger(__name__)

# 복약 가이드에서 LLM이 쓰는 칸 (7-1 medication.content.drugs[])
MEDICATION_SECTIONS: dict[str, tuple[str, ...]] = {
    "cautions": ("text",),
    "side_effects": ("symptom", "what_to_do"),
    "see_doctor_if": ("text",),
}
LIFESTYLE_FIELDS = ("text", "my_situation")


class VerifyError(Exception):
    """검증 함수 내부 오류. 가이드 생성 쪽은 이 가이드를 failed로 처리합니다(명세 6장 에러)."""


class _GuideShapeError(Exception):
    """가이드 JSON 모양이 깨짐 → missing_value로 돌려줌."""

    def __init__(self, detail: str, *, item: Mapping[str, Any] | None = None):
        super().__init__(detail)
        self.detail = detail
        self.item = item


def verify_guide(
    guide: dict,
    prescription: Mapping[str, Any],
    *,
    guide_id: int,
    kind: str = "medication",
    user_conditions: list[str] | None = None,
) -> dict:
    """가이드 하나를 규칙으로 검사합니다. prescription은 get_confirmed_prescription() 반환값(#123에서 씀)."""
    started = time.perf_counter()
    try:
        if kind == "lifestyle":
            reasons = _check_lifestyle(guide, set(user_conditions or ()))
        elif kind == "medication":
            reasons = _check_medication(guide)
        else:
            raise VerifyError(f"unknown kind: {kind}")
    except _GuideShapeError as e:
        reasons = [_reason("missing_value", e.item, e.detail)]
    except VerifyError:
        raise
    except Exception as e:  # 규칙 코드 오류. 원문 문장이 로그에 남지 않게 종류만 넘깁니다.
        raise VerifyError(type(e).__name__) from e

    duration_ms = round((time.perf_counter() - started) * 1000)
    result = {
        "guide_id": guide_id,
        "kind": kind,
        "passed": not reasons,
        "fail_reasons": reasons,
        "item_checks": {r["item_id"]: "fallback" for r in reasons if r["item_id"]},
        "rules_version": VERIFY_RULES_VERSION,
        "duration_ms": duration_ms,
        "checked_at": datetime.now(config.TIMEZONE).isoformat(timespec="seconds"),
    }
    # 1차 측정용 로그(명세 6장 비고): 문장·약 이름 없이 종류와 시간만
    logger.info(
        "verify_guide guide_id=%s kind=%s passed=%s fail_types=%s duration_ms=%s",
        guide_id,
        kind,
        result["passed"],
        sorted({r["type"] for r in reasons}),
        duration_ms,
    )
    return result


def _check_lifestyle(guide: Mapping[str, Any], conditions: set[str]) -> list[dict[str, Any]]:
    items = _require_list(guide, "items")
    reasons: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping) or not item.get("item_id"):
            raise _GuideShapeError("item_id", item=item if isinstance(item, Mapping) else None)
        if not isinstance(item.get("text"), str) or not item["text"].strip():
            raise _GuideShapeError("text", item=item)

        details: list[str] = []
        for field in LIFESTYLE_FIELDS:
            details += [d for d in find_forbidden(item.get(field)) if d not in details]
        if item.get("is_contraindication") and not details and not has_ask_professional(item["text"]):
            details.append(NO_ASK_PROFESSIONAL)
        code = TOPIC_CONDITION_CODES.get(item.get("topic") or "")
        if code and code not in conditions and item.get("my_situation"):
            details.append(CONDITION_ASSERTION)
        reasons += [_reason("forbidden", item, d) for d in details]
    return reasons


def _check_medication(guide: Mapping[str, Any]) -> list[dict[str, Any]]:
    reasons: list[dict[str, Any]] = []
    for drug in _require_list(guide, "drugs"):
        if not isinstance(drug, Mapping):
            raise _GuideShapeError("drugs")
        for section, fields in MEDICATION_SECTIONS.items():
            for item in _require_list(drug, section):
                if not isinstance(item, Mapping) or not item.get("item_id"):
                    raise _GuideShapeError(section, item=drug)
                details: list[str] = []
                for field in fields:
                    details += [d for d in find_forbidden(item.get(field)) if d not in details]
                reasons += [_reason("forbidden", {**item, **_drug_keys(drug)}, d) for d in details]
    return reasons


def _require_list(parent: Mapping[str, Any], key: str) -> Iterable[Any]:
    value = parent.get(key) if isinstance(parent, Mapping) else None
    if not isinstance(value, list):
        raise _GuideShapeError(key)
    return value


def _drug_keys(drug: Mapping[str, Any]) -> dict[str, Any]:
    return {"drug_name": drug.get("drug_name"), "prescription_item_id": drug.get("prescription_item_id")}


def _reason(type_: str, item: Mapping[str, Any] | None, detail: str) -> dict[str, Any]:
    """fail_reasons 한 줄 (명세 6장). 생활습관 카드도 약 하나에 속하므로 drug_name·prescription_item_id를 채움."""
    item = item or {}
    return {
        "type": type_,
        "drug_name": item.get("drug_name"),
        "prescription_item_id": item.get("prescription_item_id"),
        "item_id": item.get("item_id"),
        "detail": detail,
    }
