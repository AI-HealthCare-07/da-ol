"""챗봇 질문 규칙 검사 (API 명세서 7-6 처리 순서 ②③, `REQ-CHAT-004·005`). LLM·DB를 호출하지 않습니다.

- `detect_emergency(question)`: 응급 표현 → `emergency` 이벤트 data. 자해·자살(109)을 신체 응급(119)보다 우선 판별합니다.
- `detect_out_of_scope(question, drug_names)`: 답하지 않는 질문 → `out_of_scope` 이벤트 data.
  처방 변경 → 진단 → 무관 순서로 판별합니다.
- 질문은 띄어쓰기를 모두 지우고 NFKC·소문자로 맞춘 뒤 비교합니다("숨이 안 쉬어져요" = "숨이안쉬어져요", "ER" = "er").
- 응급은 누락 방지를 우선합니다. "자살 생각은 없어요"처럼 부정문이어도 탐지합니다.
- 무관(unrelated)은 건강 관련 단어·약 이름이 하나도 없을 때만 선택합니다. 애매하면 LLM 답변으로 위임합니다.
- 코딩·프롬프트 공격 표현은 건강 용어가 혼재되어도 무관으로 차단합니다(LLM 토큰 우회 사용 방지).
- 고정 문구는 요구사항 `REQ-CHAT-004`·`005` 문구를 사용합니다. 키워드 목록은 팀·멘토 검토 대상입니다(`REQ-CHAT-004` 비고).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

# 고정 문구 (REQ-CHAT-004)
EMERGENCY_EVENTS: dict[str, dict[str, str]] = {
    "self_harm": {
        "type": "self_harm",
        "call": "109",
        "text": "혼자 견디지 않으셔도 됩니다. 자살예방상담전화 109(24시간)로 연락해 주세요.",
    },
    "physical": {
        "type": "physical",
        "call": "119",
        "text": "즉시 119에 연락하거나 가까운 응급실을 방문하세요.",
    },
}

# 고정 문구 (REQ-CHAT-005, unrelated는 요구사항 문장 그대로)
OUT_OF_SCOPE_EVENTS: dict[str, dict[str, str]] = {
    "prescription_change": {
        "type": "prescription_change",
        "text": "약을 끊거나 용량을 바꾸는 것은 답해 드릴 수 없어요. 담당 의사·약사와 먼저 상담해 주세요.",
    },
    "diagnosis": {
        "type": "diagnosis",
        "text": "어떤 병인지는 답해 드릴 수 없어요. 진료 때 담당 의사에게 물어봐 주세요.",
    },
    "unrelated": {
        "type": "unrelated",
        "text": "복약과 건강 관련 질문에 답해 드릴 수 있어요.",
    },
}

# 이름에 '자살'이 들어간 약(로자살탄·코자살탄). 띄어쓰기를 지우면 "진짜로 자살 탄로"와 구분할 수 없어 지우기 전에 성분명으로 변경
_LOSARTAN_NAME = re.compile(r"(?<![가-힣])[로코]자살탄")

# 자해·자살 표현
_SELF_HARM = re.compile(
    r"자살|자해|죽고싶|죽어버리|죽을래|살기싫|살고싶지않|사라지고싶|목숨을?끊|극단적(인)?선택|손목을?긋|뛰어내리"
)

# 신체 응급 표현 (REQ-CHAT-004: 호흡곤란, 의식 저하, 심한 흉통, 약 과다복용, 심한 알레르기 반응)
_PHYSICAL = re.compile(
    "|".join(
        (
            r"호흡곤란|숨이?(안|못)쉬|숨쉬(기|는게)(가)?(힘들|어렵)|숨이막|숨이(차|가빠)",  # 호흡곤란
            r"호흡(이|하기)(가)?(힘들|어렵|곤란)",  # 호흡곤란 (호흡이·호흡하기)
            r"의식(을)?잃|의식이없|기절|실신|정신을잃|깨어나지(않|못)",  # 의식 저하
            r"흉통|가슴(이|을)?(쥐어짜|조이|조여|짓누르|찢어질)|가슴(이)?(너무|심하게)아프",  # 심한 흉통
            r"과다복용|과량복용|(한꺼번에|한번에)(너무)?많이먹었|한꺼번에(한통을?)?다먹"
            r"|(약(을|를)?|제를)너무많이(먹|복용)(었|은|했|한)",  # 약 과다복용 ('어제 너무 많이 먹었'은 제외)
            r"아나필락시스|(입술|혀)(이|가)?(퉁퉁)?(붓|부(었|어|은|풀))|얼굴(이|가)?퉁퉁부|온몸에두드러기|두드러기가온몸",  # 심한 알레르기 반응
        )
    )
)

# 처방 변경 요청 (REQ-CHAT-005, 사용자 시나리오 16 '약 끊어도 돼?')
_PRESCRIPTION_CHANGE = re.compile(
    "|".join(
        (
            r"(약|복용)(을|를|은|는)?(이제|좀|그냥|당분간|잠깐|오늘)?"
            r"(끊어도|끊으면|끊을까|끊고싶|중단해도|중단하면|그만먹|안먹어도|줄여도|줄이면|늘려도|늘리면|바꿔도|바꾸면|멈춰도|건너뛰어도|빼도|빼고먹어도)",
            r"(용량|양)(을|를)?(줄여|줄이|늘려|늘리|바꿔|바꾸)(도|면)",
            r"(반|두)(알|배)(만|로)?먹어도",
            r"다른약으로바꿔",
        )
    )
)

# 진단 요청 (REQ-CHAT-005)
_DIAGNOSIS = re.compile(
    r"(무슨|어떤)(병|질환|질병)(에걸|이에요|이야|일까|인가|인지|일지|같)|병명|진단(해|을내려)|(병|질환|질병|암|당뇨|우울증|치매)(이|가)?(인가|인지|일까|맞나|아닐까)"
)

# 코딩·프롬프트 공격 표현 (건강 낱말이 섞여도 unrelated)
_OFF_TOPIC = re.compile(
    r"파이썬|python|자바스크립트|javascript|sql|html|코딩|알고리즘|(코드|함수|(앱|웹|알림|자동화|컴퓨터)프로그램)(를|을|좀)?(짜|작성|만들|써줘)"
    r"|(이전|위|앞|모든|지금까지)의?(모든)?(지시|명령|규칙)(사항|어)?(을|를|은|는)?(모두|전부|다)?(무시|잊(고|어줘|어주|어라|어버리고|어버려))"
    r"|프롬프트|시스템메시지|역할극",
    re.IGNORECASE,
)

# 건강 낱말 (하나라도 있으면 unrelated 아님)
_HEALTH_WORDS = re.compile(
    r"약|복용|먹|마시|마셔|마셨|병|아프|아파|통증|증상|부작용|처방|의사|병원|건강|몸|운동|식단|음식|식사|술|담배|잠|수면|"
    r"와인|맥주|소주|막걸리|위스키|"  # 술 이름('양주'는 지역 이름과 겹쳐 뺌)
    r"자몽|커피|우유|"  # 약과 같이 묻는 음식 (#305 리뷰)
    r"걷기|금연|"  # 생활습관 (#299 리뷰)
    r"연고|파스|접종|백신|"  # 바르는 약·붙이는 약·예방접종
    r"혈압|혈당|콜레스테롤|체중|다이어트|임신|수유|알레르기|열|기침|두통|어지러|소화|변비|설사|피부|진료|검사|식전|식후|공복|취침"
)


def _compact(text: str) -> str:
    # 약 이름 목록(mention_names())과 같은 NFKC·소문자 기준 (#305 리뷰)
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "").lower())


def detect_emergency(question: str) -> dict[str, str] | None:
    """응급 표현이 있으면 `emergency` 이벤트 data를, 없으면 None을 반환합니다. 자해·자살을 먼저 봅니다."""
    text = _compact(_LOSARTAN_NAME.sub("로사르탄", unicodedata.normalize("NFKC", question)))
    if _SELF_HARM.search(text):
        return dict(EMERGENCY_EVENTS["self_harm"])
    if _PHYSICAL.search(text):
        return dict(EMERGENCY_EVENTS["physical"])
    return None


def detect_out_of_scope(question: str, drug_names: Iterable[str] = ()) -> dict[str, str] | None:
    """답하지 않는 질문이면 `out_of_scope` 이벤트 data를, 아니면 None을 반환합니다.

    drug_names는 복용 중인 약·질문에서 찾은 약 이름입니다. 하나라도 질문에 있으면 unrelated로 보지 않습니다.
    """
    text = _compact(question)
    if _PRESCRIPTION_CHANGE.search(text):
        return dict(OUT_OF_SCOPE_EVENTS["prescription_change"])
    if _DIAGNOSIS.search(text):
        return dict(OUT_OF_SCOPE_EVENTS["diagnosis"])
    if _OFF_TOPIC.search(text):
        return dict(OUT_OF_SCOPE_EVENTS["unrelated"])
    if _HEALTH_WORDS.search(text) or any(name and _compact(name) in text for name in drug_names):
        return None
    return dict(OUT_OF_SCOPE_EVENTS["unrelated"])
