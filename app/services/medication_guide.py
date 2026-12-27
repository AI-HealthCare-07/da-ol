"""복약 가이드 만들기 (API 명세서 7-1 medication, 7-7 처리 순서 3~4). 담당: AI B 유정

- build_drug_sources(drug): 약의 공공데이터에서 LLM에 보낼 주의사항·부작용·병원 갈 증상 원문을 고릅니다.
- split_side_effects(...): 약 상세(C-2)에 보여 줄 주의사항·부작용 원문을 나눕니다. 문단 나누기 규칙은 build_drug_sources()와 같고 자르지 않습니다.
- MedicationWriter.write(drugs): 약 목록을 프롬프트 guide_medication_v2와 함께 보내 설명 칸을 받습니다. 약이 많으면 나눠서 동시에 부릅니다.
- build_content(drugs, llm_text): LLM 응답(JSON 글자)을 7-1 medication.content 모양으로 만듭니다. 모양이 틀리면 MedicationFormatError.
- apply_fallbacks(content, drugs, item_checks): verify_guide()가 틀렸다고 표시한 문장을 7-1 비고 표대로 바꿉니다.

how_to_take(용량·횟수·복용 시각·easy_text)는 저장하지 않고 7-1 조회 때 get_confirmed_prescription() 값으로 채웁니다(명세 7-1 비고).
검증(verify_guide, 채민)과 guides 행 저장은 run_guide_generation()에서 합니다(12/04).
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from app.core.llm.client import LlmClient
from app.core.llm.prompts import GUIDE_MEDICATION_V2
from app.models.enums import DrugDataSource, LlmPurpose
from app.services.lifestyle_rules import SECTION_TITLE

# 복약 가이드는 Haiku를 effort high로 부름. low는 검사 통과 4/18, high는 17/18 (12/15·12/19 측정, guide_medication_v2)
MEDICATION_EFFORT = "high"
# 생각 토큰까지 포함한 상한. 약 2개에 8,000토큰 안팎을 써서 4,096이면 답이 잘림 (12/19 측정)
MEDICATION_MAX_TOKENS = 16000
# 호출 한 번의 제한(초). 약 2개에 최대 37.5초가 걸려 기본값(LLM_TIMEOUT_SEC 25초)으로는 모자람 (12/19 측정)
MEDICATION_CALL_TIMEOUT_SEC = 60.0

# LLM 호출 한 번에 넣는 약 수. 넘으면 나눠서 동시에 부름. Haiku high는 약 4개를 한 번에 부르면 52.7~66.6초이고
# 3번 중 1번은 max_tokens 16,000에서 답이 잘림. 2개는 22.1~34.9초로 잘리지 않음 (12/19 측정, guide_medication_v2)
MAX_DRUGS_PER_CALL = 2

# 복약 가이드 프롬프트. 작성기(MedicationWriter)와 캐시 키(guide_service, NFR-013)가 함께 참조하므로 버전은 여기서만 올림
MEDICATION_PROMPT = GUIDE_MEDICATION_V2

# 약 1개당 LLM 입력 원문 최대 길이 지정. 허가정보 주의사항이 중앙값 약 3,500자, 최대 5만 자에 달해 앞부분만 사용.
# 제한 시간(GUIDE_TIMEOUT) 이내 생성·검증 완료를 위한 조치 (7-1 비고).
MAX_SOURCE_CHARS = 3000

# 칸별 최대 항목 수 (프롬프트 기준 적용). 초과 출력 시 앞에서부터 제한된 개수만 반영.
MAX_ITEMS = {"cautions": 3, "side_effects": 3, "see_doctor_if": 2}

# 가이드 내용 규칙(이 파일의 항목 수·출처 이름·문장 자르기 등) 버전. 규칙을 바꾸면 올려야 같은 입력 캐시가 새로 만들어짐 (NFR-013)
MEDICATION_CONTENT_VERSION = "1"

# 검사에서 틀린 문장을 바꿀 고정 문구 (명세 7-1 비고 표)
FALLBACK_TEXT = "이 부분은 의사·약사에게 확인해 주세요"
FALLBACK_WHAT_TO_DO = "증상이 계속되면 의사·약사에게 알려 주세요"

# 출처 이름 앞부분 (명세 7-1 예시 "의약품개요정보(e약은요): 가상캡슐")
SOURCE_LABELS = {
    DrugDataSource.EASY_DRUG: "의약품개요정보(e약은요)",
    DrugDataSource.PERMIT: "의약품 제품 허가정보",
}

# 허가정보 주의사항 중 부작용 원문으로 사용할 문단
SIDE_EFFECT_SECTION = re.compile(r"이상반응|부작용")

# 병원 갈 증상 원문으로 사용할 줄 (복용 중지·즉시 진료 문구 포함, #171 리뷰 결정)
SEE_DOCTOR_LINE = re.compile(r"중지|즉시")
# '상의' 줄은 증상 문구가 같은 줄에 있을 때만 사용 (임부·수유부 상의 줄 제외, #171 재리뷰 결정)
CONSULT_LINE = re.compile(r"의사와 상의|의사 또는 약사와 상의")
SYMPTOM_WORD = re.compile(r"나타나|생기|증상")

# 주의사항 원문에서 제외할 문단 (과량투여 처치·보관·시험 결과처럼 복용자가 지킬 내용이 아닌 문단).
# 생활습관 규칙(SKIP_SECTION)과 달리 '기타' 문단은 유지 ("기타 이 약의 복용 시 주의할 사항"에 주의 내용 포함).
CAUTION_SKIP_SECTION = re.compile(r"이상반응|부작용|과량|보관|저장|임상검사|임상시험|약동학|약리|독성|동등성")


@dataclass(frozen=True)
class MedicationDrug:
    """처방 약 하나. 공공데이터와 일치하지 않은 약은 has_public_data=False이고 drug 칸이 비어 있습니다."""

    prescription_item_id: int
    drug_name: str
    has_public_data: bool
    drug_id: int | None = None
    data_source: DrugDataSource | None = None
    data_fetched_at: date | None = None
    precautions: str | None = None
    side_effects: str | None = None


@dataclass(frozen=True)
class DrugSources:
    """약 하나에서 LLM에 보낼 원문 3가지."""

    caution: str
    side_effect: str
    see_doctor: str


class MedicationFormatError(Exception):
    """LLM 응답이 약 목록과 맞지 않음(JSON이 아님, 약이 빠짐, 없는 drug_no). 부르는 쪽이 failed로 처리합니다."""


def _cut(text: str) -> str:
    """MAX_SOURCE_CHARS를 넘으면 줄 단위로 자릅니다(문장 중간에서 끊지 않게)."""
    if len(text) <= MAX_SOURCE_CHARS:
        return text
    kept: list[str] = []
    size = 0
    for line in text.splitlines():
        if size + len(line) + 1 > MAX_SOURCE_CHARS:
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(kept)


def _split_sections(text: str) -> list[tuple[str | None, list[str]]]:
    """허가정보 주의사항을 (문단 제목, 줄 목록)으로 나눕니다. 제목 줄은 lifestyle_rules와 같은 규칙으로 찾습니다."""
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        title = SECTION_TITLE.match(line)
        if title:
            sections.append((title.group(1).strip(), [line]))
        else:
            sections[-1][1].append(line)
    return sections


def _is_see_doctor_line(line: str) -> bool:
    """병원 갈 증상 원문으로 사용할 줄이면 True. '중지'·'즉시' 줄, 또는 증상 문구가 있는 '상의' 줄입니다."""
    if SEE_DOCTOR_LINE.search(line):
        return True
    return bool(CONSULT_LINE.search(line) and SYMPTOM_WORD.search(line))


def _permit_sections(precautions: str) -> list[tuple[str, list[str]]]:
    """허가정보 주의사항 문단을 ("side" | "skip" | "caution", 줄 목록)으로 나눕니다. 문단 순서는 원문 그대로입니다."""
    kinds: list[tuple[str, list[str]]] = []
    for title, lines in _split_sections(precautions):
        if title and SIDE_EFFECT_SECTION.search(title):
            kinds.append(("side", lines))
        elif title and CAUTION_SKIP_SECTION.search(title):
            kinds.append(("skip", lines))
        else:
            kinds.append(("caution", lines))
    return kinds


def _lines(sections: list[tuple[str, list[str]]], *kinds: str) -> list[str]:
    return [line for kind, lines in sections if kind in kinds for line in lines]


def build_drug_sources(drug: MedicationDrug) -> DrugSources:
    """주의사항·부작용·병원 갈 증상 원문.

    - e약은요: precautions와 side_effects를 그대로 씁니다.
    - 허가정보: side_effects 칸이 비어 있고 부작용이 주의사항 안 '이상반응' 문단에 있어서 문단으로 나눕니다.
      주의사항은 이상반응·과량투여·보관·약동학 같은 문단을 뺀 나머지(CAUTION_SKIP_SECTION)입니다.
    - 병원 갈 증상: 위 두 원문에서 _is_see_doctor_line()에 맞는 줄만 모읍니다.
    """
    precautions = drug.precautions or ""
    if drug.data_source != DrugDataSource.PERMIT:
        cautions = precautions.splitlines()
        side = (drug.side_effects or "").splitlines()
    else:
        sections = _permit_sections(precautions)
        cautions, side = _lines(sections, "caution"), _lines(sections, "side")
    see_doctor = [line for line in cautions + side if _is_see_doctor_line(line)]
    return DrugSources(_cut("\n".join(cautions)), _cut("\n".join(side)), _cut("\n".join(see_doctor)))


def split_side_effects(
    data_source: DrugDataSource | None, precautions: str | None, side_effects: str | None
) -> tuple[str, str]:
    """약 상세(C-2)에 보여 줄 (주의사항, 부작용) 원문.

    허가정보 약은 build_drug_sources()와 같은 규칙으로 '이상반응' 문단을 부작용으로 옮기고, 나머지 문단은 모두 주의사항에 남깁니다.
    화면에 전부 보여 줄 원문이라 MAX_SOURCE_CHARS로 자르지 않습니다. e약은요 약은 두 칸을 그대로 돌려줍니다.
    """
    if data_source != DrugDataSource.PERMIT:
        return precautions or "", side_effects or ""
    sections = _permit_sections(precautions or "")
    return "\n".join(_lines(sections, "caution", "skip")), "\n".join(_lines(sections, "side"))


def _drug_no(index: int) -> str:
    return f"d{index + 1}"


def build_user_content(drugs: list[MedicationDrug]) -> str:
    drug_list = []
    for index, drug in enumerate(drugs):
        if not drug.has_public_data:
            continue
        sources = build_drug_sources(drug)
        drug_list.append(
            {
                "drug_no": _drug_no(index),
                "drug_name": drug.drug_name,
                "caution_source": sources.caution,
                "side_effect_source": sources.side_effect,
                "see_doctor_source": sources.see_doctor,
            }
        )
    return "약 목록\n" + json.dumps(drug_list, ensure_ascii=False, indent=1)


def has_llm_target(drugs: list[MedicationDrug]) -> bool:
    """공공데이터가 있는 약이 하나라도 있어야 LLM을 부릅니다."""
    return any(drug.has_public_data for drug in drugs)


def split_for_calls(drugs: list[MedicationDrug]) -> list[list[MedicationDrug]]:
    """LLM 호출 한 번에 약이 MAX_DRUGS_PER_CALL개를 넘지 않게, 개수가 비슷한 묶음으로 나눕니다(5개면 1개·2개·2개).

    묶음마다 약 목록 길이는 그대로 두고 다른 묶음의 약만 LLM에 보내지 않게 표시합니다. 그래서 약 번호(d1, d2…)가 바뀌지 않습니다.
    """
    targets = [index for index, drug in enumerate(drugs) if drug.has_public_data]
    count = -(-len(targets) // MAX_DRUGS_PER_CALL)
    if count <= 1:
        return [drugs]
    groups = []
    for n in range(count):
        mine = set(targets[len(targets) * n // count : len(targets) * (n + 1) // count])
        groups.append([d if i in mine else replace(d, has_public_data=False) for i, d in enumerate(drugs)])
    return groups


def medication_schema() -> dict:
    """structured outputs 모양: {"drugs": [{"drug_no", "cautions", "side_effects", "see_doctor_if"}]}"""
    side_effect = {
        "type": "object",
        "properties": {"symptom": {"type": "string"}, "what_to_do": {"type": "string"}},
        "required": ["symptom", "what_to_do"],
        "additionalProperties": False,
    }
    drug = {
        "type": "object",
        "properties": {
            "drug_no": {"type": "string"},
            "cautions": {"type": "array", "items": {"type": "string"}},
            "side_effects": {"type": "array", "items": side_effect},
            "see_doctor_if": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["drug_no", "cautions", "side_effects", "see_doctor_if"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"drugs": {"type": "array", "items": drug}},
        "required": ["drugs"],
        "additionalProperties": False,
    }


def _read_llm_text(drugs: list[MedicationDrug], llm_text: str | None) -> dict[str, dict[str, Any]]:
    """LLM 응답을 {drug_no: 항목}으로. 공공데이터가 있는 약과 drug_no가 정확히 맞아야 합니다."""
    expected = {_drug_no(i) for i, d in enumerate(drugs) if d.has_public_data}
    if not expected:
        return {}
    try:
        written = {row["drug_no"]: row for row in json.loads(llm_text or "")["drugs"]}
    except (ValueError, KeyError, TypeError) as e:
        raise MedicationFormatError(type(e).__name__) from None
    if set(written) != expected:
        raise MedicationFormatError("drug_no mismatch")
    return written


def build_content(drugs: list[MedicationDrug], llm_text: str | None) -> dict[str, Any]:
    """7-1 medication.content (how_to_take 제외). item_id는 d{약 순서}-c/s/h{번호}, check는 검증 전이라 None."""
    written = _read_llm_text(drugs, llm_text)
    content_drugs: list[dict[str, Any]] = []
    sources: dict[int, dict[str, Any]] = {}
    for index, drug in enumerate(drugs):
        entry: dict[str, Any] = {
            "prescription_item_id": drug.prescription_item_id,
            "drug_name": drug.drug_name,
            "has_public_data": drug.has_public_data,
            "cautions": [],
            "side_effects": [],
            "see_doctor_if": [],
        }
        content_drugs.append(entry)
        # 공공데이터 없는 약은 화면에 복용 방법과 "이 약은 안내 정보가 없어요"만 표시
        if not drug.has_public_data:
            continue
        no = _drug_no(index)
        row = written[no]
        source = {"drug_id": drug.drug_id, "name": f"{SOURCE_LABELS[drug.data_source]}: {drug.drug_name}"}  # type: ignore[index]
        for k, text in enumerate(row["cautions"][: MAX_ITEMS["cautions"]], start=1):
            entry["cautions"].append({"item_id": f"{no}-c{k}", "text": text, "sources": [source], "check": None})
        for k, item in enumerate(row["side_effects"][: MAX_ITEMS["side_effects"]], start=1):
            entry["side_effects"].append(
                {
                    "item_id": f"{no}-s{k}",
                    "symptom": item["symptom"],
                    "what_to_do": item["what_to_do"],
                    "sources": [source],
                    "check": None,
                }
            )
        # 병원 갈 증상 원문이 없으면 LLM 응답과 무관하게 빈 목록 처리 (#171 리뷰)
        see_doctor = row["see_doctor_if"] if build_drug_sources(drug).see_doctor else []
        for k, text in enumerate(see_doctor[: MAX_ITEMS["see_doctor_if"]], start=1):
            entry["see_doctor_if"].append({"item_id": f"{no}-h{k}", "text": text, "sources": [source], "check": None})
        # 실제 문장에 사용한 근거만 출처에 포함 (GUIDE-003)
        if entry["cautions"] or entry["side_effects"] or entry["see_doctor_if"]:
            sources.setdefault(drug.drug_id, {**source, "data_fetched_at": drug.data_fetched_at.isoformat()})  # type: ignore[arg-type,union-attr]
    return {"drugs": content_drugs, "sources": list(sources.values())}


def _replace_first(
    items: list[dict[str, Any]], item_checks: dict[str, str], fallback: dict[str, str]
) -> list[dict[str, Any]]:
    """필드 내 검증에 걸린 항목 중 첫 번째 항목만 대체 문장으로 바꾸고, 이후 걸린 항목은 제거합니다."""
    kept = []
    replaced = False
    for item in items:
        if item["item_id"] not in item_checks:
            kept.append(item)
        elif not replaced:
            kept.append({**item, **fallback, "check": "fallback"})
            replaced = True
    return kept


def apply_fallbacks(
    content: dict[str, Any], drugs: list[MedicationDrug], item_checks: dict[str, str]
) -> dict[str, Any]:
    """`verify_guide()` 검증을 통과하지 못한 항목(`item_checks`)을 명세 7-1 비고 표 기준에 따라 대체하고, `check` 값을 `"fallback"`으로 갱신합니다.

    - `cautions`: 주의사항 원문 / `side_effects`: 부작용 원문 + 고정 대처 문구 / `see_doctor_if`: 고정 문구
    - 원문이 비어 있는 경우 기본 고정 문구를 적용합니다. 원문 데이터는 LLM 호출 시 전달한 것과 동일한 `build_drug_sources()` 반환값을 사용합니다.
    - 한 약의 같은 칸에서 여러 항목이 걸리면 처음 항목만 바꾸고 나머지는 뺍니다. 바꾼 문장에 원문 전체가 들어가 있어서, 같은 글이 반복되지 않게 하기 위함입니다.
    - `content`는 `build_content()`가 `drugs` 순서대로 생성한 결과이므로, 두 목록을 동일 순서로 매핑해 처리합니다.
    """
    for drug, entry in zip(drugs, content["drugs"], strict=True):
        sources = build_drug_sources(drug)
        entry["cautions"] = _replace_first(entry["cautions"], item_checks, {"text": sources.caution or FALLBACK_TEXT})
        entry["side_effects"] = _replace_first(
            entry["side_effects"],
            item_checks,
            {"symptom": sources.side_effect or FALLBACK_TEXT, "what_to_do": FALLBACK_WHAT_TO_DO},
        )
        entry["see_doctor_if"] = _replace_first(entry["see_doctor_if"], item_checks, {"text": FALLBACK_TEXT})
    return content


class MedicationWriter:
    def __init__(
        self,
        client: LlmClient,
        *,
        effort: str = MEDICATION_EFFORT,
        max_tokens: int = MEDICATION_MAX_TOKENS,
        timeout: float = MEDICATION_CALL_TIMEOUT_SEC,
    ):
        """effort·max_tokens·timeout은 모델 비교 스크립트(이슈 #72)에서만 변경합니다. 앱은 기본값을 사용합니다."""
        self._client = client
        self._effort = effort
        self._max_tokens = max_tokens
        self._timeout = timeout

    async def write(self, drugs: list[MedicationDrug], *, user_id: int | None) -> str | None:
        """공공데이터가 있는 약이 없으면 LLM을 부르지 않고 None을 돌려줍니다.

        약이 많으면 split_for_calls() 묶음마다 동시에 부르고 응답을 하나로 합칩니다. 하나라도 실패하면 전체를 실패로 봅니다.
        """
        if not has_llm_target(drugs):
            return None
        groups = split_for_calls(drugs)
        if len(groups) == 1:
            return await self._call(drugs, user_id=user_id)
        tasks = [asyncio.create_task(self._call(group, user_id=user_id)) for group in groups]
        try:
            texts = await asyncio.gather(*tasks)
        finally:
            for task in tasks:  # 한 묶음이 실패하면 나머지 호출도 멈춤 (이미 끝난 호출에는 영향 없음)
                task.cancel()
        rows = [row for group, text in zip(groups, texts, strict=True) for row in _read_llm_text(group, text).values()]
        return json.dumps({"drugs": rows}, ensure_ascii=False)

    async def _call(self, drugs: list[MedicationDrug], *, user_id: int | None) -> str:
        return await self._client.complete(
            purpose=LlmPurpose.GUIDE,
            prompt=MEDICATION_PROMPT,
            user_content=build_user_content(drugs),
            user_id=user_id,
            max_tokens=self._max_tokens,
            json_schema=medication_schema(),
            effort=self._effort,
            timeout=self._timeout,
        )
