"""모델 비교 스크립트 (`scripts/llm/compare_models.py`, 이슈#72)용 테스트입니다. DB·LLM 호출 없이 비용 계산, 출력 포맷, 재검증을 확인합니다."""

import json

import pytest

from app.models.enums import DrugDataSource
from app.services.medication_guide import MedicationDrug
from scripts.llm import compare_models
from scripts.llm.compare_models import (
    call_cost,
    case_sections,
    check_row,
    parse_efforts,
    replay,
    report,
    save_run,
    source_quotes,
    summary_table,
)

STOP = {"type": "forbidden", "item_id": "d1-c1", "detail": "복용 중단 권유 표현"}
UNKNOWN = {"type": "unknown_drug", "item_id": "d1-c1", "detail": "사이클로스포린"}


def row(model: str, status: str, fail_reasons: list[dict]) -> dict:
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
        "run": 1,
        "status": status,
        "content": content,
        "item_checks": {r["item_id"]: "fallback" for r in fail_reasons if r["item_id"]},
        "fail_reasons": fail_reasons,
        "input_tokens": 3000,
        "output_tokens": 1000,
        "latency_ms": 4000,
        "cost": call_cost(model, 3000, 1000),
    }


def test_call_cost_uses_price_per_million_tokens():
    assert call_cost("claude-haiku-5-5", 1_000_000, 0) == 0.10
    assert call_cost("claude-sonnet-5-5", 0, 1_000_000) == 10.00


def test_summary_table_counts_each_status_and_reason():
    rows = [
        row("claude-haiku-5-5", "통과", []),
        row("claude-haiku-5-5", "대체", [STOP, UNKNOWN]),
        row("claude-sonnet-5-5", "통과", []),
    ]
    table = summary_table(rows)
    assert (
        "| `claude-haiku-5-5` | 2 | 1 | 1 | 0 | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 3000 | 1000 | 4.0 | 4.0 | 0.0008 |" in table
    )
    assert (
        "| `claude-sonnet-5-5` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3000 | 1000 | 4.0 | 4.0 | 0.0160 |"
        in table
    )


def test_case_sections_marks_failed_sentence_with_reason():
    text = case_sections([row("claude-haiku-5-5", "대체", [STOP, UNKNOWN])])
    assert "`d1-c1` 어지러울 수 있어요. (검증 실패: 복용 중단 권유 표현, 처방에 없는 약 이름 '사이클로스포린')" in text
    assert "`d1-s1` 속쓰림 → 식후에 드세요." in text


def test_check_row_sets_status_from_fail_reasons(monkeypatch):
    def fake_verify(reasons):
        items = {r["item_id"]: "fallback" for r in reasons if r["item_id"]}
        return lambda *a, **k: {"item_checks": items, "fail_reasons": reasons}

    monkeypatch.setattr(compare_models, "verify_guide", fake_verify([STOP]))
    assert check_row(row("claude-haiku-5-5", None, []), {})["status"] == "대체"
    monkeypatch.setattr(compare_models, "verify_guide", fake_verify([{**STOP, "item_id": None}]))
    assert check_row(row("claude-haiku-5-5", None, []), {})["status"] == "실패(약 단위)"


def test_replay_rechecks_saved_json_without_llm(tmp_path, monkeypatch):
    monkeypatch.setattr(compare_models, "verify_guide", lambda *a, **k: {"item_checks": {}, "fail_reasons": []})
    failed = {**row("claude-haiku-5-5", "실패(api)", []), "content": None, "case": 2}
    save_run(tmp_path, failed, {"drugs": []})
    save_run(tmp_path, row("claude-haiku-5-5", "대체", [STOP]), {"drugs": []})

    saved = json.loads((tmp_path / "claude-haiku-5-5_case1_1.json").read_text(encoding="utf-8"))
    assert "fail_reasons" not in saved and saved["prescription"] == {"drugs": []}
    rows = replay(tmp_path)
    assert [(r["case"], r["status"]) for r in rows] == [(1, "통과"), (2, "실패(api)")]


def test_summary_table_shows_max_latency():
    slow = {**row("claude-haiku-5-5", "통과", []), "latency_ms": 31000}
    table = summary_table([row("claude-haiku-5-5", "통과", []), slow])
    assert "| 17.5 | 31.0 |" in table


def test_parse_efforts_defaults_to_low():
    models = ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert parse_efforts("", models) == {"claude-haiku-5-5": "low", "claude-sonnet-5-5": "low"}
    assert parse_efforts("claude-haiku-5-5=max,claude-sonnet-5-5=medium", models) == {
        "claude-haiku-5-5": "max",
        "claude-sonnet-5-5": "medium",
    }


@pytest.mark.parametrize("text", ["claude-haiku-5-5=highest", "claude-opus-5-5=max", "claude-haiku-5-5"])
def test_parse_efforts_rejects_wrong_value(text):
    with pytest.raises(SystemExit):
        parse_efforts(text, ["claude-haiku-5-5", "claude-sonnet-5-5"])


def test_report_header_shows_effort_and_max_tokens():
    rows = [
        {**row("claude-haiku-5-5", "통과", []), "effort": "max", "max_tokens": 16000},
        {**row("claude-sonnet-5-5", "통과", []), "effort": "medium", "max_tokens": 16000},
    ]
    assert "effort: claude-haiku-5-5=max, claude-sonnet-5-5=medium · max_tokens: 16000" in report(rows, "t")
    # effort가 없는 예전 기록은 low·4096으로 표시
    assert "effort: claude-haiku-5-5=low · max_tokens: 4096" in report([row("claude-haiku-5-5", "통과", [])], "t")


def test_source_quotes_pairs_item_with_cited_lines():
    # LLM이 적은 줄 번호가 문장과 맞는지 볼 수 있게 근거 줄을 기록에 남김. 없는 번호는 빈 글자
    d = MedicationDrug(
        prescription_item_id=1,
        drug_name="가상정",
        has_public_data=True,
        drug_id=1,
        data_source=DrugDataSource.EASY_DRUG,
        precautions="임부는 상의하십시오. 운전을 피하십시오.",
        side_effects="구역이 나타날 수 있습니다.",
    )
    llm_text = json.dumps(
        {
            "drugs": [
                {
                    "drug_no": "d1",
                    "cautions": [{"text": "운전은 피해 주세요.", "source_lines": [2]}],
                    "side_effects": [{"symptom": "구역", "what_to_do": "…", "source_lines": [9]}],
                    "see_doctor_if": [],
                }
            ]
        }
    )
    assert source_quotes([d], llm_text) == {"d1-c1": "운전을 피하십시오.", "d1-s1": ""}

    saved = {**row("claude-sonnet-5-5", "통과", []), "source_quotes": {"d1-c1": "1. 경고\n1) 어지러움"}}
    assert "    - 근거 줄: 1. 경고 / 1) 어지러움" in case_sections([saved])
