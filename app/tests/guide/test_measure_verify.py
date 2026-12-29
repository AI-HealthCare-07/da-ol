"""scripts/llm/measure_verify.py (NFR-014 평가) — DB·Claude 없이 가상 가이드로 오류 넣기와 집계를 확인합니다."""

import json

from app.services.drug_names import build_drug_names
from app.tests.guide.test_verify_guide import PRESCRIPTION, card, lifestyle
from app.tests.guide.test_verify_guide_medication import (
    AMLO,
    NODATA,
    confirmed_drug,
    guide_drug,
    medication,
    prescription,
)
from scripts.llm import measure_verify as mv

NAMES = build_drug_names(["타이레놀정500mg", "판피린큐액", "판피린티정"])


def test_fake_drug_sentence_picks_josa():
    assert mv.fake_drug_sentence("타이레놀", "{name}{eul} 드세요.") == "타이레놀을 드세요."
    assert mv.fake_drug_sentence("판피린", "{name}{gwa} 함께") == "판피린과 함께"
    assert mv.fake_drug_sentence("홍삼", "{name}{eul}") == "홍삼을"
    assert mv.fake_drug_sentence("베아제", "{name}{eul}") == "베아제를"


def test_injections_cover_three_groups_and_skip_prescribed_names():
    metformin = confirmed_drug(504, "다이아벡스정500밀리그램", drug_id=1301, ingredient="메트포르민염산염")
    rx = prescription(AMLO, metformin)
    guide = medication(guide_drug(1, AMLO), guide_drug(2, metformin))

    rows = list(mv.injections(guide, rx))

    groups = {group for group, _, _ in rows}
    assert groups == {"가짜 약", "틀린 용량", "누락"}
    assert sum(group == "누락" for group, _, _ in rows) == 2
    labels = [label for _, label, _ in rows]
    assert not any(label.startswith("메트포르민") for label in labels)  # 처방 약 성분은 오류가 아님
    assert any(label.startswith("로수바스타틴") for label in labels)
    assert guide["drugs"][0]["cautions"] == []  # 원래 가이드는 바뀌지 않음


def test_measure_counts_caught_and_lists_misses():
    rx = prescription(AMLO, NODATA)
    guide = medication(guide_drug(1, AMLO), guide_drug(2, NODATA))

    result = mv.measure([("case", guide, rx, [])], NAMES)

    assert result["base"] == 1
    assert result["tallies"]["틀린 용량"].caught == result["tallies"]["틀린 용량"].total
    assert result["tallies"]["누락"].caught == 2
    missed = result["tallies"]["가짜 약"].missed
    assert "case: 타이레놀 (cautions)" not in missed  # 사전에 있는 상표명은 잡음
    assert any("게보린" in m for m in missed)  # 이 테스트 사전에는 없음
    assert result["max_ms"] < 5000  # NFR-014: 1건 5초 이내
    assert "| **전체** |" in mv.report(result)


def test_guide_that_fails_already_is_not_used_as_base():
    rx = prescription(AMLO)
    guide = medication(guide_drug(1, AMLO, cautions=["타이레놀을 같이 드셔도 괜찮아요."]))

    result = mv.measure([("case", guide, rx, [])], NAMES)

    assert result["base"] == 0
    assert result["new_hits"] == ["case: [타이레놀] 타이레놀을 같이 드셔도 괜찮아요."]


def test_unseen_brands_are_fixed_and_skip_known_brands():
    names = build_drug_names(["타이레놀정500mg", "판피린큐액", "판피린티정", "가상정1mg", "다올캡슐"])

    picked = mv.unseen_brands(names, k=2)

    assert picked == mv.unseen_brands(names, k=2)  # 같은 시드면 같은 이름
    assert len(picked) == 2
    assert not any(b in p or p in b for p in picked for b in mv.FAKE_BRANDS)


