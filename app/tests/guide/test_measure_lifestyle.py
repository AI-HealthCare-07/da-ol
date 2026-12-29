"""`scripts/llm/measure_lifestyle.py` (공용 처방 13건 생활습관 측정) — DB·Claude 없이 검증·대체 집계와 저장 모양을 확인합니다."""

import json
from typing import Any

from app.services.drug_names import build_drug_names
from app.services.lifestyle_guide import FALLBACK_CONTRA_TEXT
from app.tests.guide.test_verify_guide import PRESCRIPTION, card, lifestyle
from scripts.llm import measure_lifestyle as ml
from scripts.llm import measure_verify as mv

NAMES = build_drug_names(["판피린큐액", "판피린티정"])
SOURCE = {"drug_id": 1203, "name": "의약품 제품 허가정보: 가상캡슐", "data_fetched_at": "2026-11-20"}


def guide(*items: dict[str, Any]) -> dict[str, Any]:
    return {**lifestyle(*items), "sources": [SOURCE]}


def row(content: dict[str, Any] | None, *, profile: str = "full", run: int = 1, status: str | None = None) -> dict:
    return {
        "profile": profile,
        "case": 1,
        "run": run,
        "model": "claude-haiku-5-5",
        "topics": ["음주", "공통"],
        "user_conditions": [],
        "prescription": PRESCRIPTION,
        "content": content,
        "status": status,
        "latency_ms": 0,
    }


def mixed_guide() -> dict[str, Any]:
    contra = card("l1", text="술을 드시지 마세요.", is_contraindication=True)  # 의사·약사 안내 없는 금기 카드
    brand = card("l2", text="판피린과 함께 드시지 않는 게 좋아요.", my_situation=None)
    return guide(contra, brand, card("l3"))


def test_check_row_replaces_contra_card_and_removes_other_card():
    checked = ml.check_row(row(mixed_guide()), NAMES)

    assert checked["status"] == "대체"
    assert set(checked["item_checks"]) == {"l1", "l2"}
    final_items = checked["final"]["items"]
    assert [item["item_id"] for item in final_items] == ["l1", "l3"]  # 금기 아닌 l2 제외
    assert final_items[0]["text"] == FALLBACK_CONTRA_TEXT.format(topic="음주")
    assert ml.card_counts(checked) == (3, 1, 1)


def test_check_row_keeps_failed_status_and_marks_empty_guide():
    failed = ml.check_row(row(None, status="실패(형식)"), NAMES)
    empty = ml.check_row(row(guide()), NAMES)

    assert failed["status"] == "실패(형식)" and failed["item_checks"] == {}
    assert empty["status"] == "카드 없음"
    assert ml.card_counts(failed) == (0, 0, 0)


def test_summary_table_counts_status_cards_and_ratio_per_profile():
    rows = [
        ml.check_row(row(mixed_guide()), NAMES),
        ml.check_row(row(guide(card("l1")), run=2), NAMES),
        ml.check_row(row(guide(), profile="default"), NAMES),
    ]

    table = ml.summary_table(rows)

    assert "| `full` | 2 | 0 | 1 | 1 | 0 | 4 | 1 | 1 | 50% |" in table
    assert "| `default` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | - |" in table


def test_hit_lines_show_action_and_reason():
    lines = ml.hit_lines([ml.check_row(row(mixed_guide()), NAMES)])

    assert lines[0].startswith("- full case01 1회 `l1` 음주 대체 [forbidden: ")
    assert lines[1] == "- full case01 1회 `l2` 음주 제외 [unknown_drug: 판피린] 판피린과 함께 드시지 않는 게 좋아요."


def test_save_run_skips_guide_without_cards_and_is_readable_by_measure_verify(tmp_path):
    ml.save_run(tmp_path, ml.check_row(row(guide(), profile="default"), NAMES))
    ml.save_run(tmp_path, ml.check_row(row(mixed_guide()), NAMES))

    assert [p.name for p in tmp_path.glob("*.json")] == ["full_case01_1.json"]
    assert mv.load_runs(tmp_path) == [("full_case01_1", mixed_guide(), PRESCRIPTION, [])]
    assert json.loads((tmp_path / "full_case01_1.json").read_text(encoding="utf-8"))["model"] == "claude-haiku-5-5"


def test_user_conditions_follow_profile():
    assert ml.user_conditions(ml.PROFILES["full"]) == ["kidney", "liver"]
    assert ml.user_conditions(ml.PROFILES["default"]) == []
