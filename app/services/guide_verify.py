"""가이드 검증 verify_guide() (API 명세서 6장 [내부] verify_guide()). 담당: AI A 채민

7-7 run_guide_generation()의 5단계(status = verifying)에서 가이드마다 한 번 부릅니다. LLM·DB를 부르지 않습니다.
- kind="medication" (#123)
  - VERI-001 원문 대조: how_to_take의 dose_per_time·times_per_day·total_days·easy_text가 확정 처방과 같은지.
    how_to_take는 7-1 조회 때 채우므로 없으면 건너뜁니다(#171, 12/3 회의 안건 5-5)
  - VERI-002 빠진 약: 가이드 drugs[]의 prescription_item_id가 처방과 같은지
  - VERI-003 1차: has_public_data가 처방과 같은지, 공공데이터 없는 약에 설명 문장이 있는지, 출처 drug_id가 처방 약인지
  - VERI-004 ⓐⓑⓒⓓ (ⓑ 상표명은 drug_names 사전, NFR-014): LLM이 쓴 cautions·side_effects·see_doctor_if 문장만. easy_text(코드 틀)는 검사하지 않습니다
- kind="lifestyle" (#64): VERI-004만. LLM이 쓴 text·my_situation만 검사하고 source_text(공공데이터 원문)는 건너뜁니다.
  - 그 카드 source_text에 있는 약 이름은 ⓑ에서 허용 (#314 리뷰)
  - 금기 카드(is_contraindication)는 "의사·약사에게 알려 주세요" 안내가 있어야 함 (11/27 회의 안건 7)
  - 신장·간 주제 카드의 my_situation은 user_conditions에 그 질환이 있을 때만 (ⓒ)

규칙 위반은 예외 없이 passed: false로 돌려줍니다. 틀린 문장에는 item_checks에 "fallback"을 표시만 하고,
문장 바꾸기·카드 빼기는 가이드 생성 쪽이 7-1 비고 표대로 합니다. 약 단위 실패(item_id: null)는 코드 오류라
가이드 생성 쪽이 failed로 처리합니다(7-7).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from app.core import config
from app.services.guide_text import build_easy_text
from app.services.verify_rules import (
    CONDITION_ASSERTION,
    DOSE_NUMBER,
    NO_ASK_PROFESSIONAL,
    TOPIC_CONDITION_CODES,
    VERIFY_RULES_VERSION,
    allowed_drug_names,
    find_condition_assertions,
    find_dose_numbers,
    find_forbidden,
    find_unknown_drugs,
    has_ask_professional,
)

logger = logging.getLogger(__name__)

# 복약 가이드에서 LLM이 쓰는 칸 (7-1 medication.content.drugs[])
MEDICATION_SECTIONS: dict[str, tuple[str, ...]] = {
    "cautions": ("text",),
    "side_effects": ("symptom", "what_to_do"),
    "see_doctor_if": ("text",),
}
HOW_TO_TAKE_VALUES = ("dose_per_time", "times_per_day", "total_days")
LIFESTYLE_FIELDS = ("text", "my_situation")


class VerifyError(Exception):
    """검증 함수 내부 오류. 가이드 생성 쪽은 이 가이드를 failed로 처리합니다(명세 6장 에러)."""


class _GuideShapeError(Exception):
    """가이드 JSON 모양이 깨짐 → missing_value로 돌려줌."""

    def __init__(self, detail: str, *, item: Mapping[str, Any] | None = None):
        super().__init__(detail)
        self.detail = detail
        self.item = item


class _Rules:
    """한 번의 검사에서 같이 쓰는 값: 허용 약 이름(ⓑ)과 회원 기저질환(ⓒ)."""

    def __init__(
        self,
        drugs: Iterable[Mapping[str, Any]],
        user_conditions: list[str] | None,
        drug_names: frozenset[str] | None = None,
    ):
        self.allowed = allowed_drug_names(drugs)
        self.conditions = set(user_conditions or ())
        self.drug_names = drug_names

    def check_text(self, text: Any) -> list[tuple[str, str]]:
        """LLM이 쓴 문장 하나 → (type, detail) 목록. ⓐ → ⓑ → ⓒ → ⓓ 순서."""
        if not isinstance(text, str):
            return []
        found = [("forbidden", d) for d in find_forbidden(text)]
        found += [("unknown_drug", name) for name in find_unknown_drugs(text, self.allowed, self.drug_names)]
        if find_condition_assertions(text, self.conditions):
            found.append(("forbidden", CONDITION_ASSERTION))
        if find_dose_numbers(text):
            found.append(("forbidden", DOSE_NUMBER))
        return found

    def check_fields(self, item: Mapping[str, Any], fields: Iterable[str]) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        for field in fields:
            found += [f for f in self.check_text(item.get(field)) if f not in found]
        return found


def verify_guide(
    guide: dict,
    prescription: Mapping[str, Any],
    *,
    guide_id: int,
    kind: str = "medication",
    user_conditions: list[str] | None = None,
    drug_names: frozenset[str] | None = None,
) -> dict:
    """가이드 하나를 규칙으로 검사합니다. prescription은 get_confirmed_prescription() 반환값.

    drug_names는 load_drug_names()의 drugs 제품명 줄기(ⓑ 상표명). 없으면 상표명은 검사하지 않습니다.
    """
    started = time.perf_counter()
    try:
        rules = _Rules(prescription["drugs"], user_conditions, drug_names)
        if kind == "lifestyle":
            reasons = _check_lifestyle(guide, rules)
        elif kind == "medication":
            reasons = _check_medication(guide, prescription["drugs"], rules)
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


def _check_lifestyle(guide: Mapping[str, Any], rules: _Rules) -> list[dict[str, Any]]:
    reasons: list[dict[str, Any]] = []
    for item in _require_list(guide, "items"):
        if not isinstance(item, Mapping) or not item.get("item_id"):
            raise _GuideShapeError("item_id", item=item if isinstance(item, Mapping) else None)
        if not isinstance(item.get("text"), str) or not item["text"].strip():
            raise _GuideShapeError("text", item=item)

        found = rules.check_fields(item, LIFESTYLE_FIELDS)
        # 그 카드 source_text(공공데이터 원문)에 있는 약 이름은 ⓑ 허용 (#314 리뷰)
        source = [line for line in item.get("source_text") or () if isinstance(line, str)]
        found = [(t, d) for t, d in found if not (t == "unknown_drug" and any(d in line for line in source))]
        has_advice = any(t == "forbidden" and d not in (CONDITION_ASSERTION, DOSE_NUMBER) for t, d in found)
        if item.get("is_contraindication") and not has_advice and not has_ask_professional(item["text"]):
            found.append(("forbidden", NO_ASK_PROFESSIONAL))
        code = TOPIC_CONDITION_CODES.get(item.get("topic") or "")
        if code and code not in rules.conditions and item.get("my_situation"):
            if ("forbidden", CONDITION_ASSERTION) not in found:
                found.append(("forbidden", CONDITION_ASSERTION))
        reasons += [_reason(t, item, d) for t, d in found]
    return reasons


def _check_medication(
    guide: Mapping[str, Any], drugs: Iterable[Mapping[str, Any]], rules: _Rules
) -> list[dict[str, Any]]:
    prescribed = {d["prescription_item_id"]: d for d in drugs}
    reasons: list[dict[str, Any]] = []
    seen: set[int] = set()
    for entry in _require_list(guide, "drugs"):
        if not isinstance(entry, Mapping) or entry.get("prescription_item_id") is None:
            raise _GuideShapeError("prescription_item_id")
        rx = prescribed.get(entry["prescription_item_id"])
        if rx is None:  # VERI-002: 처방에 없는 약이 가이드에 있음
            reasons.append(_reason("missing_drug", entry, "처방에 없는 약"))
            continue
        seen.add(rx["prescription_item_id"])
        drug_keys = {"drug_name": rx["drug_name"], "prescription_item_id": rx["prescription_item_id"]}
        reasons += [_reason(t, drug_keys, d) for t, d in _check_drug_values(entry, rx)]
        reasons += _check_drug_items(entry, rx, drug_keys, rules)

    for pid, rx in prescribed.items():  # VERI-002: 처방 약이 가이드에 없음
        if pid not in seen:
            reasons.append(_reason("missing_drug", rx, "가이드에 없는 약"))
    return reasons


def _check_drug_values(entry: Mapping[str, Any], rx: Mapping[str, Any]) -> list[tuple[str, str]]:
    """약 단위 검사 VERI-001·VERI-003(has_public_data). 실패는 item_id 없이 돌려줍니다."""
    found: list[tuple[str, str]] = []
    how_to_take = entry.get("how_to_take")
    if how_to_take is not None:  # 없으면 건너뜀: 7-1 조회 때 채우는 칸 (#171)
        if not isinstance(how_to_take, Mapping):
            return [("missing_value", "how_to_take")]
        for key in HOW_TO_TAKE_VALUES:
            if key not in how_to_take:
                found.append(("missing_value", key))
            elif how_to_take[key] != rx[key]:
                found.append(("value_mismatch", key))
        if "easy_text" not in how_to_take:
            found.append(("missing_value", "easy_text"))
        elif how_to_take["easy_text"] != build_easy_text(rx):  # type: ignore[arg-type]
            found.append(("text_number_mismatch", "easy_text"))

    if "has_public_data" not in entry:
        found.append(("missing_value", "has_public_data"))
    elif entry["has_public_data"] != rx["has_public_data"]:
        found.append(("no_source", "has_public_data"))
    return found


def _check_drug_items(
    entry: Mapping[str, Any], rx: Mapping[str, Any], drug_keys: dict[str, Any], rules: _Rules
) -> list[dict[str, Any]]:
    """문장 단위 검사 VERI-003(출처)·VERI-004. 실패는 item_id를 채워 fallback 대상이 됩니다."""
    reasons: list[dict[str, Any]] = []
    for section, fields in MEDICATION_SECTIONS.items():
        for item in _require_list(entry, section):
            if not isinstance(item, Mapping) or not item.get("item_id"):
                raise _GuideShapeError(section, item=drug_keys)
            keyed = {**drug_keys, "item_id": item["item_id"]}
            if not rx["has_public_data"]:  # VERI-003: 근거 없는 약에 주의사항·부작용·병원 방문 문장
                reasons.append(_reason("no_source", keyed, "공공데이터 없는 약의 설명"))
                continue
            if any(src.get("drug_id") != rx["drug_id"] for src in item.get("sources") or []):
                reasons.append(_reason("no_source", keyed, "출처 drug_id"))
            reasons += [_reason(t, keyed, d) for t, d in rules.check_fields(item, fields)]
    return reasons


def _require_list(parent: Mapping[str, Any], key: str) -> Iterable[Any]:
    value = parent.get(key) if isinstance(parent, Mapping) else None
    if not isinstance(value, list):
        raise _GuideShapeError(key)
    return value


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
