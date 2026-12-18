"""복약 가이드 만들기 (API 명세서 7-1 medication, 7-7 처리 순서 3~4). 담당: AI B 유정

- build_drug_sources(drug): 약의 공공데이터에서 LLM에 보낼 주의사항·부작용·병원 갈 증상 원문을 고릅니다.
- split_side_effects(...): 약 상세(C-2)에 보여 줄 주의사항·부작용 원문을 나눕니다. 문단 나누기 규칙은 build_drug_sources()와 같고 자르지 않습니다.
- MedicationWriter.write(drugs): 약 목록을 프롬프트 guide_medication_v5와 함께 보내 설명 칸을 받습니다. 약이 많으면 나눠서 동시에 부릅니다.
- build_content(drugs, llm_text): LLM 응답(JSON 글자)을 7-1 medication.content 모양으로 만듭니다. 모양이 틀리면 MedicationFormatError.
- read_source_lines(drugs, llm_text): LLM이 문장마다 적은 근거 원문 줄 번호를 item_id별로 읽습니다.
- apply_fallbacks(content, drugs, item_checks, source_lines): verify_guide()가 틀렸다고 표시한 문장을 7-1 비고 표대로(근거 원문 줄로) 바꿉니다.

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
from app.core.llm.prompts import GUIDE_MEDICATION_V5
from app.models.enums import DrugDataSource, LlmPurpose
from app.services.lifestyle_rules import SECTION_TITLE

MEDICATION_MAX_TOKENS = 4096

# LLM 호출 한 번에 넣는 약 수. 넘으면 나눠서 동시에 부름. 약 8개를 한 번에 부르면 19.8~23.9초·최대 4,015토큰으로
# 호출 제한(LLM_TIMEOUT_SEC 25초, 4,096토큰)에 거의 닿음 (12/18 측정, guide_medication_v2 Sonnet low 3번).
# 근거 줄 번호를 쓰는 v3부터는 약마다 출력이 약 20% 늘어 5개에서 4개로 줄임 (v3 약 4개 최대 16.8초)
MAX_DRUGS_PER_CALL = 4

# 복약 가이드 프롬프트. 작성기(MedicationWriter)와 캐시 키(guide_service, NFR-013)가 함께 참조하므로 버전은 여기서만 올림
MEDICATION_PROMPT = GUIDE_MEDICATION_V5

# 약 1개당 LLM 입력 원문 최대 길이 지정. 허가정보 주의사항이 중앙값 약 3,500자, 최대 5만 자에 달해 앞부분만 사용.
# 30초 이내 생성·검증 완료를 위한 조치 (7-1 비고).
MAX_SOURCE_CHARS = 3000

# 칸별 최대 항목 수 (프롬프트 기준 적용). 초과 출력 시 앞에서부터 제한된 개수만 반영.
MAX_ITEMS = {"cautions": 3, "side_effects": 3, "see_doctor_if": 2}

# 가이드 내용 규칙(이 파일의 항목 수·출처 이름·문장 자르기 등) 버전. 규칙을 바꾸면 올려야 같은 입력 캐시가 새로 만들어짐 (NFR-013)
MEDICATION_CONTENT_VERSION = "2"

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

# 한 줄에 문장이 여러 개인 원문(e약은요)을 문장으로 나누는 곳. "가. 제목" 같은 번호는 나누지 않음
SENTENCE_END = re.compile(r"(?<=[가-힣]{2}\.)\s+")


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


@dataclass(frozen=True)
class SourceLine:
    """번호를 붙여 LLM에 보내는 원문 한 줄. title은 그 줄이 속한 문단 제목입니다(제목 줄은 자기 자신)."""

    title: str | None
    text: str


def source_lines_of(text: str) -> list[SourceLine]:
    """원문을 번호 붙일 줄로 나눕니다. 번호는 1부터이고, LLM에 보낼 때와 걸린 문장을 바꿀 때 같은 결과를 씁니다."""
    result: list[SourceLine] = []
    for title, lines in _split_sections(text):
        heading = lines[0] if title and lines else None
        for line in lines:
            parts = [line] if line == heading else SENTENCE_END.split(line)
            result += [SourceLine(heading, part) for part in parts]
    return result


def _numbered(text: str) -> str:
    return "\n".join(f"[{no}] {line.text}" for no, line in enumerate(source_lines_of(text), start=1))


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
                "caution_source": _numbered(sources.caution),
                "side_effect_source": _numbered(sources.side_effect),
                "see_doctor_source": sources.see_doctor,
            }
        )
    return "약 목록\n" + json.dumps(drug_list, ensure_ascii=False, indent=1)


def has_llm_target(drugs: list[MedicationDrug]) -> bool:
    """공공데이터가 있는 약이 하나라도 있어야 LLM을 부릅니다."""
    return any(drug.has_public_data for drug in drugs)


def split_for_calls(drugs: list[MedicationDrug]) -> list[list[MedicationDrug]]:
    """LLM 호출 한 번에 약이 MAX_DRUGS_PER_CALL개를 넘지 않게, 개수가 비슷한 묶음으로 나눕니다(8개면 4개·4개).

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
    """structured outputs 모양: {"drugs": [{"drug_no", "cautions", "side_effects", "see_doctor_if"}]}

    cautions·side_effects 항목의 source_lines는 근거로 쓴 원문 줄 번호입니다(걸린 문장을 바꿀 때만 쓰고 저장하지 않음).
    """
    source_lines = {"type": "array", "items": {"type": "integer"}}
    caution = {
        "type": "object",
        "properties": {"text": {"type": "string"}, "source_lines": source_lines},
        "required": ["text", "source_lines"],
        "additionalProperties": False,
    }
    side_effect = {
        "type": "object",
        "properties": {
            "symptom": {"type": "string"},
            "what_to_do": {"type": "string"},
            "source_lines": source_lines,
        },
        "required": ["symptom", "what_to_do", "source_lines"],
        "additionalProperties": False,
    }
    drug = {
        "type": "object",
        "properties": {
            "drug_no": {"type": "string"},
            "cautions": {"type": "array", "items": caution},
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


def _caution_text(item: str | dict[str, Any]) -> str:
    """주의할 점 문장. v2까지 저장해 둔 응답(측정 기록·fixture)은 항목이 글자라 그대로 씁니다."""
    return item if isinstance(item, str) else item["text"]


def read_source_lines(drugs: list[MedicationDrug], llm_text: str | None) -> dict[str, list[int]]:
    """{item_id: 근거 원문 줄 번호}. item_id는 build_content()와 같은 규칙입니다. 번호가 맞는지는 apply_fallbacks()가 봅니다."""
    found: dict[str, list[int]] = {}
    for no, row in _read_llm_text(drugs, llm_text).items():
        for key, letter in (("cautions", "c"), ("side_effects", "s")):
            for k, item in enumerate(row[key][: MAX_ITEMS[key]], start=1):
                if isinstance(item, dict):
                    found[f"{no}-{letter}{k}"] = item.get("source_lines", [])
    return found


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
        for k, item in enumerate(row["cautions"][: MAX_ITEMS["cautions"]], start=1):
            entry["cautions"].append(
                {"item_id": f"{no}-c{k}", "text": _caution_text(item), "sources": [source], "check": None}
            )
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


def quote_lines(lines: list[SourceLine], numbers: list[int], used: set[int] | None = None) -> str:
    """근거 줄을 원문 순서대로 잇습니다. 줄만 보면 뜻이 빠지는 경우("중증의 간장애 환자")가 있어 문단 제목을 앞에 붙입니다.

    이미 보여 준 줄(used)과 없는 번호는 빼고, 제목 말고 남는 줄이 없으면 빈 글자를 돌려줍니다.
    """
    used = set() if used is None else used
    quoted: list[str] = []
    title = None
    for no in sorted(set(numbers) - used):
        if not 1 <= no <= len(lines) or lines[no - 1].text == lines[no - 1].title:
            continue
        line = lines[no - 1]
        if line.title and line.title != title:
            quoted.append(line.title)
        title = line.title
        quoted.append(line.text)
        used.add(no)
    return "\n".join(quoted)


def _replace_items(
    items: list[dict[str, Any]],
    item_checks: dict[str, str],
    *,
    text_key: str,
    source: str = "",
    source_lines: dict[str, list[int]] | None = None,
    extra: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """검증에 걸린 항목을 그 문장의 근거 원문 줄로 바꿉니다.

    근거 줄을 모르면 고정 문구를 쓰고, 근거 줄이 앞에서 모두 나왔거나 고정 문구가 이미 있으면 그 항목은 뺍니다(같은 글 반복 방지).
    """
    lines = source_lines_of(source)
    used: set[int] = set()
    fixed = False
    kept = []
    for item in items:
        if item["item_id"] not in item_checks:
            kept.append(item)
            continue
        numbers = (source_lines or {}).get(item["item_id"], [])
        repeated = bool(used & set(numbers))
        text = quote_lines(lines, numbers, used)
        if not text:
            if repeated or fixed:
                continue
            text, fixed = FALLBACK_TEXT, True
        kept.append({**item, text_key: text, **(extra or {}), "check": "fallback"})
    return kept


def apply_fallbacks(
    content: dict[str, Any],
    drugs: list[MedicationDrug],
    item_checks: dict[str, str],
    source_lines: dict[str, list[int]],
) -> dict[str, Any]:
    """`verify_guide()` 검증을 통과하지 못한 항목(`item_checks`)을 명세 7-1 비고 표 기준에 따라 대체하고, `check` 값을 `"fallback"`으로 갱신합니다.

    - `cautions`: 그 문장의 근거 주의사항 줄 / `side_effects`: 그 문장의 근거 부작용 줄 + 고정 대처 문구 / `see_doctor_if`: 고정 문구
    - 근거 줄은 `read_source_lines()` 번호로 찾습니다. 번호가 없거나 원문에 없는 번호면 고정 문구를 씁니다.
    - 원문은 LLM 호출 시 전달한 것과 동일한 `build_drug_sources()` 반환값입니다.
    - `content`는 `build_content()`가 `drugs` 순서대로 생성한 결과이므로, 두 목록을 동일 순서로 매핑해 처리합니다.
    """
    for drug, entry in zip(drugs, content["drugs"], strict=True):
        sources = build_drug_sources(drug)
        entry["cautions"] = _replace_items(
            entry["cautions"], item_checks, text_key="text", source=sources.caution, source_lines=source_lines
        )
        entry["side_effects"] = _replace_items(
            entry["side_effects"],
            item_checks,
            text_key="symptom",
            source=sources.side_effect,
            source_lines=source_lines,
            extra={"what_to_do": FALLBACK_WHAT_TO_DO},
        )
        entry["see_doctor_if"] = _replace_items(entry["see_doctor_if"], item_checks, text_key="text")
    return content


class MedicationWriter:
    def __init__(self, client: LlmClient, *, effort: str = "low", max_tokens: int = MEDICATION_MAX_TOKENS):
        """effort·max_tokens는 모델 비교 스크립트(이슈 #72)에서만 변경합니다. 앱은 기본값을 사용합니다."""
        self._client = client
        self._effort = effort
        self._max_tokens = max_tokens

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
        )
