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


# 허가정보 '고령자에 대한 투여' 문단을 흉내 낸 가상 주의사항 (실제 약 아님)
SENIOR_TEXT = """1. 다음 환자에는 신중히 투여할 것.
1) 고령자(높은 혈중 농도가 지속될 수 있다.)
2. 일반적 주의
1) 피부 발진은 영아부터 노인에 이르기까지 보고되었다.
2) 때때로 두통, 노인성 난청
3. 고령자에 대한 투여
1) 고령자에서 용량 조절은 필요하지 않다.
2) 임상시험에서 65세 이상 환자와 젊은 환자의 안전성에 유의한 차이는 관찰되지 않았다.
3) 고령자는 생리기능이 저하되어 있으므로 감량하는 등 주의한다.
4) 임상시험에서 65세 이상 환자는 어지러움이 더 자주 나타날 수 있었다.
5) 신장애가 있는 고령자는 용량 조절이 필요하다.
"""


def test_senior_skips_dose_and_trial_result():
    # 용량·시험 결과만 적은 줄은 제외, 주의 문장이나 '신중히 투여' 문단의 줄은 유지 (#264 리뷰)
    assert texts(select_lifestyle_lines(SENIOR_TEXT, ["65세 이상"])) == [
        "1) 고령자(높은 혈중 농도가 지속될 수 있다.)",
        "3) 고령자는 생리기능이 저하되어 있으므로 감량하는 등 주의한다.",
        "4) 임상시험에서 65세 이상 환자는 어지러움이 더 자주 나타날 수 있었다.",
    ]


def test_senior_dose_line_stays_in_other_topic():
    # 65세 이상 주제에서만 제외, 신장 주제는 그대로
    lines = select_lifestyle_lines(SENIOR_TEXT, ["신장", "65세 이상"])
    assert ("5) 신장애가 있는 고령자는 용량 조절이 필요하다.", ("신장",)) in [
        (line.text, line.topics) for line in lines
    ]


def senior_lines(section: str, *lines: str) -> list[str]:
    return texts(select_lifestyle_lines("\n".join([f"1. {section}", *lines]), ["65세 이상"]))


def test_senior_skips_no_problem_result():
    # "이상의"의 "상의", "이상반응은 관찰되지 않았다", "용량 조절은 권장되지 않는다"는 주의 문장이 아님 (#360 리뷰)
    assert (
        senior_lines(
            "고령자에 대한 투여",
            "1) 65세 이상의 고령자에서 용량 조절은 필요하지 않다.",
            "2) 임상시험에서 65세 이상 환자에게 새로운 이상반응은 관찰되지 않았다.",
            "3) 고령자에게 특별한 용량 조절은 권장되지 않는다.",
            "4) 고령자에서 체내 농도가 증가할 가능성이 적으므로 용량 조절은 필요하지 않다.",
            "5) 고령자의 신손상의 후유증에 대한 유효성은 연구되지 않았다.",
        )
        == []
    )


def test_senior_keeps_symptom_and_monitoring():
    # 증상·검사·상담·주의를 말하는 줄은 농도·용량 낱말이 있어도 유지 (#360 리뷰)
    lines = [
        "1) 고령자에서 이 약의 농도가 높아질 가능성이 있다.",
        "2) 고령자에서 혈중농도가 높게 유지되어 저혈압이 많다.",
        "3) 고령자에서 혈중농도가 높게 유지되어 낙상이 많다.",
        "4) 고령자에서 혈중농도가 높게 유지되어 어지러움이 많다.",
        "5) 고령자에게 이 약의 용량을 정할 때에는 신기능을 정기적으로 검사해야 한다.",
        "6) 크레아티닌 농도가 높은 고령자는 매년 2~4회 측정한다.",
        "7) 75세 이상의 고령자에게 고용량 투여는 바람직하지 않다.",
        "8) 고령자에 대한 용량 선택은 조심스러워야 한다.",
        "9) 고령자는 감량하는 등 적절한 예방이 고려되어야 한다. 용량은 의사가 정한다.",
        "10) 고령자는 용량을 의사와 상의한다.",
        "11) 고령자는 용량을 약사와 상의 할 것.",
        "12) 고령자는 의사와 상의 후 용량을 정한다.",
        "13) 고령자는 의사와의 상의 없이 용량을 늘리지 않는다.",
        "14) 고령자는 용량을 약사와 충분히 상의합니다.",
    ]
    assert senior_lines("고령자에 대한 투여", *lines) == lines


def test_senior_section_title():
    # 제목에 "주의"만 있으면 줄 내용으로 판단, '신중히 투여'·'상의할 것' 문단의 줄은 유지 (#360 리뷰)
    line = "1) 고령자에서 용량 조절은 필요하지 않다."
    assert senior_lines("일반적 주의", line) == []
    assert senior_lines("사용상의 주의사항", line) == []
    assert senior_lines("다음 환자에는 신중히 투여할 것", line) == [line]
    assert senior_lines("복용 전 의사와 상의할 사람", line) == [line]
