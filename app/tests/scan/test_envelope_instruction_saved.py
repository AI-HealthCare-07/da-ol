"""약봉투 안내 줄(Case 11)을 저장된 응답만으로 확인 (#163, docs/ocr_field_accuracy.md 4-1).

Claude는 같은 입력에도 안내 줄을 통째로 넘기거나(시도 2-1) 줄여서 넘깁니다(2-2·저장된 fixture).
프롬프트가 아니라 표현 사전에서 머리말을 무시하므로, 어느 쪽이 와도 시간표가 같고 확인 요청이 꺼져야 합니다.
CLOVA·Claude는 부르지 않고 fixtures/clova/real/case11.json, fixtures/claude/case11.json만 씁니다.
"""

from datetime import date

import app.services.scan_service as sp
from app.dtos.prescription import DoseIn
from app.services.instruction_parser import RuleInstructionParser
from app.services.prescription_service import fill_default_meals
from app.tests.scan.test_structurer_saved import masked_lines, saved

START = date(2026, 11, 24)


def envelope_line() -> str:
    """OCR이 읽은 약봉투 안내 줄 원문 = 시도 2-1에서 Claude가 그대로 옮긴 글자."""
    (line,) = [ln.text for ln in masked_lines(11) if "복약안내" in ln.text]
    return line


def schedule(text: str, times: int) -> tuple[bool, list[tuple]]:
    d = RuleInstructionParser().parse(text, times, START)
    doses = [DoseIn(**{k: getattr(x, k) for k in DoseIn.model_fields if hasattr(x, k)}) for x in d.doses]
    filled = fill_default_meals(doses, times)
    return d.needs_confirm, [(x.meal, x.timing, x.offset_min) for x in sorted(filled, key=lambda x: x.dose_no)]


def test_full_line_has_header_words():
    line = envelope_line()
    assert "Dose Instructions" in line and "☑" in line


def test_full_and_short_instruction_give_same_schedule():
    drugs = sp.parse_llm_output(saved(11)["text"]).drugs
    assert drugs
    for drug in drugs:
        short = schedule(drug.instruction_text, drug.times_per_day)
        full = schedule(envelope_line(), drug.times_per_day)
        assert short[0] is False and full[0] is False, drug.drug_name
        assert full[1] == short[1], drug.drug_name
        assert len(full[1]) == 3
