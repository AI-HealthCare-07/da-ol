"""
AI A 공용 함수 (API 명세서 6-4)

- parse_dose_text(text): 1회 용량 글자 → {text, min, max, unit, parsed}
- mask_text(text, user_name=None): 개인정보를 [주민번호]·[연락처]·[이메일]·[환자번호]·[면허번호]·[이름]으로 가림
- normalize_drug_name(name): 약품명 매칭용 정규화 (OCR 매칭·GET /drugs·drugs 적재 공용)
- has_sure_non_oral_word(name): 이름에 먹는 약이 아닌 게 확실한 말이 있는지 (처방 인식 is_oral·처방 저장 검사·drugs 만들기 공용)
- has_non_oral_hint_word(name): 이름에 먹지 않는 약일 수 있는 말이 있는지 (가이드 "드세요"/"사용하세요" 고르기)

모든 함수가 DB·외부 호출이 없는 순수 함수입니다. 같은 입력이면 항상 같은 결과입니다.
"""

from __future__ import annotations

import re
import unicodedata
from fractions import Fraction
from typing import TypedDict

DOSAGE_DICT_VERSION = "dosage_dict_v1"


# ---------------------------------------------------------------------------
# parse_dose_text
# ---------------------------------------------------------------------------
class DosePerTime(TypedDict):
    text: str
    min: float | None
    max: float | None
    unit: str | None
    parsed: bool


# 표현 사전 v1: 적힌 단위 → 저장·표시할 단위. 테스트하면서 늘립니다.
UNIT_ALIASES: dict[str, str] = {
    "정": "정",
    "알": "정",
    "t": "정",
    "tab": "정",
    "tablet": "정",
    "캡슐": "캡슐",
    "c": "캡슐",
    "cap": "캡슐",
    "capsule": "캡슐",
    "포": "포",
    "pk": "포",
    "ml": "mL",
    "cc": "mL",
    "g": "g",
    "방울": "방울",
    "gtt": "방울",
}

# 숫자 대신 쓰는 한글 표현
WORD_NUMBERS: dict[str, Fraction] = {"반": Fraction(1, 2), "한": Fraction(1), "두": Fraction(2)}

_NUM = r"(?:\d+\s*/\s*\d+|\d+(?:\.\d+)?|반|한|두)"
_UNIT = "|".join(sorted((re.escape(u) for u in UNIT_ALIASES), key=len, reverse=True))
_DOSE_RE = re.compile(
    rf"^(?P<a>{_NUM})\s*(?:(?:~|-|∼|〜)\s*(?P<b>{_NUM}))?\s*(?P<unit>{_UNIT})\s*(?:씩)?$",
    re.IGNORECASE,
)


def _to_number(token: str) -> Fraction:
    token = token.replace(" ", "")
    if token in WORD_NUMBERS:
        return WORD_NUMBERS[token]
    if "/" in token:
        num, den = token.split("/")
        return Fraction(int(num), int(den))
    return Fraction(token)


def _unparsed(text: str) -> DosePerTime:
    return {"text": text, "min": None, "max": None, "unit": None, "parsed": False}


def parse_dose_text(text: str) -> DosePerTime:
    """1회 용량 글자를 숫자·단위로 읽습니다.

    >>> parse_dose_text("1/2정")
    {'text': '1/2정', 'min': 0.5, 'max': 0.5, 'unit': '정', 'parsed': True}
    >>> parse_dose_text("적당량")["parsed"]
    False
    """
    original = text
    if not text or not text.strip():
        return _unparsed(original)

    normalized = unicodedata.normalize("NFKC", text).strip()
    m = _DOSE_RE.match(normalized)
    if not m:
        return _unparsed(original)

    try:
        low = _to_number(m.group("a"))
        high = _to_number(m.group("b")) if m.group("b") else low
    except (ValueError, ZeroDivisionError):
        return _unparsed(original)

    if low <= 0 or high < low:
        return _unparsed(original)

    unit = UNIT_ALIASES[m.group("unit").lower()]
    return {
        "text": original,
        "min": float(low),
        "max": float(high),
        "unit": unit,
        "parsed": True,
    }


# 정·캡슐·포를 0.25보다 적게, 4보다 많이 한 번에 먹는 처방은 드물어서, 이 범위 밖이면
# OCR이 숫자를 잘못 읽었거나 처방에 잘못 적혔을 수 있다고 봄(4 초과는 12/3 #159 리뷰 결정, #163)
SUSPICIOUS_DOSE_UNITS = {"정", "캡슐", "포"}
SUSPICIOUS_DOSE_BELOW = 0.25
SUSPICIOUS_DOSE_ABOVE = 4


