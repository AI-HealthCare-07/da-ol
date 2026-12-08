"""모델 비교 스크립트 (`scripts/llm/compare_models.py`, 이슈#72)용 테스트입니다. DB·LLM 호출 없이 비용 계산과 출력 포맷을 확인합니다."""

from scripts.llm.compare_models import call_cost, case_sections, summary_table


def row(model: str, status: str, item_checks: dict[str, str]) -> dict:
    content = {
        "drugs": [
            {
                "drug_name": "가상정",
                "cautions": [{"item_id": "d1-c1", "text": "어지러울 수 있어요."}],
                "side_effects": [{"item_id": "d1-s1", "symptom": "속쓰림", "what_to_do": "식후에 드세요."}],
                "see_doctor_if": [],
            }
        ]
    }
    return {
        "model": model,
        "case": 1,
        "status": status,
        "content": content,
        "item_checks": item_checks,
        "input_tokens": 3000,
        "output_tokens": 1000,
        "latency_ms": 4000,
        "cost": call_cost(model, 3000, 1000),
    }


def test_call_cost_uses_price_per_million_tokens():
    assert call_cost("claude-haiku-5-5", 1_000_000, 0) == 0.10
    assert call_cost("claude-sonnet-5-5", 0, 1_000_000) == 10.00


def test_summary_table_counts_each_status():
    rows = [
        row("claude-haiku-5-5", "통과", {}),
        row("claude-haiku-5-5", "대체", {"d1-c1": "fallback"}),
        row("claude-sonnet-5-5", "통과", {}),
    ]
    table = summary_table(rows)
    assert "| `claude-haiku-5-5` | 2 | 1 | 1 | 0 | 1 | 3000 | 1000 | 4.0 | 0.0008 |" in table
    assert "| `claude-sonnet-5-5` | 1 | 1 | 0 | 0 | 0 | 3000 | 1000 | 4.0 | 0.0160 |" in table


def test_case_sections_marks_failed_sentence():
    text = case_sections([row("claude-haiku-5-5", "대체", {"d1-c1": "fallback"})])
    assert "`d1-c1` 어지러울 수 있어요. (검증 실패)" in text
    assert "`d1-s1` 속쓰림 → 식후에 드세요." in text
