"""키워드 검색의 낱말 분리·BM25·순위 합치기(`app/services/rag_keyword.py`)를 DB 없이 확인합니다."""

import pytest

from app.services import text_rules
from app.services.rag_keyword import (
    MASK_LABEL,
    count_words,
    has_guideline_topic,
    make_search_text,
    merge_ranks,
    rank_by_bm25,
    split_words,
)


def test_split_words_drops_particles_and_endings():
    assert split_words("커피는 하루에 몇 잔까지 마셔요?") == split_words("커피를 하루 잔 마시다")
    assert "커피" in split_words("커피는")


def test_split_words_keeps_prefix_and_lowers_english():
    assert split_words("저혈당") != split_words("고혈당")
    assert split_words("BMI") == ["bmi"]


def test_split_words_skips_mask_labels():
    assert split_words("[이름]인데 커피 마셔도 돼요?") == split_words("커피 마셔도 돼요?")
    # 표시 뒤의 조사가 낱말로 남지 않는지 확인
    assert split_words("[이름]은 커피 마셔도 돼요?") == split_words("커피 마셔도 돼요?")
    # 표시가 아닌 일반 낱말은 유지
    assert "이름" in split_words("이름이 뭐예요?")


def test_mask_label_covers_all_mask_text_labels():
    rules = [*text_rules._LABELED_RULES, *text_rules._SUFFIX_NAME_RULES, *text_rules._SHAPE_RULES]
    assert [label for _, label in rules if not MASK_LABEL.fullmatch(label)] == []


@pytest.mark.parametrize(
    "question",
    [
        "내일 병원 가도 돼?",
        "병원에 가려고 하는데 괜찮아?",
        "오늘 병원 가야 해?",
        "이 약 먹어도 돼?",
        "모레 병원 가도 돼?",
        "병원 예약했는데 가도 될까?",
        "이번 주에 병원 가도 돼?",
        "주말에 병원 가도 돼?",
        "월요일에 병원 가도 돼?",
        "어제 약 안 먹었는데 오늘 먹어도 돼?",
        "의사한테 뭐라고 말해야 해?",
        "약 처방 받았어",
        "약 부작용 알려줘",
        "오늘 약 처방 받았어",
        "약 먹을 때 주의할 점 알려줘",
        "약 복용을 깜빡했어요",
    ],
)
def test_has_guideline_topic_false_for_visit_only(question):
    assert has_guideline_topic(question) is False


@pytest.mark.parametrize(
    "question",
    [
        "병원 가야 하는 증상이 뭐야?",
        "약 먹을 때 술 마셔도 돼?",
        "약 먹은 후부터 잠이 잘 안 와",
        "운동해도 돼?",
        "약 처방 받았는데 운동해도 돼?",
        "괜찮아?",  # 병원·약 낱말이 없으면 기존과 같이 검색
        "뭐 먹어야 해?",
        "약 먹는데 뭐 먹으면 좋아?",
        "약 말고 뭐 먹으면 좋아?",
        "약 먹고 뭘 같이 먹으면 좋아?",
        "약 먹고 뭐 안 먹어야 돼?",
        "약 먹고 아무거나 먹어도 돼?",
        "약이랑 뭐랑 같이 먹으면 안 돼?",
        "약 먹으면 못 먹는 게 뭐야?",
        "약 먹는데 어떤 거 먹어야 해?",
        "약 먹고 머 먹어?",
        "약 먹고 멀 먹어야 돼?",
        "가상정은 언제 먹어요?",
    ],
)
def test_has_guideline_topic_true_with_topic(question):
    assert has_guideline_topic(question) is True


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("약 하루에 몇 번 먹어?", False),
        ("약 효과 알려줘", False),
        ("약 복용 방법 알려줘", False),
        ("약 먹는데 하루에 커피 몇 잔 마셔도 돼?", True),
        ("약 먹는데 운동 효과 있어?", True),
        ("약 먹는데 뭐 먹으면 좋아?", True),
    ],
)
def test_has_guideline_topic_with_asked_drug(question, expected):
    assert has_guideline_topic(question, asked_drug=True) is expected


def test_make_search_text_includes_title_and_section():
    words = make_search_text("금연 안내", None, "상담 전화를 이용합니다.").split()
    assert {"금연", "상담", "전화"} <= set(words)
    assert "소금" in make_search_text("식생활", "소금 줄이기", "싱겁게 먹습니다.").split()


def test_bm25_prefers_rare_word_and_skips_unmatched():
    chunks = count_words([(1, "건강 운동 걷기"), (2, "건강 커피 카페인"), (3, "건강 식사 채소"), (4, "수면 시간")])
    assert rank_by_bm25(["건강", "커피"], chunks, top_k=10) == [2, 1, 3]
    assert rank_by_bm25(["건강", "커피"], chunks, top_k=1) == [2]


def test_bm25_returns_empty_without_match():
    chunks = count_words([(1, "건강 운동")])
    assert rank_by_bm25(["자몽"], chunks, top_k=5) == []
    assert rank_by_bm25([], chunks, top_k=5) == []
    assert rank_by_bm25(["건강"], [], top_k=5) == []


def test_merge_ranks_puts_chunk_in_both_first_without_duplicates():
    assert merge_ranks([1, 2, 3], [4, 3], top_k=10) == [3, 1, 4, 2]
    assert merge_ranks([1, 2, 3], [], top_k=2) == [1, 2]