def is_suspicious_dose(dose: DosePerTime) -> bool:
    """정·캡슐·포인데 1회 용량이 0.25 미만이거나 4 초과면 True (needs_check를 켜서 확인을 요청).

    범위(`1~5정`)는 작은 쪽이 0.25 미만이거나 큰 쪽이 4 초과면 True입니다.

    >>> is_suspicious_dose(parse_dose_text("0.1정"))
    True
    >>> is_suspicious_dose(parse_dose_text("10정"))
    True
    >>> is_suspicious_dose(parse_dose_text("1/4정")), is_suspicious_dose(parse_dose_text("4정"))
    (False, False)
    """
    if not dose["parsed"] or dose["unit"] not in SUSPICIOUS_DOSE_UNITS:
        return False
    too_small = dose["min"] is not None and dose["min"] < SUSPICIOUS_DOSE_BELOW
    too_large = dose["max"] is not None and dose["max"] > SUSPICIOUS_DOSE_ABOVE
    return too_small or too_large


# ---------------------------------------------------------------------------
# mask_text
# ---------------------------------------------------------------------------
# 1) 이름표가 붙은 값: 이름표는 남기고 값만 가립니다. 위치로 알 수 있을 때만 이름을 가립니다(6-4).
_LABELED_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"((?:환자\s*)?성\s*명|환자명)(\s*[:：]?\s*)([가-힣]{2,5})"), "[이름]"),
    (re.compile(r"((?<!주민)(?:환자|등록|진료|차트)\s*번호)(\s*[:：]?\s*)([A-Za-z0-9\-]+)"), "[환자번호]"),
    (re.compile(r"(면허\s*번호)(\s*[:：]?\s*)([A-Za-z0-9\-]+)"), "[면허번호]"),
]

# 1-2) 뒤에 붙는 호칭으로 알 수 있는 이름: 약봉투의 '김다올 님 귀하', '김다올님귀하'
#      이름은 가장 짧게 잡아야 '김다올님'처럼 호칭까지 먹지 않습니다.
_SUFFIX_NAME_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"([가-힣]{2,4}?)(?=\s*님?\s*귀하)"), "[이름]"),
]

# 2) 모양만으로 알 수 있는 값
_SHAPE_RULES: list[tuple[re.Pattern[str], str]] = [
    # 주민등록번호: 하이픈 또는 띄어쓰기로 나눈 경우(900101-1234567, 900101 1234567).
    # 뒷자리 일부가 *로 가려진 경우도 포함
    (re.compile(r"(?<!\d)\d{6}(?:\s*-\s*|\s+)[1-8][\d*]{6}(?!\d)"), "[주민번호]"),
    (re.compile(r"(?<!\d)\d{6}[1-8]\d{6}(?!\d)"), "[주민번호]"),
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "[이메일]"),
    # 전화번호: 010-1234-5678, 02)123-4567, 031.123.4567, 010 1234 5678(챗봇에서 띄어 쓴 경우)
    (re.compile(r"(?<!\d)0\d{1,2}\s*[-.)]?\s*\d{3,4}\s*[-.]\s*\d{4}(?!\d)"), "[연락처]"),
    (re.compile(r"(?<!\d)0\d{1,2}\s+\d{3,4}\s+\d{4}(?!\d)"), "[연락처]"),
    (re.compile(r"(?<!\d)01[016789]\d{7,8}(?!\d)"), "[연락처]"),
]


MaskSpan = tuple[int, int, str]  # (시작, 끝, 토큰)


def find_mask_spans(text: str) -> list[MaskSpan]:
    """가릴 구간을 원문 위치로 돌려줍니다. 이름표 규칙이 먼저이고, 겹치는 구간은 앞의 것을 씁니다.
    OCR은 이 구간으로 단어별 글자를 바꾸고 단어 신뢰도는 그대로 둡니다."""
    spans: list[MaskSpan] = []

    def is_free(start: int, end: int) -> bool:
        return all(end <= a or start >= b for a, b, _ in spans)

    # (규칙 목록, 가릴 그룹 번호): 이름표 값은 3번 그룹, 호칭 앞 이름은 1번 그룹, 모양 규칙은 전체
    for rules, group in ((_LABELED_RULES, 3), (_SUFFIX_NAME_RULES, 1), (_SHAPE_RULES, 0)):
        for pattern, token in rules:
            for m in pattern.finditer(text):
                start, end = m.span(group)
                if is_free(start, end):
                    spans.append((start, end, token))
    return sorted(spans)


