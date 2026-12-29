"""저장해 둔 실제 Claude 응답(fixtures/claude, 테스트 처방 = 가상 데이터)으로 확인하는 테스트.

응답은 scripts/llm/record_structurer.py로 받습니다. CI에서는 Claude를 부르지 않고 이 응답만 씁니다.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

import app.services.scan_service as sp
from app.services.clova_ocr import parse_clova_response
from app.tests.scan.fakes import FakeCatalog, FakeInstructions, run
from app.tests.scan.test_clova_real import EXPECTED_DRUGS

HERE = Path(__file__).parent / "fixtures"
CASES = sorted(EXPECTED_DRUGS)


def saved(case: int) -> dict:
    return json.loads((HERE / "claude" / f"case{case:02d}.json").read_text(encoding="utf-8"))


def masked_lines(case: int) -> list[sp.OcrLine]:
    data = json.loads((HERE / "clova" / "real" / f"case{case:02d}.json").read_text(encoding="utf-8"))
    return sp.mask_lines([replace(ln, page_no=1) for ln in parse_clova_response(data)])


def nospace(s: str) -> str:
    return "".join(s.split())


@pytest.mark.parametrize("case", CASES)
def test_saved_response_parses(case):
    assert sp.parse_llm_output(saved(case)["text"]).drugs


@pytest.mark.parametrize("case", CASES)
def test_saved_response_drops_nothing(case):
    _, dropped = sp.drop_drugs_not_in_lines(sp.parse_llm_output(saved(case)["text"]), masked_lines(case))
    assert dropped == 0


@pytest.mark.parametrize("case", CASES)
def test_saved_response_expected_drugs(case):
    kept, _ = sp.drop_drugs_not_in_lines(sp.parse_llm_output(saved(case)["text"]), masked_lines(case))
    names = [nospace(d.drug_name) for d in kept.drugs]
    for drug in EXPECTED_DRUGS[case]:
        assert any(drug in n for n in names), drug


@pytest.mark.parametrize("case", CASES)
def test_saved_response_assembles(case):
    lines = masked_lines(case)
    kept, _ = sp.drop_drugs_not_in_lines(sp.parse_llm_output(saved(case)["text"]), lines)
    parsed = run(
        sp.assemble_parsed_result(
            kept, lines, today=sp.date(2026, 12, 1), catalog=FakeCatalog(), instructions=FakeInstructions()
        )
    )
    assert len(parsed["drugs"]) == len(kept.drugs)


@pytest.mark.parametrize("case", CASES)
def test_saved_response_has_no_request_body(case):
    assert set(saved(case)) == {"case", "doc_type", "prompt", "model", "text"}
