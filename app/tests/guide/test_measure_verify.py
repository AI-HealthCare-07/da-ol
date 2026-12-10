"""scripts/llm/measure_verify.py (NFR-014 평가) — DB·Claude 없이 가상 가이드로 오류 넣기와 집계를 확인합니다."""

from app.services.drug_names import build_drug_names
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

    result = mv.measure([("case", guide, rx)], NAMES)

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

    result = mv.measure([("case", guide, rx)], NAMES)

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

    with_unseen = mv.measure([("case", guide, rx)], names, ["가상다올"])
    without = mv.measure([("case", guide, rx)], names)

    assert with_unseen["unseen_tally"].total == 3 and with_unseen["unseen_tally"].caught == 3
    assert with_unseen["total"] == without["total"]  # 전체 비율에는 넣지 않음
    assert mv.UNSEEN_GROUP in mv.report(with_unseen)