def find_name_spans(text: str, name: str | None) -> list[MaskSpan]:
    """회원 이름(User.name)이 글자 어디에 나오든 [이름] 구간으로 돌려줍니다(공백 무시).

    종이를 돌려 찍으면 이름이 혼자 한 줄이 되거나 단어 순서가 뒤집혀 '성명'·'님 귀하' 표지로는
    못 잡습니다(#165). 공백을 지운 이름이 두 글자 미만이면 다른 낱말까지 가릴 수 있어 쓰지 않습니다.

    >>> find_name_spans("김 다올 교부번호:", "김다올")
    [(0, 4, '[이름]')]
    """
    target = "".join((name or "").split())
    if len(target) < 2:
        return []
    pos = [i for i, ch in enumerate(text) if not ch.isspace()]  # 공백 없는 글자 → 원문 위치
    compact = "".join(text[i] for i in pos)
    spans: list[MaskSpan] = []
    start = compact.find(target)
    while start != -1:
        end = start + len(target)
        spans.append((pos[start], pos[end - 1] + 1, "[이름]"))
        start = compact.find(target, end)
    return spans


def apply_mask_spans(text: str, spans: list[MaskSpan]) -> str:
    out, pos = [], 0
    for start, end, token in sorted(spans):
        out.append(text[pos:start])
        out.append(token)
        pos = end
    out.append(text[pos:])
    return "".join(out)


def mask_text(text: str, user_name: str | None = None) -> str:
    """개인정보를 규칙(정규식)으로 가립니다.
    user_name(회원 이름 User.name)이 있으면 이름표가 없어도 그 이름을 가립니다(챗봇 질문, 이슈 #101).

    >>> mask_text("성명: 홍길동 주민등록번호 900101-1234567")
    '성명: [이름] 주민등록번호 [주민번호]'
    >>> mask_text("홍길동인데 약 먹어도 되나요", "홍길동")
    '[이름]인데 약 먹어도 되나요'
    """
    if not text:
        return text
    spans = find_mask_spans(text)
    target = "".join((user_name or "").split())
    for sp in find_name_spans(text, user_name):
        if len(target) == 2 and any(ch.isspace() for ch in text[sp[0] : sp[1]]):
            continue  # 두 글자 이름의 띄어 쓴 구간 제외("이 수치" ≠ 이수)
        if all(sp[1] <= a or sp[0] >= b for a, b, _ in spans):  # 이미 가린 구간과 중첩 시 먼저 찾은 구간 사용
            spans.append(sp)
    return apply_mask_spans(text, spans)


# ---------------------------------------------------------------------------
# normalize_drug_name — 약품명 매칭용 정규화 (OCR 매칭·GET /drugs 공용)
# ---------------------------------------------------------------------------
# 숫자 바로 뒤에 오는 단위만 바꿉니다('프로그램'처럼 이름 속 글자는 건드리지 않음).
# 긴 표현부터 검사해야 '밀리그램'이 '그램'으로 먼저 잡히지 않습니다.
_DRUG_UNIT_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(\d)\s*(?:밀리\s*그[램람]|mg)"), r"\1mg"),
    (re.compile(r"(\d)\s*(?:마이크로\s*그[램람]|mcg|μg|µg)"), r"\1mcg"),
    (re.compile(r"(\d)\s*(?:밀리\s*리터|ml)"), r"\1ml"),
    (re.compile(r"(\d)\s*(?:그[램람]|g)(?![a-z])"), r"\1g"),
    (re.compile(r"(\d)\s*(?:퍼센트|%)"), r"\1%"),
    (re.compile(r"(\d)\s*(?:국제\s*단위|iu)"), r"\1iu"),
]


# 안쪽에 다른 괄호가 없는 괄호 한 쌍(내용 포함)
_BRACKET_RE = re.compile(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}")


def normalize_drug_name(name: str) -> str:
    """처방전 표기와 허가정보 제품명을 같은 모양으로 맞춥니다.

    >>> normalize_drug_name("아모잘탄정5/50밀리그램") == normalize_drug_name("아모잘탄정 5/50mg")
    True
    >>> normalize_drug_name("아모잘탄정 5/50mg")
    '아모잘탄정5/50mg'
    >>> normalize_drug_name("가스모틴정5밀리그램(모사프리드시트르산염수화물)")
    '가스모틴정5mg'

    괄호는 안의 내용까지 지웁니다. 그래서 이름이 같아지는 약이 여러 개일 수 있으니,
    매칭에서는 정확 일치가 1개일 때만 exact, 여러 개면 candidates로 돌려줘야 합니다(6-2).
    """
    if not name:
        return ""
    s = unicodedata.normalize("NFKC", name).lower()  # ㎎→mg, ㎖→ml, 전각 문자 정리
    for pattern, repl in _DRUG_UNIT_RULES:
        s = pattern.sub(repl, s)
    # 괄호는 안의 내용까지 지웁니다. 허가정보 이름 뒤에 붙은 성분명('가스모틴정5밀리그램(모사프리드…)')이
    # 처방전 표기와의 정확 일치를 막기 때문입니다. 괄호 안에 괄호가 있는 이름도 있어서(스티렌투엑스정)
    # 안쪽 괄호부터 더 지울 게 없을 때까지 반복합니다. 짝이 맞지 않는 괄호 기호는 마지막에 기호만 지웁니다.
    prev = None
    while prev != s:
        prev = s
        s = _BRACKET_RE.sub("", s)
    s = re.sub(r"[()\[\]{}]", "", s)
    return re.sub(r"\s+", "", s)


