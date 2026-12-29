"""check_non_oral_words.py의 세기·비교 함수 테스트 (DB 없이)."""

from scripts.drugs.check_non_oral_words import broken_rules, count_word_hits, diff_is_oral

DRUGS = [
    ("가상크 림정", True),  # 띄어 쓴 먹는 약: 공백을 빼면 '크림'에 걸림
    ("가상정 주1회", True),  # '정주'는 원래 이름으로 봐서 걸리지 않음
    ("클래리시드정주500밀리그램", None),
    ("후시딘연고", False),  # 먹지 않는 약은 세지 않음
]


def test_count_word_hits_raw_and_compact():
    hits = count_word_hits(DRUGS, ["크림", "정주", "연고"])
    assert hits["크림"]["raw"] == {}
    assert hits["크림"]["compact"] == {"true": 1}
    assert hits["정주"]["compact"] == {"null": 1}
    assert hits["정주"]["examples"] == ["클래리시드정주500밀리그램"]
    assert not hits["연고"]["compact"]


def test_broken_rules():
    hits_sure = count_word_hits([("가상연고", None)], ["연고"])  # 확실한 말은 NULL에 걸려도 어김
    hits_hint = count_word_hits(DRUGS, ["크림", "정주"])
    assert broken_rules(hits_sure, hits_hint) == ["확실한 말 '연고'", "힌트 말 '크림'"]
    assert broken_rules({}, count_word_hits([("가상크림", None)], ["크림"])) == []  # 힌트 말은 NULL이면 괜찮음


def test_diff_is_oral():
    old = {"1": ("가상연고", None), "2": ("다올정", True), "3": ("빠진약", True)}
    new = {"1": ("가상연고", False), "2": ("다올정", True), "4": ("새약정", None)}
    assert diff_is_oral(old, new) == {
        ("null", "false"): ["가상연고"],
        ("true", "없음"): ["빠진약"],
        ("없음", "null"): ["새약정"],
    }