def test_unseen_brands_are_counted_apart_from_total():
    rx = prescription(AMLO)
    guide = medication(guide_drug(1, AMLO))
    names = build_drug_names(["가상다올정1mg", "타이레놀정500mg"])

    with_unseen = mv.measure([("case", guide, rx, [])], names, ["가상다올"])
    without = mv.measure([("case", guide, rx, [])], names)

    assert with_unseen["unseen_tally"].total == 3 and with_unseen["unseen_tally"].caught == 3
    assert with_unseen["total"] == without["total"]  # 전체 비율에는 넣지 않음
    assert mv.UNSEEN_GROUP in mv.report(with_unseen)


# ── 생활습관 저장 가이드 (#224 후속): 오류 넣기 없이 걸린 카드만 봅니다 ──


def test_load_runs_reads_user_conditions_and_defaults_to_empty(tmp_path):
    rx = {"prescription_id": 1, "user_id": 1, "drugs": []}
    life = {"content": {"items": []}, "prescription": rx, "user_conditions": ["kidney"]}
    med = {"content": {"drugs": []}, "prescription": rx}
    (tmp_path / "case01_r1.json").write_text(json.dumps(life), encoding="utf-8")
    (tmp_path / "case02_r1.json").write_text(json.dumps(med), encoding="utf-8")

    rows = mv.load_runs(tmp_path)

    assert rows == [
        ("case01_r1", {"items": []}, rx, ["kidney"]),
        ("case02_r1", {"drugs": []}, rx, []),
    ]


def kidney_guide() -> dict:
    return lifestyle(card(topic="신장", my_situation="건강 프로필에 신장 질환이 있어서 알려 드려요."), topics=["신장"])


def test_lifestyle_guide_is_checked_with_user_conditions_and_not_injected():
    with_kidney = mv.measure([("case", kidney_guide(), PRESCRIPTION, ["kidney"])], NAMES)
    without = mv.measure([("case", kidney_guide(), PRESCRIPTION, [])], NAMES)

    assert with_kidney["life_guides"] == 1 and with_kidney["life_passed"] == 1
    assert without["life_passed"] == 0  # 신장 질환이 없는데 '신장 질환이 있어서'라고 단정 (VERI-004 ⓒ)
    assert with_kidney["guides"] == 0 and with_kidney["base"] == 0 and with_kidney["total"] == 0  # 오류 넣기 없음


def test_lifestyle_failed_cards_list_reasons_and_mark_dictionary_words():
    brand = card("l1", text="판피린과 함께 드시지 않는 게 좋아요.", my_situation=None)
    guide = lifestyle(brand, card("l2"), card("l3", topic="신장", my_situation="신장 질환이 있어서 알려 드려요."))

    result = mv.measure([("case", guide, PRESCRIPTION, [])], NAMES)

    assert result["life_hits"] == [
        "case: l1 [unknown_drug: 판피린 (사전)] 판피린과 함께 드시지 않는 게 좋아요.",
        "case: l3 [forbidden: 질환 단정 표현] 이 약을 드시는 동안에는 술을 피하는 게 좋아요."
        " / 내 상황: 신장 질환이 있어서 알려 드려요.",
    ]


def test_report_for_lifestyle_only_shows_summary_and_cards_without_medication_table():
    guide = lifestyle(card("l1"), card("l2", text="판피린과 함께 드시지 않는 게 좋아요.", my_situation=None))
    rows = [("case01", guide, PRESCRIPTION, []), ("case02", lifestyle(card("l1")), PRESCRIPTION, [])]

    text = mv.report(mv.measure(rows, NAMES))

    assert "- 생활습관 저장 가이드 2건, 통과 1건, 걸린 카드 1장" in text
    assert "- case01: l2 [unknown_drug: 판피린 (사전)] 판피린과 함께 드시지 않는 게 좋아요." in text
    assert "| **전체** |" not in text  # 복약 가이드가 없으면 오류 넣기 표를 내지 않음
