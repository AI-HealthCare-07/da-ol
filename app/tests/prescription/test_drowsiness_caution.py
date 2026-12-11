"""졸음·어지러움 주의 배지 규칙 (app/services/drowsiness_caution.py, 이슈 #77). DB 없이 가상 주의사항 글로 확인합니다."""

from app.services.drowsiness_caution import drowsiness_label, find_drowsiness_lines

# 허가정보 모양을 흉내 낸 가상 주의사항 (실제 약 아님)
PERMIT_TEXT = """1. 다음 환자에는 신중히 투여할 것.
1) 배뇨실신 병력이 있는 환자
2. 이상반응
1) 정신신경계 : 때때로 어지럼, 졸음
3. 일반적 주의
1) 어지러움이 나타날 수 있으므로 자동차 운전 등 위험이 따르는 작업은 주의한다.
2) 특정 직업의 환자 : 저혈당을 일으킬 수 있으므로 자동차 운전 등에 종사하는 환자는 주의한다.
3) 이 약은 운전 또는 기계사용능력을 저하시키지는 않는 것으로 보인다. 어지러움이 나타날 수 있다.
4. 소아에 대한 투여
가장 흔한 이상반응은 두통(7 %), 어지럼(3 %)이 나타났다.
5. 과량투여시의 처치
증상으로는 졸음이 나타날 수 있다.
"""


def test_permit_picks_only_warning_lines():
    """이상반응·소아·과량 문단과 증상 없는 운전 주의, '저하시키지 않는' 결과 문장은 빠짐."""
    assert find_drowsiness_lines(PERMIT_TEXT) == [
        "1) 어지러움이 나타날 수 있으므로 자동차 운전 등 위험이 따르는 작업은 주의한다.",
    ]


def test_body_system_list_line_is_not_picked():
    """문단 제목을 못 알아봐도 '정신신경계 : 졸음, …' 같은 이상반응 목록 줄은 빠짐."""
    text = "2) 정신신경계 : 졸음, 두통, 어지러움이 나타날 수 있다.\n- 중추 및 말초 신경계: 현기증이 나타날 수 있다."
    assert find_drowsiness_lines(text) == []


def test_easy_drug_without_sections():
    """e약은요는 문단 제목이 없어서 모든 줄을 봄."""
    text = "복용 후 졸음이 나타날 수 있으므로 운전 및 기계조작 시 주의하십시오.\n\n이 약은 식후에 드십시오."
    assert find_drowsiness_lines(text) == ["복용 후 졸음이 나타날 수 있으므로 운전 및 기계조작 시 주의하십시오."]


def test_existing_symptom_of_patient_is_not_picked():
    """원래 가진 증상을 말하는 줄(상의하라는 안내)은 이 약 때문에 생기는 증상이 아님."""
    text = "이 약을 사용하기 전에 고혈압, 불면증, 어지럼증, 떨림이 있는 환자는 의사 또는 약사와 상의하십시오."
    assert find_drowsiness_lines(text) == []


def test_experienced_symptom_is_not_picked():
    """'경험한 적이 있는 환자'·금단증상처럼 이 약 때문에 생기는 졸음·어지러움이 아닌 줄은 빠짐 (#254 채민 리뷰)."""
    text = (
        "현기증을 경험한 적이 있는 환자는 의사와 상의하십시오.\n"
        "갑작스러운 투여중단으로 어지러움, 수면장애 등 금단증상을 경험할 위험이 있다."
    )
    assert find_drowsiness_lines(text) == []
    # '경험'이 있어도 운전 주의가 함께 있으면 고름
    line = "19) 이 약을 복용하고 어지러움, 졸음 등을 경험한 환자들은 운전이나 기계를 다루는 일은 피해야 한다."
    assert find_drowsiness_lines(line) == [line]


def test_stroke_is_not_drowsiness():
    """'뇌졸중'의 '졸'은 졸음이 아님."""
    assert find_drowsiness_lines("뇌졸중의 위험이 증가하며 위장관 출혈이 나타날 수 있습니다.") == []


def test_ingredient_names_are_not_drowsiness():
    """티아졸리딘디온·나파졸린 같은 성분 이름 속 '졸리·졸린'은 졸음이 아님 (자누메트·트라젠타 상호작용 문단)."""
    text = (
        "치아졸리딘디온과 병용투여 시 영향이 나타나지 않았다.\n나파졸린 함유 제제와 함께 쓰면 부작용이 나타날 수 있다."
    )
    assert find_drowsiness_lines(text) == []
    assert find_drowsiness_lines("복용 후 졸릴 수 있으므로 운전에 주의하십시오.") == [
        "복용 후 졸릴 수 있으므로 운전에 주의하십시오."
    ]


def test_empty_precautions():
    assert find_drowsiness_lines(None) == []
    assert find_drowsiness_lines("") == []


def test_label_by_symptom():
    assert drowsiness_label(["복용 후 졸음이 올 수 있습니다."]) == "졸릴 수 있어요"
    assert drowsiness_label(["어지러움이 나타날 수 있습니다."]) == "어지러울 수 있어요"
    assert drowsiness_label(["졸음이 올 수 있습니다.", "현기증이 나타날 수 있습니다."]) == "졸리거나 어지러울 수 있어요"
    assert drowsiness_label([]) is None
