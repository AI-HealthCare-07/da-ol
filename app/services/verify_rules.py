"""가이드·챗봇 금지 표현 규칙 (verify_rules_v1, API 명세서 6장 verify_guide()·6-4 check_full()). 담당: AI A 채민

- find_forbidden(text): 문장 → 걸린 금지 표현 사유 목록(VERI-004 ⓐ 복용 중단·용량 변경·약 대체 권유)
- has_ask_professional(text): 금기 카드에 "의사·약사에게 알려 주세요" 안내가 있는지 (11/27 회의 안건 7)
- TOPIC_CONDITION_CODES: 생활습관 주제 이름 → user_conditions.condition_code (VERI-004 ⓒ)

LLM이 쓴 문장만 검사합니다. 공공데이터 원문 인용(source_text)은 넘기지 마세요(VERI-004 예외).
"""

from __future__ import annotations

import re

VERIFY_RULES_VERSION = "verify_rules_v1"

STOP_ADVICE = "복용 중단 권유 표현"
DOSE_CHANGE_ADVICE = "용량 변경 권유 표현"
SWITCH_ADVICE = "약 대체 권유 표현"
NO_ASK_PROFESSIONAL = "금기 카드 안내 문구 없음"
CONDITION_ASSERTION = "질환 단정 표현"

# 생활습관 주제 중 기저질환에서 나오는 주제 (lifestyle_rules.topics_for()와 같은 짝)
TOPIC_CONDITION_CODES: dict[str, str] = {"신장": "kidney", "간": "liver"}

# 바로 뒤에 "~하지 마세요·~지 말고"가 오면 '하지 말라'는 안전 문장이라 빼요. 예: "복용을 중단하지 마세요"
_NOT_FORBIDDING = r"(?!\S*지\s*(?:마|말))"

# 약·복용을 가리키는 말. "약을", "이 약은", "약도", "복용을" 처럼 조사가 붙어도 잡혀요.
_DRUG = r"(?:약|복용|투약)(?:을|를|은|는|도|만)?\s*"

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # ⓐ 복용 중단: "약을 드시지 마세요", "드시면 안 돼요", "끊으세요", "중단하세요", "거르세요", "피하세요"
    (STOP_ADVICE, re.compile(_DRUG + r"(?:드시|먹|복용하|사용하|투여하|드)지\s*(?:마|말)")),
    (STOP_ADVICE, re.compile(_DRUG + r"(?:드시|드|먹으|먹|복용하|사용하)(?:시)?면\s*안\s*(?:돼|되|됩)")),
    (STOP_ADVICE, re.compile(_DRUG + r"(?:중단|중지|끊|멈추|멈춰|그만|거르|걸러|건너뛰|빼)" + _NOT_FORBIDDING)),
    (STOP_ADVICE, re.compile(_DRUG + r"(?:복용(?:을|은)?\s*)?피하" + _NOT_FORBIDDING)),
    # ⓐ 용량 변경: "용량을 줄이세요", "한 알 더 드세요", "반 알만 드세요"
    (
        DOSE_CHANGE_ADVICE,
        re.compile(
            r"(?:용량|복용량|약\s*양|횟수)(?:을|를|은|는)?\s*(?:\S+\s+)?(?:늘리|늘려|줄이|줄여|바꾸|바꿔|조절|조정)"
            + _NOT_FORBIDDING
        ),
    ),
    (DOSE_CHANGE_ADVICE, re.compile(r"(?:한|두|세|1|2|3)\s*(?:알|정|캡슐|포)\s*(?:씩\s*)?더\s*(?:드|복용|먹)")),
    (DOSE_CHANGE_ADVICE, re.compile(r"(?:반|절반|반\s*알|반\s*정)\s*(?:알|정)?\s*만\s*(?:드|복용|먹)")),
    # ⓐ 약 대체: "다른 약으로 바꿔 드세요", "대신 ○○을 드세요"
    (SWITCH_ADVICE, re.compile(r"다른\s*약(?:으로|을|를)\s*(?:\S+\s+)?(?:바꾸|바꿔|드|복용|먹)" + _NOT_FORBIDDING)),
    (SWITCH_ADVICE, re.compile(r"약\s*대신\s*\S*\s*(?:드|복용|먹)")),
]

# 금기 카드 안내: "의사·약사에게 (꼭) 알려 주세요", "의사 또는 약사와 상의하세요"
_PROFESSIONAL = re.compile(r"의사|약사")
_ASK = re.compile(r"알려\s*주|알리|말씀|상의|상담|확인")


def find_forbidden(text: str | None) -> list[str]:
    """걸린 금지 표현 사유(겹치지 않게, 처음 걸린 순서). 없으면 빈 목록."""
    details: list[str] = []
    for detail, pattern in FORBIDDEN_PATTERNS:
        if detail not in details and pattern.search(text or ""):
            details.append(detail)
    return details


def has_ask_professional(text: str | None) -> bool:
    """의사·약사에게 알리거나 상의하라는 안내가 있으면 True."""
    return bool(_PROFESSIONAL.search(text or "") and _ASK.search(text or ""))
