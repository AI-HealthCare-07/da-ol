"""생활습관 항목 고르기 (app/services/lifestyle_rules.py). DB 없이 가상 주의사항 글로 확인합니다."""

from app.services.lifestyle_rules import TOPIC_PATTERNS, LifestyleProfile, select_lifestyle_lines, topics_for

# 허가정보 모양을 흉내 낸 가상 주의사항 (실제 약 아님)
PERMIT_TEXT = """1. 경고
1) 이 약을 복용하는 동안 음주를 피할 것.
2. 다음 환자에는 신중히 투여할 것.
1) 신장애 환자
2) 수술 전후의 환자
3. 이상반응
1) 졸음, 두통
4. 일반적 주의
1) 졸음이 올 수 있으므로 자동차 운전을 하지 않도록 주의한다.
5. 상호작용
1) 자몽주스와 함께 투여 시 혈중 농도가 1.4배 증가하였다.
2) 알코올: 이 약의 약동학에 유의적인 변화가 없었다.
6. 임부 및 수유부에 대한 투여
1) 임부에는 투여하지 않는 것이 바람직하다.
7. 기타
1) 알코올과 병용한 시험에서 유의한 변화가 없었다.
"""

# e약은요 모양을 흉내 낸 가상 주의사항 (문단 제목 없음)
EASY_TEXT = """이 약을 복용하기 전에 임부 또는 임신하고 있을 가능성이 있는 여성은 의사 또는 약사와 상의하십시오.

매일 세 잔 이상 정기적으로 술을 마시는 사람은 의사 또는 약사와 상의하십시오."""


def texts(lines):
    return [line.text for line in lines]


def test_topics_without_profile_is_common_only():
    assert topics_for(None) == ["공통"]


def test_topics_from_profile():
    profile = LifestyleProfile(
        drinks_per_week=2, is_smoker=False, condition_codes=frozenset({"kidney", "hypertension"}), age=70
    )
    assert topics_for(profile) == ["음주", "신장", "65세 이상", "공통"]


def test_skips_adverse_reaction_and_etc_sections():
    lines = select_lifestyle_lines(PERMIT_TEXT, ["음주", "공통"])

    assert texts(lines) == [
        "1) 이 약을 복용하는 동안 음주를 피할 것.",
        "1) 졸음이 올 수 있으므로 자동차 운전을 하지 않도록 주의한다.",
        "1) 자몽주스와 함께 투여 시 혈중 농도가 1.4배 증가하였다.",
    ]
    # 이상반응의 "졸음", 기타의 "알코올 … 변화가 없었다"는 빠져요.


def test_keeps_section_name_and_topics():
    lines = select_lifestyle_lines(PERMIT_TEXT, ["신장", "임신·수유"])

    assert [(line.section, line.topics) for line in lines] == [
        ("다음 환자에는 신중히 투여할 것.", ("신장",)),
        ("임부 및 수유부에 대한 투여", ("임신·수유",)),
    ]


def test_skips_no_effect_result_in_kept_section():
    lines = select_lifestyle_lines(PERMIT_TEXT, ["음주"])

    assert "2) 알코올: 이 약의 약동학에 유의적인 변화가 없었다." not in texts(lines)
    # 상호작용 문단이지만 '괜찮았다'는 결과라 제외됨. 같은 문단의 자몽주스 항목은 남음(위 테스트).


def test_surgery_is_not_drinking():
    lines = select_lifestyle_lines(PERMIT_TEXT, ["음주"])
    assert "2) 수술 전후의 환자" not in texts(lines)


def test_easy_drug_text_without_sections():
    lines = select_lifestyle_lines(EASY_TEXT, ["음주", "임신·수유"])

    assert [line.topics for line in lines] == [("임신·수유",), ("음주",)]
    assert all(line.section is None for line in lines)


def test_mental_disorder_is_not_kidney():
    lines = select_lifestyle_lines("1) 정신장애 환자에는 신중히 투여한다.\n2) 중증의 신장애 환자", ["신장"])
    assert texts(lines) == ["2) 중증의 신장애 환자"]


def test_empty_precautions():
    assert select_lifestyle_lines(None, ["공통"]) == []
    assert select_lifestyle_lines("", ["공통"]) == []


def test_liver_disorder_is_liver():
    lines = select_lifestyle_lines("1) 중증의 간장애 환자에는 신중히 투여한다.", ["간"])
    assert [(line.text, line.topics) for line in lines] == [("1) 중증의 간장애 환자에는 신중히 투여한다.", ("간",))]


def test_every_profile_topic_has_pattern():
    profile = LifestyleProfile(
        drinks_per_week=1,
        is_smoker=True,
        is_pregnant_or_nursing=True,
        condition_codes=frozenset({"kidney", "liver"}),
        age=65,
    )
    topics = topics_for(profile)

    assert topics == ["음주", "흡연", "임신·수유", "신장", "간", "65세 이상", "공통"]
    assert [topic for topic in topics if topic not in TOPIC_PATTERNS] == []
    # 주제가 TOPIC_PATTERNS에서 누락되면 여기서 실패.
