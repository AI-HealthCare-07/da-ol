"""ClaudeStructurer(app/services/structurer.py) 테스트. 실제 Claude는 부르지 않습니다(가짜 LlmClient)."""

import json
from dataclasses import replace
from pathlib import Path

import app.services.scan_service as sp
from app.core.llm.prompts import PARSE_DOCUMENT_V1, load_prompt_text
from app.dtos.scan import DocType
from app.models.enums import LlmPurpose
from app.services.clova_ocr import parse_clova_response
from app.services.structurer import (
    STRUCTURE_MAX_TOKENS,
    ClaudeStructurer,
    _strict,
    build_user_content,
    llm_document_schema,
)
from app.tests.scan.fakes import run

REAL = Path(__file__).parent / "fixtures" / "clova" / "real"


class FakeLlmClient:
    def __init__(self, text: str = '{"drugs": []}'):
        self.text, self.calls = text, []

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        return self.text


def masked_numbered(case: int) -> list[str]:
    data = json.loads((REAL / f"case{case:02d}.json").read_text(encoding="utf-8"))
    lines = sp.mask_lines([replace(ln, page_no=1) for ln in parse_clova_response(data)])  # run_scan_job과 같은 순서
    return [f"[{ln.ref}] {ln.text}" for ln in lines]


def test_structure_calls_client_with_parse_prompt():
    fake = FakeLlmClient('{"drugs": []}')
    out = run(ClaudeStructurer(fake).structure(["[p1-l0] 가"], DocType.PRESCRIPTION, user_id=7))
    assert out == '{"drugs": []}'
    call = fake.calls[0]
    assert call["purpose"] == LlmPurpose.PARSE
    assert call["prompt"] == PARSE_DOCUMENT_V1
    assert call["user_id"] == 7
    assert call["max_tokens"] == STRUCTURE_MAX_TOKENS == 4096
    assert call["json_schema"] == llm_document_schema()


def test_user_content_format():
    content = build_user_content(["[p1-l0] 가", "[p1-l1] 나"], DocType.PRESCRIPTION)
    assert content == "문서 종류: prescription\n\n[p1-l0] 가\n[p1-l1] 나"


def _objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for v in node.values():
            yield from _objects(v)
    elif isinstance(node, list):
        for v in node:
            yield from _objects(v)


def test_schema_is_strict():
    schema = llm_document_schema()
    objects = list(_objects(schema))
    assert len(objects) == 2  # 문서, 약
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])
    drug = schema["$defs"]["LlmDrug"]
    assert {"line_ref", "drug_name"} <= set(drug["required"])


def test_schema_output_validates_as_llm_document():
    sample = {
        "hospital_name": None,
        "prescribed_date": "2026-11-20",
        "drugs": [
            {
                "line_ref": "p1-l3",
                "drug_name": "가상정",
                "dose_text": None,
                "times_per_day": 3,
                "total_days": None,
                "instruction_text": None,
            }
        ],
    }
    assert sp.parse_llm_output(json.dumps(sample, ensure_ascii=False)).drugs[0].times_per_day == 3


def test_masked_lines_only_sent_case11():
    fake = FakeLlmClient()
    run(ClaudeStructurer(fake).structure(masked_numbered(11), DocType.PILL_ENVELOPE, user_id=1))
    assert "김다올" not in fake.calls[0]["user_content"]


def test_masked_lines_only_sent_case12():
    fake = FakeLlmClient()
    run(ClaudeStructurer(fake).structure(masked_numbered(12), DocType.PRESCRIPTION, user_id=1))
    sent = fake.calls[0]["user_content"]
    for value in ["김다올", "000101-3000000", "010-0000-0000", "0000-0000"]:
        assert value not in sent


def test_prompt_file_has_rules():
    text = load_prompt_text(PARSE_DOCUMENT_V1)
    for word in ["line_ref", "null", "YYYY-MM-DD"]:
        assert word in text


def test_strict_keeps_fields_named_title_or_description():
    from pydantic import BaseModel, Field

    class Item(BaseModel):
        title: str = Field(default="", description="칸 설명")
        description: str | None = None

    class Doc(BaseModel):
        default: int = 0
        items: list[Item]

    schema = _strict(Doc.model_json_schema())
    item = schema["$defs"]["Item"]
    assert set(item["properties"]) == {"title", "description"}
    assert item["required"] == ["title", "description"]
    assert "description" not in item["properties"]["title"]  # 스키마 키워드는 그대로 뺌
    assert "default" not in item["properties"]["title"]
    assert set(schema["properties"]) == {"default", "items"}
    assert schema["required"] == ["default", "items"]
    assert "title" not in schema
