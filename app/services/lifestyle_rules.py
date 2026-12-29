"""
생활습관 가이드 항목 고르기 (API 명세서 7-7, 11/27 회의 결정, 이슈 #71)

약의 주의사항(drugs.precautions)에서 건강 프로필에 해당하는 생활 관련 항목만 고릅니다.

- topics_for(profile): 건강 프로필 → 확인하는 주제 목록(프로필이 없으면 공통만)

- select_lifestyle_lines(precautions, topics): 주의사항 글 → 주제에 해당하는 항목 목록
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

LIFESTYLE_RULES_VERSION = "lifestyle_rules_v2"

# 주제 → 주의사항에서 찾을 낱말. 낱말이 항목 글 어디에든 이어서 들어 있으면 잡힙니다.
TOPIC_PATTERNS: dict[str, re.Pattern[str]] = {
    "음주": re.compile(r"음주|(?<![수시기입])술|알코올|알콜"),
    "흡연": re.compile(r"흡연|담배|니코틴"),
    "임신·수유": re.compile(r"임부|임신|임산부|산모|수유|태아"),
    "신장": re.compile(r"(?<!정)(?:신장애|신부전|신기능|신장 ?질환|신장 ?장애|신손상)"),  # "정신장애·정신기능" 제외
    "간": re.compile(r"간장애|간부전|간기능|간 ?질환|간손상|간경변"),
    "65세 이상": re.compile(r"고령자|고령|노인(?!성|에 이르기까지)|65세"),  # "노인성 난청" 제외
    "공통": re.compile(r"자몽|우유|카페인|커피|운전|기계 ?조작|졸음|햇빛|햇볕|광과민|자외선"),
}

# 허가정보 주의사항의 문단 제목. "4. 이상반응"처럼 숫자·점·띄어쓰기 뒤에 짧은 제목이 옵니다.
# 숫자 바로 뒤에 숫자가 오는 "1.4배 증가" 같은 줄은 제목이 아닙니다.
SECTION_TITLE = re.compile(r"^\d{1,2}\.\s+(\D.{0,38})$")

# 이 문단의 항목은 고르지 않습니다. 부작용 목록·시험 결과에는 "졸음", "자몽 … 영향이 없었다"처럼
# 생활 주의가 아닌 문장이 섞여 있어서예요(11/27 확인).
SKIP_SECTION = re.compile(r"이상반응|부작용|과량|보관|기타|임상검사|임상시험|약동학|약리|독성")

# "영향이 없었다"처럼 주의가 아니라 '괜찮았다'는 시험 결과 문장. 남기는 문단(상호작용 등)에도 섞여 있어서 따로 뺍니다.
# "영향을 미치지 않도록 주의"처럼 주의하라는 문장은 걸리지 않게, 결과를 말하는 끝(았다·는 것으로·없었다)만 봅니다.
NO_EFFECT = re.compile(r"(영향을 미치지 않|저하시키지는 않)(았|는 것으로)|(변화|차이)가 없었")

# 65세 이상 주제에서만 제외하는 용량·시험 결과 줄 (#264 리뷰). 줄에 주의·증상·검사·상담 낱말이 있으면 유지
SENIOR_DOSE_RESULT = re.compile(
    r"용량|용법|투여량|최소량|임상 ?시험|피험자|지원자|농도|AUC|클리어런스|청소율|약동학|내약성|안전성|유효성"
)
# 상담하라는 "상의". 앞의 조사("의사와 상의")나 뒤의 "하다"로 구분 ("이상의"·"증상의"·"사용상의" 제외)
SENIOR_CONSULT = r"(?<=[와과게께의] )상의|상의(?=[하할합해한])"
SENIOR_CAUTION = re.compile(
    r"주의|신중|조심|경고|위험|우려|피하|피할|말 ?것|않도록|금기|중지|중단|모니터|관찰(?!되)|유의(?!적|성|하게|하지 않|한 )"
    r"|이상 ?반응(?!.{0,25}(?:않았|유사|비슷))|부작용|사망|치명|출혈|혈증|나타날 수|나타나기 [쉬쉽]|발생|발현|유발|민감|감수성"
    r"|확립|(?<!조[절정][은이도] )권장되지|바람직하지|투여하지|적절한 예방|[정주]기적|매년|가능성(?!이 [적낮없])|저혈압|낙상|어지러|"
    + SENIOR_CONSULT
)
# 제목이 주의 대상을 알리는 문단. 이 문단의 줄은 용량만 적혀 있어도 유지 ("일반적 주의"는 해당 없음)
SENIOR_KEEP_SECTION = re.compile(r"신중|경고|금기|말 ?것|" + SENIOR_CONSULT)


@dataclass(frozen=True)
class LifestyleProfile:
    """항목을 고를 때 쓰는 건강 프로필 값 (ERD health_profiles·user_conditions, users.birth_date)."""

    drinks_per_week: int | None = None
    is_smoker: bool | None = None
    is_pregnant_or_nursing: bool | None = None
    condition_codes: frozenset[str] = field(default_factory=frozenset)
    age: int | None = None


@dataclass(frozen=True)
class LifestyleLine:
    """고른 항목 하나. 출처 drug_id는 부르는 쪽이 붙입니다."""

    topics: tuple[str, ...]
    section: str | None
    text: str


def topics_for(profile: LifestyleProfile | None) -> list[str]:
    """건강 프로필에 해당하는 주제. 공통은 항상 들어가고, 프로필이 없으면 공통만 봅니다."""
    topics: list[str] = []
    if profile is not None:
        if profile.drinks_per_week:
            topics.append("음주")
        if profile.is_smoker:
            topics.append("흡연")
        if profile.is_pregnant_or_nursing:
            topics.append("임신·수유")
        if "kidney" in profile.condition_codes:
            topics.append("신장")
        if "liver" in profile.condition_codes:
            topics.append("간")
        if profile.age is not None and profile.age >= 65:
            topics.append("65세 이상")
    topics.append("공통")
    return topics


def _is_senior_dose_result(section: str | None, text: str) -> bool:
    """주의하라는 말 없이 고령자의 용량·시험 결과만 적은 줄인지 확인합니다."""
    if SENIOR_KEEP_SECTION.search(section or ""):
        return False
    return bool(SENIOR_DOSE_RESULT.search(text)) and not SENIOR_CAUTION.search(text)


def select_lifestyle_lines(precautions: str | None, topics: Iterable[str]) -> list[LifestyleLine]:
    """주의사항 글에서 주제에 해당하는 항목을 순서대로 고릅니다.

    - 한 줄 = 항목 하나. 한 항목에 여러 주제가 걸리면 topics에 모두 담습니다.
    - 문단 제목 줄, SKIP_SECTION 문단의 항목, NO_EFFECT 문장은 고르지 않습니다.
    - 65세 이상 주제는 주의하라는 말 없이 용량·시험 결과만 적은 줄을 제외합니다.
    - 문단 제목이 없는 글(e약은요)은 모든 줄을 봅니다.
    """
    topic_set = set(topics)
    wanted = [topic for topic in TOPIC_PATTERNS if topic in topic_set]
    lines: list[LifestyleLine] = []
    section: str | None = None
    for raw in (precautions or "").splitlines():
        text = raw.strip()
        if not text:
            continue
        title = SECTION_TITLE.match(text)
        if title:
            section = title.group(1).strip()
            continue
        if section and SKIP_SECTION.search(section):
            continue
        if NO_EFFECT.search(text):
            continue
        matched = tuple(topic for topic in wanted if TOPIC_PATTERNS[topic].search(text))
        if "65세 이상" in matched and _is_senior_dose_result(section, text):
            matched = tuple(topic for topic in matched if topic != "65세 이상")
        if matched:
            lines.append(LifestyleLine(topics=matched, section=section, text=text))
    return lines
