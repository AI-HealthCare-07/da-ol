"""키워드 검색의 낱말 분리·BM25·순위 합치기(`app/services/rag_keyword.py`)를 DB 없이 확인합니다."""

from app.services.rag_keyword import make_search_text, merge_ranks, rank_by_bm25, split_words


def test_split_words_drops_particles_and_endings():
    assert split_words("커피는 하루에 몇 잔까지 마셔요?") == split_words("커피를 하루 잔 마시다")
    assert "커피" in split_words("커피는")


def test_split_words_keeps_prefix_and_lowers_english():
    assert split_words("저혈당") != split_words("고혈당")
    assert split_words("BMI") == ["bmi"]


def test_make_search_text_includes_title_and_section():
    words = make_search_text("금연 안내", None, "상담 전화를 이용합니다.").split()
    assert {"금연", "상담", "전화"} <= set(words)
    assert "소금" in make_search_text("식생활", "소금 줄이기", "싱겁게 먹습니다.").split()


def test_bm25_prefers_rare_word_and_skips_unmatched():
    search_texts = [(1, "건강 운동 걷기"), (2, "건강 커피 카페인"), (3, "건강 식사 채소"), (4, "수면 시간")]
    assert rank_by_bm25(["건강", "커피"], search_texts, top_k=10) == [2, 1, 3]
    assert rank_by_bm25(["건강", "커피"], search_texts, top_k=1) == [2]


def test_bm25_returns_empty_without_match():
    assert rank_by_bm25(["자몽"], [(1, "건강 운동")], top_k=5) == []
    assert rank_by_bm25([], [(1, "건강 운동")], top_k=5) == []
    assert rank_by_bm25(["건강"], [], top_k=5) == []


def test_merge_ranks_puts_chunk_in_both_first_without_duplicates():
    assert merge_ranks([1, 2, 3], [4, 3], top_k=10) == [3, 1, 4, 2]
    assert merge_ranks([1, 2, 3], [], top_k=2) == [1, 2]
