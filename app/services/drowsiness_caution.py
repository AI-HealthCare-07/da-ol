"""졸음·어지러움 주의 배지 (명세 5장 C-1·C-2, 이슈 #77, 11/27 회의 안건 7). 담당: 설아

약의 주의사항 원문(drugs.precautions)에서 졸음·어지러움을 말하는 줄을 골라 배지 문구를 만듭니다.
중장년 회원의 넘어짐 예방이 목적이고, 문구는 단정하지 않게 "~ 수 있어요"로 씁니다.

- find_drowsiness_lines(precautions): 근거 줄 목록(원문 그대로, 순서대로)
- drowsiness_label(lines): 배지 문구. 근거 줄이 없으면 None

줄을 고르는 규칙
- 증상 낱말(졸음·어지러움·현기증)이 있고, "나타날·일어날·유발" 같은 '생길 수 있다'는 말이나
  운전·기계 조작 주의가 함께 있는 줄만 고릅니다. "어지럼증이 있는 환자는 상의하십시오"처럼
  원래 가진 증상을 말하는 줄은 고르지 않습니다.
- 운전·기계 조작만 있고 증상 낱말이 없는 줄(예: 메트포르민의 저혈당 때문의 운전 주의)은 고르지 않습니다.
  배지 문구가 "졸리거나 어지러울 수 있어요"라서 증상이 적힌 줄만 근거로 씁니다.
- 허가정보의 이상반응·과량투여·소아 문단 등은 보지 않습니다. 이상반응 목록에는 거의 모든 약에
  "어지러움"이 있어서 배지가 의미를 잃기 때문입니다. 문단 나누기와 '영향이 없었다' 문장 빼기는
  생활습관 가이드(lifestyle_rules.py)와 같은 규칙을 씁니다.
"""

from __future__ import annotations

import re

from app.services.lifestyle_rules import NO_EFFECT, SECTION_TITLE, SKIP_SECTION

# "뇌졸중"은 걸리지 않게 '졸' 하나로는 찾지 않음. 티아졸리딘디온·리네졸리드·나파졸린처럼 성분 이름 속 '졸리·졸린'은
# 바로 앞에 한글이 붙어 있어서, 졸리·졸릴·졸림·졸린은 앞에 한글이 없을 때만 셈
DROWSY = re.compile(r"졸음|(?<![가-힣])졸(?:리|릴|림|린)")
DIZZY = re.compile(r"어지러|어지럼|현기증")
# 증상이 '생길 수 있다'는 말, 또는 운전·기계 조작 주의.
# '경험'은 넣지 않음: "현기증을 경험한 적이 있는 환자는 상의", "금단증상을 경험할 위험"처럼 이 약 때문이 아닌 줄이 걸림
# (전체 drugs에서 '경험'으로만 걸리는 줄 498개·약 36개, #254 채민 리뷰). "경험한 환자는 운전을 피한다"는 '운전'으로 잡힘
MAY_HAPPEN = re.compile(r"나타날|나타나|일어날|유발|오는 경우|올 수|졸릴 수|어지러울 수|운전|기계")
# "2) 정신신경계 : 졸음, 두통"처럼 몸 계통별 이상반응 목록 줄. 문단 제목이 길어 이상반응 문단을 못 알아봤을 때도 거름
BODY_SYSTEM_LIST = re.compile(r"^[\s\d().\-•◦]*[가-힣 ·및]{1,15}계\s*:")
# 생활습관 가이드가 건너뛰는 문단 + 소아 투여 문단(소아 시험 결과가 섞여 있음)
SKIP = re.compile(rf"{SKIP_SECTION.pattern}|소아")


def find_drowsiness_lines(precautions: str | None) -> list[str]:
    """주의사항 원문에서 졸음·어지러움 근거 줄을 순서대로 고릅니다. 문단 제목이 없는 글(e약은요)은 모든 줄을 봅니다."""
    lines: list[str] = []
    section: str | None = None
    for raw in (precautions or "").splitlines():
        text = raw.strip()
        if not text:
            continue
        title = SECTION_TITLE.match(text)
        if title:
            section = title.group(1).strip()
            continue
        if section and SKIP.search(section):
            continue
        if NO_EFFECT.search(text) or BODY_SYSTEM_LIST.match(text):
            continue
        if (DROWSY.search(text) or DIZZY.search(text)) and MAY_HAPPEN.search(text):
            lines.append(text)
    return lines


def drowsiness_label(lines: list[str]) -> str | None:
    """배지 문구. 근거 줄에 나온 증상에 맞춰 씁니다."""
    drowsy = any(DROWSY.search(line) for line in lines)
    dizzy = any(DIZZY.search(line) for line in lines)
    if drowsy and dizzy:
        return "졸리거나 어지러울 수 있어요"
    if drowsy:
        return "졸릴 수 있어요"
    if dizzy:
        return "어지러울 수 있어요"
    return None