# ---------------------------------------------------------------------------
# has_sure_non_oral_word·has_non_oral_hint_word — 먹는 약이 아닌 이름 (처방 인식·처방 저장·drugs 만들기·가이드 공용)
# ---------------------------------------------------------------------------
# 이름에 있으면 먹는 약이 아닌 게 확실한 말(12/2 회의 안건 5). 약 데이터 35,192개에서 먹는 약·모르는 약 이름에
# 한 번도 안 나오는 말만 넣었어요. 크림·로션·외용·흡입·정주·질정 등은 먹는 약 이름에도 있어 뺐어요(예: 마스질정)
NOT_ORAL_NAME_SURE = ("점안", "점이", "점비", "주사", "연고", "스프레이", "좌제", "좌약", "패치", "가글")
# 먹지 않는 약에 많이 쓰지만 먹는 약 이름에도 드물게 나오는 말. 막지는 않고 가이드에서 "드세요" 대신 "사용하세요"로만 씀
# ('질정'은 도네페질정·세프로질정 같은 먹는 약에 많아서 여기에도 넣지 않음. 가이드가 매칭 안 된 약일 때만 따로 봄)
# 약 데이터 35,194개에서 is_oral=true 이름에 걸리는 건수는 공백을 빼도 0건(#236 리뷰). 모르는 약(NULL) 63건은
# 외용·흡입·로션 등 먹지 않는 약이라 가이드는 원래도 "사용하세요"
# 두 목록에 말을 더하거나 빼면 scripts/drugs/check_non_oral_words.py로 다시 셈
NOT_ORAL_NAME_HINT = (*NOT_ORAL_NAME_SURE, "외용", "크림", "로션", "플라스타", "흡입", "정주", "의료용")
# 공백을 빼면 두 낱말이 이어져 먹는 약에 걸리는 말. 원래 이름으로만 봄("가상정 주1회" → '정주', #236 리뷰)
KEEP_SPACE_WORDS = ("정주",)


def name_has_word(name: str, word: str) -> bool:
    """이름에 word가 있는지. OCR이 "후시딘 연 고"처럼 띄어 읽어도 잡게 공백·탭을 빼고 봄(#195).
    KEEP_SPACE_WORDS만 원래 이름으로 봄.

    >>> name_has_word("후시딘 연 고", "연고"), name_has_word("가상정 주1회", "정주")
    (True, False)
    """
    target = name if word in KEEP_SPACE_WORDS else "".join(name.split())
    return word in target


def _has_any_word(name: str, words: tuple[str, ...]) -> bool:
    return any(name_has_word(name, word) for word in words)


def has_sure_non_oral_word(name: str) -> bool:
    """이름에 먹는 약이 아닌 게 확실한 말이 있는지. OCR이 "후시딘 연 고"처럼 띄어 읽어도 잡히게 공백을 빼고 봅니다(#188 리뷰).

    처방 인식은 이 말이 있으면 `is_oral: false`로 내려보내고(B-2 회색), 처방 저장은 422로 막습니다(12/7 회의 안건 4).
    drugs 만들기(scripts/drugs/build_drug_rows.py)도 이 말이 있으면 성상과 상관없이 is_oral=false로 둡니다.

    >>> has_sure_non_oral_word("후시딘 연 고"), has_sure_non_oral_word("다올정 10mg")
    (True, False)
    """
    return _has_any_word(name, NOT_ORAL_NAME_SURE)


def has_non_oral_hint_word(name: str) -> bool:
    """이름에 먹지 않는 약일 수 있는 말(NOT_ORAL_NAME_HINT)이 있는지. 확실한 말도 포함합니다.

    가이드는 이 말이 있으면 공공데이터 is_oral보다 먼저 "사용하세요"로 씁니다(먹는 약으로 잘못 들어간 점안액 대비).

    >>> has_non_oral_hint_word("가상 크림"), has_non_oral_hint_word("다올정 10mg"), has_non_oral_hint_word("가상정 주1회")
    (True, False, False)
    """
    return _has_any_word(name, NOT_ORAL_NAME_HINT)
