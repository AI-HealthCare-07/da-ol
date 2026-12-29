"""scripts/llm/measure_consistency.py (NFR-013 일관성 평가) — DB·Claude 없이 저장된 결과 모양으로 계산을 확인합니다."""

import json

from scripts.llm import measure_consistency as mc


def guide(*counts: list[int], text: str = "어지러울 수 있어요.") -> dict:
    """약마다 [cautions, side_effects, see_doctor_if] 개수만큼 문장을 채운 7-1 content."""
    drugs = []
    for no, (c, s, h) in enumerate(counts, start=1):
        drugs.append(
            {
                "cautions": [{"item_id": f"d{no}-c{k}", "text": text} for k in range(1, c + 1)],
                "side_effects": [
                    {"item_id": f"d{no}-s{k}", "symptom": "두통", "what_to_do": text} for k in range(1, s + 1)
                ],
                "see_doctor_if": [{"item_id": f"d{no}-h{k}", "text": text} for k in range(1, h + 1)],
            }
        )
    return {"drugs": drugs, "sources": []}


def test_shape_counts_items_per_drug():
    assert mc.shape(guide([2, 1, 0], [0, 0, 0])) == ((2, 1, 0), (0, 0, 0))


def test_structure_agreement_takes_most_common():
    a, b = guide([2, 1, 0]), guide([1, 1, 0])
    assert mc.structure_agreement([a, a, a, b, a]) == 4


def test_text_similarity_same_is_one():
    a = guide([2, 1, 1])
    assert mc.text_similarity([a, a]) == 1.0


def test_text_similarity_missing_item_counts_zero():
    assert mc.text_similarity([guide([1, 0, 0]), guide([0, 0, 0])]) == 0.0


def test_text_similarity_between_zero_and_one():
    sim = mc.text_similarity([guide([1, 0, 0]), guide([1, 0, 0], text="어지러울 수 있으니 조심해요.")])
    assert 0.0 < sim < 1.0


def row(run: int, content: dict, status: str = "통과") -> dict:
    return {"model": "claude-haiku-5-5", "case": 1, "run": run, "content": content, "status": status}


def test_report_marks_pass_at_80_percent():
    a, b = guide([2, 1, 0]), guide([1, 1, 0])
    rows = [row(1, a), row(2, a), row(3, a), row(4, b), row(5, a, status="실패(약 단위)")]
    md = mc.report({("claude-haiku-5-5", 1): rows}, "제목")
    assert "4/5" in md
    assert "충족" in md
    assert "| 4 |" in md  # 검증 통과 회차 (실패 1회 제외)


def test_report_marks_fail_below_80_percent():
    a, b = guide([2, 1, 0]), guide([1, 1, 0])
    md = mc.report({("m", 1): [row(1, a), row(2, b), row(3, a)]}, "제목")
    assert "2/3" in md
    assert "미달" in md


def test_group_runs_orders_by_run(tmp_path):
    for run in (3, 1, 2):
        (tmp_path / f"claude-haiku-5-5_case1_{run}.json").write_text(
            json.dumps(row(run, guide([1, 0, 0]))), encoding="utf-8"
        )

    groups = mc.group_runs(tmp_path)

    assert list(groups) == [("claude-haiku-5-5", 1)]
    assert [r["run"] for r in groups[("claude-haiku-5-5", 1)]] == [1, 2, 3]


def test_failed_generation_without_content_counts_as_mismatch():
    a = guide([1, 0, 0])
    none_row = {**row(2, a), "content": None, "status": "실패(api)"}
    md = mc.report({("m", 1): [row(1, a), none_row, row(3, a)]}, "제목")
    assert "2/3" in md
    assert mc.text_similarity([a, None]) == 0.0
