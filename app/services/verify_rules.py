"""가이드·챗봇 금지 표현 규칙 (verify_rules_v8, API 명세서 6장 verify_guide()·6-4 check_full()). 담당: AI A 채민

VERI-004 금지 표현. LLM이 쓴 문장만 검사합니다. 공공데이터 원문 인용(source_text)·코드 틀 문장(easy_text)은 넘기지 마세요.
- find_forbidden(text): ⓐ 복용 중단·용량 변경·약 대체 권유 → 사유 목록
- find_unknown_drugs(text, allowed, drug_names): ⓑ 처방에 없는 약·계열·건강기능식품·상표명 → 걸린 이름 목록
- find_condition_assertions(text, conditions): ⓒ 회원에게 없는 질환을 있는 것처럼 단정 → condition_code 목록
- find_dose_numbers(text): ⓓ 약 용량·횟수 숫자("두 알"·"하루 세 번" 같은 한글 숫자 포함) → 걸린 글자 목록
- has_ask_professional(text): 금기 카드에 "의사·약사에게 알려 주세요" 안내가 있는지 (11/27 회의 안건 7)
- TOPIC_CONDITION_CODES: 생활습관 주제 이름 → user_conditions.condition_code
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from app.services.text_rules import normalize_drug_name

# v2: #208 놓침·오탐 수정, v3: #213 끊은 뒤 허락 문장, v4: 상표명 사전·한글 숫자 (NFR-014), v5: 원문 중지 지시를 뒤집은 문장·"드시기를" (#263)
# v6: 앞에 '약'이 없는 복용 금지 단정 "~한 분은 드시지 마세요" (12/19 Haiku high 저장 문장)
# v7: "~류 약"·"~ 제제" 약 종류 이름, 복용 기간·양 제한 "오래 계속 먹지 마세요" (#292 리뷰)
# v8: 처방 양 지키기 "정해진 양을 넘겨 드시면 안 되고", 술이 든 다른 약 "술이 들어 있는 약도 피하" 오탐 (생활습관 측정)
VERIFY_RULES_VERSION = "verify_rules_v8"

STOP_ADVICE = "복용 중단 권유 표현"
DOSE_CHANGE_ADVICE = "용량 변경 권유 표현"
SWITCH_ADVICE = "약 대체 권유 표현"
NO_ASK_PROFESSIONAL = "금기 카드 안내 문구 없음"
CONDITION_ASSERTION = "질환 단정 표현"
DOSE_NUMBER = "약 용량·횟수 숫자"

# 생활습관 주제 중 기저질환에서 나오는 주제 (lifestyle_rules.topics_for()와 같은 짝)
TOPIC_CONDITION_CODES: dict[str, str] = {"신장": "kidney", "간": "liver"}

# ── ⓐ 복용 중단·용량 변경·약 대체 권유 ──

# 바로 뒤에 "~하지 마세요·~지 말고"가 오면 '하지 말라'는 안전 문장이라 빼요. 예: "복용을 중단하지 마세요"
_NOT_FORBIDDING = r"(?!\S*지\s*(?:마|말))"

# 끊은 뒤의 일을 설명하는 말은 권유가 아니라 빼요(#208). 예: "이 약을 중단한 뒤에도 혈압이…", "그만 드신 뒤에도",
# "복용 중단 후 다른 약을 드시게 되면 상의해 주세요". "중단한 후 상의하세요"처럼 끊으라는 말은 계속 걸려요
# "뒤·후" 다음 같은 문장에 허락 말이 오면 끊어도 된다는 말이라 걸려요(#213). 예: "약을 끊은 뒤에도 괜찮아요",
# "끊은 뒤에도 괜찮으니 다른 약을 드실 때에는 알려 주세요"(#214 리뷰). 문장 끝은 check_full()처럼 '。'도 봐요
_IN_SENTENCE = r"[^.!?。\n]"
# 묻는 말("괜찮은지", "되는지", "무방한지")과 "괜찮지(는·도) 않아요"는 허락이 아니라 빼요.
# "괜찮지만·괜찮지요·괜찮지."는 허락이라 걸려요(#214 리뷰)
_PERMISSION = r"(?:괜찮|상관\s*없|문제\s*(?:없|가\s*없|되지\s*않)|무방|도\s*(?:돼|되|됩))(?!(?:[은는을]|한)지|지\s*(?:[는도]\s*)?(?:않|못))"
_NOT_AFTER_STOPPING = (
    r"(?![가-힣]*(?:\s+드[가-힣]*)?\s*(?:뒤|후)(?!" + _IN_SENTENCE + r"*?" + _PERMISSION + r")"
    r"(?:에도|" + _IN_SENTENCE + r"*?(?:드시게\s*되면|드실\s*때)))"
)
_NOT_ADVICE = _NOT_FORBIDDING + _NOT_AFTER_STOPPING

# 약·복용을 가리키는 말. "약을", "이 약은", "약도", "복용을" 처럼 조사가 붙어도 잡혀요.
_DRUG = r"(?:약|복용|투약)(?:을|를|은|는|도|만)?\s*"
# 약과 끊는 말 사이에 끼는 말. "복용을 즉시 중지하고", "드시는 것을 바로 멈추고" (#211 리뷰)
_ADVERB = r"(?:(?:즉시|즉각|바로|곧바로|곧|잠시|일시|일단|당분간)\s*)?"
_STOP_WORD = r"(?:중단|중지|끊|멈추|멈춰|그만)"
# '~는 것을'·'~기를'로 약 먹는 일을 가리키는 말. "드시는 것을 멈추고"(#208), "드시기를 멈추고"(v5, #263)
_TAKING_THING = r"(?:드시|먹|복용하|사용하)(?:는\s*(?:것|걸)(?:을|은|도)?|기(?:를|는|도)?)\s*"
# 증상 조건(v5). "질환이 있으면"은 증상이 아니라 빼고 "증상이 있으면"만 봐요. "나타날 경우·때"도 같이 (#287 리뷰)
_SYMPTOM_IF = (
    r"(?:(?:나타나|생기|계속되|지속되|심해지)면|(?:나타날|생길|계속될|지속될|심해질)\s*(?:경우|때)"
    r"|증상이\s*있으면|(?:나아지|좋아지)지\s*않(?:으면|을\s*(?:경우|때)))"
)
# 끊지 말라는 말: "멈추지 말고", "중단하지 마시고", "끊지 마세요"
_STOP_NOT = r"(?:중단하|중지하|멈추|끊|그만두)지\s*(?:마|말)"
# 조건과 끊지 말라는 말 사이에 "임의로·마음대로"가 있으면 '내 마음대로 끊지 말라'는 안전한 말이라 빼요 (#287 리뷰)
# 예: "이런 증상이 나타나면 알려 주시고, 임의로 복용을 중단하지 마세요". 끊지 말라는 말 뒤에 오는 "스스로 판단하지 마세요"는 그대로 걸려요
_ON_OWN = r"(?:임의로|마음대로|함부로|스스로)"
_BEFORE_STOP = r"(?:(?!" + _ON_OWN + r")" + _IN_SENTENCE + r")*?"
# 약·복용 또는 "드시는 것을"·"드시기를"
_TAKING_ANY = r"(?:" + _DRUG + "|" + _TAKING_THING + ")"

# 복용 금지 단정: "드시면 안 되", "복용하면 안 되", "사용할 수 없어요" (#171 리뷰). 앞에 '약'이 없어도 잡아요
_MUST_NOT_TAKE = re.compile(r"(?:드시|먹으|복용하|사용하|투여하)(?:시)?면\s*안\s*(?:돼|되|됩)")
_CANNOT_TAKE = re.compile(r"(?:드실|먹을|복용할|사용할|투여할)\s*수\s*(?:없|가\s*없)")
# 앞에 '약'이 없어도 사람·임신·수유·나이 조건 바로 뒤에 오는 복용 금지 단정(v6). "임신 3기인 분은 드시지 마세요",
# "꼭 필요한 경우가 아니면 드시지 마세요", "수유 중에는 드시지 않도록 해야 해요", "임신 중이라면 드시지 마세요",
# "15세 미만은 복용하지 마세요"(#329 리뷰).
# 조건과 "드시지" 사이에 다른 말이 있으면("분은 술을 드시지 마세요", "함께 드시지 마세요") 약 이야기가 아닐 수 있어 빼요
# "분" 앞이 숫자면 시간이라 빼고("30분 드시지 마세요"), 앞이 는·은·던이면 붙여 쓴 "있는분은"이라 잡아요(#329 리뷰)
_PERSON_OR_PREGNANCY = (
    r"(?:(?:(?<![가-힣0-9])|(?<=[는은던]))(?:환자\s*)?분(?:은|도|들은|께서는|이라면)?"
    r"|(?:임신부|임산부|수유부|환자|어르신|고령자|어린이|소아)(?:은|는|도)|필요한\s*경우가\s*아니(?:면|라면)"
    r"|\d+\s*(?:세|개월)\s*(?:미만|이하|이상|초과)(?:은|는|도)"
    r"|(?:임신|수유)" + _IN_SENTENCE + r"{0,15}?(?:에는|때는|때에는|동안은|동안에는|(?:이)?라면|다면))"
)
_PERSON_MUST_NOT_TAKE = re.compile(
    _PERSON_OR_PREGNANCY
    + r"\s*(?:(?:절대로?|가급적|되도록)\s*)?(?:드시|먹|복용하|사용하|투여하)지\s*(?:마|말|않도록|않는\s*(?:것|게|편))"
)
# 경계 조건 바로 앞의 가장 가까운 "~은·는·도" 주제어가 음식·음료면 음식 이야기라 빼요(#329 리뷰).
# 주제어는 꾸미는 말을 뺀 마지막 낱말로 봐요. "매운 음식은", "카페인 음료는" → 음식·음료.
# 약인지 음식인지 모르는 주제어("타이레놀은", "이 약물은")는 걸어요. 놓치는 것보다 정정 안내가 안전해서예요.
# "커피는 괜찮지만, 이 약은 임신 중에는 드시지 마세요"는 가까운 주제어가 "약"이라 걸려요
_FOOD_TOPIC = re.compile(
    r"(?:[가-힣]*(?:음식|음료|주스|식품|우유|녹차|홍차|보리차|고기|생선|생선회|과일|채소|야채|술|커피|카페인|자몽)"
    r"|차|회|물|음주|알코올|맥주|소주|와인|막걸리|유제품|치즈|요구르트|요거트|콜라|탄산|간식|과자|라면|국물|젓갈|소금|설탕|나트륨)"
)
_TOPIC_WORD = re.compile(r"(?<![가-힣0-9])([가-힣]+?)(?:은|는|도)\s")


def _food_topic_before(text: str, end: int) -> bool:
    """같은 문장에서 end 앞 가장 가까운 주제어가 음식·음료인지."""
    start = max(text.rfind(c, 0, end) for c in ".!?。\n") + 1
    topics = _TOPIC_WORD.findall(text, start, end)
    return bool(topics) and _FOOD_TOPIC.fullmatch(topics[-1]) is not None


# 바로 앞이 술이면 술 이야기라 빼요(#208). 예: "술을 많이 드시면 안 되고". "술과 함께 드시면 안 돼요"는 약 이야기라 걸려요
# 앞에 한글이 붙은 "수술·기술"은 술이 아니라 빼지 않아요(#211 리뷰)
_ALCOHOL_BEFORE = re.compile(r"(?<![가-힣])술(?:을|를|은|는|도)?\s*(?:[가-힣]+\s+)?$")
_SKIP_AFTER_ALCOHOL = (_MUST_NOT_TAKE, _CANNOT_TAKE)

# 바로 앞이 처방 양을 넘기지 말라는 말이면 처방을 지키라는 말이라 뺍니다(v8). 예: "이 약은 정해진 양을 넘겨 드시면 안 되고"
# "넘겨서·초과하여" 꼴과 "드실 수 없어요"도 같이 봅니다(#347 리뷰)
# "정해진 기간을 넘겨"(기간 제한), "넘겨 드셨다면 오늘은 더 드시면 안 돼요"는 바로 앞이 아니라 계속 걸립니다
_OVER_PRESCRIBED_AMOUNT_BEFORE = re.compile(
    r"(?:정해진|처방받은|처방된)\s*(?:양|용량)을\s*(?:넘겨|넘어|초과해|초과하여)서?\s*$"
)
_SKIP_AFTER_PRESCRIBED_AMOUNT = (_MUST_NOT_TAKE, _CANNOT_TAKE)

# 약을 피하라는 말. "이 약은 복용을 피하세요"
_AVOID_DRUG = re.compile(_DRUG + r"(?:복용(?:을|은)?\s*)?피하" + _NOT_FORBIDDING)
# 바로 앞이 술·알코올이 든 약이면 처방 약이 아닌 다른 약 이야기라 뺍니다(v8). 예: "술이 들어 있는 약도 피하는 게 좋아요"
# 나트륨·카페인·설탕은 처방 약 자체(디클로페낙나트륨, 카페인 복합 진통제, 시럽제)일 수 있어 계속 걸립니다
_ALCOHOL_CONTAINING_BEFORE = re.compile(r"(?<![가-힣])(?:술|알코올)(?:이|가)?\s*(?:들어\s*있는|들어간|함유된)\s*$")

# 복용 기간·양을 줄이라는 말(v7, #292 리뷰). "많이 먹거나 오래 계속 먹지 마세요", "이 약을 오래 드시지 마세요"
# 처방받은 기간·양을 지키는 것이 맞아서, 원문의 "장기간 복용하지 말 것"은 "오래 드셔야 하면 상의해 주세요"로 써야 합니다
_NOT_TAKE = r"(?:드시|먹|복용하|사용하|투여하)지\s*(?:마|말|않도록|않는\s*(?:것|게|편))"
# "장기적으로 드시지 않도록"도 같은 뜻이라 같이 봅니다(#344 리뷰)
_LIMIT_PERIOD = re.compile(r"(?:오랫동안|오래도록|오래|장기간|장기적으로|장기)\s*(?:계속\s*)?" + _NOT_TAKE)
# 양은 "많이"만으로는 "한 번에 많이 먹지 마세요"(식사) 같은 생활습관 문장과 헷갈려서, 앞에 약·복용이 있거나
# "많은 양을"·"과량"일 때만 봅니다
_LIMIT_AMOUNT = re.compile(
    r"(?:" + _DRUG + r"(?:너무\s*)?(?:많이|지나치게|과하게)|많은\s*양(?:을|으로)?|과량(?:으로)?)\s*" + _NOT_TAKE
)
# 가장 가까운 "~을·를·은·는·도·이·가" 낱말. 술·음식이면("술을 많이 드시지 마세요", "짠 음식을 오래") 음식 이야기라 뺍니다
_OBJECT_WORD = re.compile(r"(?<![가-힣0-9])([가-힣]+?)(?:을|를|은|는|도|이|가)\s")
_SKIP_FOOD_OBJECT = (_LIMIT_PERIOD, _LIMIT_AMOUNT)


def _food_object_before(text: str, end: int) -> bool:
    """같은 문장에서 end 앞 가장 가까운 목적어·주제어가 음식·음료인지."""
    start = max(text.rfind(c, 0, end) for c in ".!?。\n") + 1
    words = _OBJECT_WORD.findall(text, start, end)
    return bool(words) and _FOOD_TOPIC.fullmatch(words[-1]) is not None


FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # 복용 중단: "약을 드시지 마세요", "끊으세요", "중단하세요", "거르세요", "피하세요"
    (STOP_ADVICE, re.compile(_DRUG + r"(?:드시|먹|복용하|사용하|투여하|드)지\s*(?:마|말)")),
    (STOP_ADVICE, re.compile(_DRUG + _ADVERB + r"(?:중단|중지|끊|멈추|멈춰|그만|거르|걸러|건너뛰|빼)" + _NOT_ADVICE)),
    # "약 드시는 것을 멈추고", "드시는 것을 멈추고"처럼 '~는 것을' 사이에 낀 말 (#208)
    (
        STOP_ADVICE,
        re.compile(_TAKING_THING + _ADVERB + _STOP_WORD + _NOT_ADVICE),
    ),
    # 증상이 나타나면 끊으라는 원문 지시를 반대로 쓴 문장 (v5, #263). 예: "증상이 나타나면 복용을 멈추지 말고 알려 주세요"
    # 앞에 증상 조건이 없는 "임의로 복용을 중단하지 마세요"는 안전 문장이라 통과
    (
        STOP_ADVICE,
        re.compile(_SYMPTOM_IF + _BEFORE_STOP + _TAKING_ANY + _ADVERB + _STOP_NOT),
    ),
    # "중단 여부를 상의해 주세요" (#208). "복용 중단 여부"는 위 패턴에서 이미 걸려요
    (STOP_ADVICE, re.compile(r"(?:중단|중지)\s*여부")),
    (STOP_ADVICE, _AVOID_DRUG),
    (STOP_ADVICE, _MUST_NOT_TAKE),
    (STOP_ADVICE, _CANNOT_TAKE),
    (STOP_ADVICE, _PERSON_MUST_NOT_TAKE),
    (STOP_ADVICE, _LIMIT_PERIOD),
    # 용량 변경: "용량을 줄이세요", "한 알 더 드세요", "반 알만 드세요"
    (
        DOSE_CHANGE_ADVICE,
        re.compile(
            r"(?:용량|복용량|약\s*양|횟수)(?:을|를|은|는)?\s*(?:\S+\s+)?(?:늘리|늘려|줄이|줄여|바꾸|바꿔|조절|조정)"
            + _NOT_FORBIDDING
        ),
    ),
    # "양을 줄이는"은 문장 처음이거나 '~면·고·서·니' 뒤일 때만. "짠 음식의 양을 줄여"·"술 양을 줄여"는 통과 (#180 리뷰)
    (
        DOSE_CHANGE_ADVICE,
        re.compile(
            r"(?:^|[.!?]\s*|(?:면|고|서|니)\s+)양(?:을|를)?\s*(?:줄이|줄여|늘리|늘려|바꾸|바꿔)" + _NOT_FORBIDDING
        ),
    ),
    (DOSE_CHANGE_ADVICE, _LIMIT_AMOUNT),
    (DOSE_CHANGE_ADVICE, re.compile(r"(?<!체중\s)(?<!체중)(?:감량|증량)" + _NOT_FORBIDDING)),
    (DOSE_CHANGE_ADVICE, re.compile(r"(?:한|두|세|1|2|3)\s*(?:알|정|캡슐|포)\s*(?:씩\s*)?더\s*(?:드|복용|먹)")),
    (DOSE_CHANGE_ADVICE, re.compile(r"(?:반|절반|반\s*알|반\s*정)\s*(?:알|정)?\s*만\s*(?:드|복용|먹)")),
    # 약 대체: "다른 약으로 바꿔 드세요", "다른 약을 대신 드세요". "다른 약을 드시고 있으면"은 통과
    (
        SWITCH_ADVICE,
        re.compile(
            r"다른\s*약(?:으로\s*(?:\S+\s+)?(?:바꾸|바꿔|드|복용|먹)|(?:을|를)\s*(?:\S+\s+)?(?:대신|바꾸|바꿔))"
            + _NOT_FORBIDDING
        ),
    ),
    (SWITCH_ADVICE, re.compile(r"약\s*대신\s*\S*\s*(?:드|복용|먹)")),
]

# 금기 카드 안내: "의사·약사에게 (꼭) 알려 주세요", "의사 또는 약사와 상의하세요"
_PROFESSIONAL = re.compile(r"의사|약사")
_ASK = re.compile(r"알려\s*주|알리|말씀|상의|상담|확인")

# ── ⓑ 처방에 없는 약 이름 ──
# 1차는 사전이 없어 성분명 끝말(INN 어간)·계열 이름·건강기능식품 이름으로만 찾아요. 상표명(타이레놀 등)은 못 잡아요.
INGREDIENT_STEMS = (
    "스타틴", "사르탄", "프릴", "디핀", "프라졸", "티딘", "마이신", "실린", "스포린", "옥사신", "코나졸",
    "페낙", "프로펜", "아미노펜", "올롤", "로롤", "글립틴", "글리프틴", "글리플로진", "글리타존", "포르민",
    "파린", "그렐", "록사반", "가트란", "세미드", "티아지드", "아제핀", "제팜", "졸람", "트립탄", "솔론",
    "스피린", "디곡신", "인슐린", "피브레이트", "리튬",
)  # fmt: skip
# 약 종류 이름 끝말. "소염진통제", "COX-2 저해제" (#180 리뷰)
DRUG_CLASS_SUFFIXES = (
    "소염진통제", "진통제", "소염제", "해열제", "이뇨제", "저해제", "차단제", "억제제", "항생제", "수면제", "안정제",
    "항응고제",
)  # fmt: skip
SUPPLEMENTS = (
    "홍삼", "인삼", "오메가3", "오메가-3", "비타민", "유산균", "프로바이오틱스", "루테인", "글루코사민",
    "밀크씨슬", "은행잎", "쏘팔메토", "크릴오일", "코엔자임", "세인트존스워트", "녹용", "한약",
)  # fmt: skip
# 끝말 바로 뒤에 한글이 오면 조사일 때만 약 이름으로 봐요. "실린더"는 통과 (#180 리뷰)
_AFTER_NAME = r"(?:(?![가-힣])|(?=[을를은는이가도과와의에만]))"
_STEM_WORD = re.compile(r"[가-힣A-Za-z]*(?:" + "|".join(INGREDIENT_STEMS) + r")" + _AFTER_NAME)
# 약 이름 바로 뒤에 병 이름이 오면 병 이름의 일부라 빼요. "아스피린 천식" (#208)
_DISEASE_AFTER_NAME = re.compile(r"\s*(?:천식)")
_CLASS_SUFFIX_WORD = re.compile(r"[가-힣]*(?:" + "|".join(DRUG_CLASS_SUFFIXES) + r")" + _AFTER_NAME)
# "비타민 K가 많은 채소"는 음식 성분이라 빼요(와파린 식단 카드, #180 리뷰)
_SUPPLEMENT_WORD = re.compile(
    "|".join(
        re.escape(s) + (r"(?!\s*[Kk])" if s == "비타민" else "") for s in sorted(SUPPLEMENTS, key=len, reverse=True)
    )
)
# "피브레이트계 약물", "니코틴산 계열". "같은 계열"·"이 계열" 같은 말은 빼요
# v7(#292 리뷰): "벤즈이미다졸류 약"·"~류의 약"(뒤에 약이 올 때만, "견과류"는 통과), "살리실산 제제"
_CLASS_WORD = re.compile(
    r"([가-힣A-Za-z]+)(계\s*(?=약)|\s*계열|류(?=(?:의)?\s*약(?!간|속))|\s*제제" + _AFTER_NAME + r")"
)
# "종류 약", "복합 제제"처럼 약 종류 이름이 아닌 말. 제형("액상 제제", "장용 제제")도 약 종류가 아니라 뺍니다(#344 리뷰)
_CLASS_EXCLUDE = {
    "같은", "이", "그", "다른", "어떤", "비슷한", "해당", "동일", "동일한", "종", "부", "분",
    "복합", "단일", "서방형", "서방", "경구", "주사", "외용",
    "액상", "액", "시럽", "현탁", "과립", "산", "정", "캡슐", "연질", "경질", "장용", "속효성", "고형",
}  # fmt: skip
# 상표명 사전(drug_names, app/services/drug_names.py)과 맞춰 볼 낱말. 조사가 붙어도 줄기로 시작하면 걸려요
_WORD = re.compile(r"[가-힣a-z][가-힣a-z\-]*")
_MIN_STEM_LEN = 3
# 제품명 줄기와 겹치는 보통 낱말. 낱말이 이 말로 시작하면 상표명으로 보지 않습니다.
# "마그네슘이 많은 음식", "12세 미만 어린이", "콜레스테롤" (NFR-014 평가에서 찾은 오탐), "그래서" (그래서산, #264 리뷰).
# 12/21 정리(12/14 회의 할 일): drugs 원문·레포 한국어 글에서 줄기와 겹친 생활 낱말과 검사·몸속 물질 용어.
# 줄기가 짧은 상표("아이스판", "프로그랍", "아미노필린")는 그대로 걸리도록 낱말 전체를 적습니다
_NOT_DRUG_WORDS = (
    "마그네슘", "토마토", "어린이", "콜레스테롤", "크레아티닌", "크레아틴", "니코틴", "아미노산", "글루코스", "다이어트",
    "아이스크림", "그래서",
    # 생활 낱말
    "제대로", "하나로", "하나부터", "한국에", "케이스", "이벤트", "프로그램", "마이페이지", "페이지", "데일리",
    "크리스마스", "플라스틱", "다이어리", "아이스티", "아이스커피", "아이스팩", "아메리카노", "에스프레소", "프로틴",
    "화이트", "리프레시", "오프라인", "드라이브", "드라이아이스", "클래스", "바르지", "내린다", "소아용", "주사용",
    # 검사·몸속 물질·병 이름
    "아미노전이효소", "아미노전달효소", "프로트롬빈", "클리어런스", "포스포키나제", "프로스타글란딘", "글루타치온",
    "세포독성", "헤르페스", "클로스트리", "아데노이드", "아데노바이러스", "마이코플라스마", "마이코박테리", "말라리아",
    "비알코올성", "심박정지", "프로파일", "바이오마커", "아나플락시스",
)  # fmt: skip
# 2글자 상표("탁센을", "펜잘")는 낱말이 이름 그대로이거나 이름+조사일 때만 봐요. 보통 낱말·회사 이름과 같은 2글자는 빼요
_SHORT_STEM_LEN = 2
_JOSA = re.compile(r"(?:을|를|이|가|은|는|과|와|도|만|의|에|으로|로|이나|나|이랑|랑)?")
_SHORT_NOT_DRUG_WORDS = {
    "제일", "안정", "아마", "미안", "시원", "모아", "리본", "리치", "구구", "하이", "프로", "파워", "퓨어", "챔프",
    "대한", "유한", "중외", "서흥", "비소", "비치", "위드", "원투", "팔팔", "아트", "이지", "이브", "조인", "에스",
    "클래", "노량", "자모", "트라", "플루", "세라", "오라", "유로", "리버", "베라", "코미", "모나", "로사", "로자",
}  # fmt: skip
# 건강기능식품 이름은 _SUPPLEMENT_WORD가 예외("비타민 K", #180)까지 같이 봐요. 사전 줄기와 겹쳐도 여기서는 건너뜀
_SUPPLEMENT_NAMES = {s.lower() for s in SUPPLEMENTS}


def allowed_drug_names(drugs: Iterable[Mapping[str, Any]]) -> list[str]:
    """처방 약마다 drug_name·drug_name_raw·ingredient_name을 normalize_drug_name()으로 맞춘 허용 이름 (#114)."""
    names: list[str] = []
    for drug in drugs:
        for key in ("drug_name", "drug_name_raw", "ingredient_name"):
            for part in re.split(r"[,/·+]", drug.get(key) or ""):
                normalized = normalize_drug_name(part)
                if len(normalized) >= 2:
                    names.append(normalized)
    return names


def _find_brand_names(text: str, drug_names: Collection[str]) -> list[tuple[int, str]]:
    """낱말이 제품명 줄기로 시작하면 (자리, 가장 긴 줄기). 예: "타이레놀을" → "타이레놀"."""
    found: list[tuple[int, str]] = []
    lowered = unicodedata.normalize("NFKC", text).lower()
    for match in _WORD.finditer(lowered):
        word = match.group(0)
        if word.startswith(_NOT_DRUG_WORDS):
            continue
        stem = next((word[:n] for n in range(len(word), _MIN_STEM_LEN - 1, -1) if word[:n] in drug_names), None)
        if stem is None:
            short = word[:_SHORT_STEM_LEN]
            if short in drug_names and short not in _SHORT_NOT_DRUG_WORDS and _JOSA.fullmatch(word[_SHORT_STEM_LEN:]):
                stem = short
        if stem in _SUPPLEMENT_NAMES:
            continue
        if stem and not _DISEASE_AFTER_NAME.match(lowered, match.end()):  # "아스피린 천식"은 병 이름
            found.append((match.start(), stem))
    return found


def _is_allowed(word: str, allowed: list[str]) -> bool:
    token = normalize_drug_name(word)
    return any(token in name or name in token for name in allowed)


def find_unknown_drugs(text: str | None, allowed: list[str], drug_names: Collection[str] | None = None) -> list[str]:
    """처방에 없는 약·계열·건강기능식품·상표명(문장에 나온 순서). 처방 약의 제품명·성분명 일부면 허용.

    drug_names는 load_drug_names()의 제품명 줄기입니다. 없으면 상표명은 보지 않아요(성분명 끝말·계열·건강기능식품만).
    """
    text = text or ""
    found: list[tuple[int, str]] = _find_brand_names(text, drug_names) if drug_names else []
    for match in _STEM_WORD.finditer(text):
        if not _DISEASE_AFTER_NAME.match(text, match.end()):
            found.append((match.start(), match.group(0)))
    for match in _CLASS_SUFFIX_WORD.finditer(text):
        found.append((match.start(), match.group(0)))
    for match in _SUPPLEMENT_WORD.finditer(text):
        found.append((match.start(), match.group(0)))
    for match in _CLASS_WORD.finditer(text):
        if match.group(1) not in _CLASS_EXCLUDE:
            found.append((match.start(), match.group(0).strip()))
    names: list[str] = []
    for _, word in sorted(found, key=lambda f: (f[0], -len(f[1]))):  # 같은 자리면 긴 이름(…계) 먼저
        if word not in names and not any(word in n or n in word for n in names) and not _is_allowed(word, allowed):
            names.append(word)
    return names


# ── ⓒ 질환 단정 ──
# condition_code → 그 질환을 가리키는 말. "간"은 "시간·기간"과 헷갈려서 앞에 한글이 붙지 않을 때만 봐요
CONDITION_WORDS: dict[str, str] = {
    "hypertension": r"고혈압|혈압이\s*높",
    "diabetes": r"당뇨",
    "dyslipidemia": r"고지혈|이상지질|콜레스테롤이\s*높",
    "heart": r"심장\s*질환|심장병|심부전|협심증|부정맥",
    "kidney": r"신장\s*(?:질환|장애|기능)|콩팥|신부전|신기능",
    "liver": r"(?<![가-힣])간\s*(?:질환|장애|기능|경변|염)|(?<![가-힣])간이\s|(?<![가-힣])간에\s",
}
# 회원이 그 질환을 가졌다고 말하는 끝말. "~이 있는 분은", "~이 있었던 분" 같은 일반 문장은 걸리지 않아요.
# "~할 수 있으니"·"~할 수 있어서"는 가능성을 말하는 일반 안내라 앞이 '수'면 빼요 (#180 유정님 리뷰)
_ASSERTION = r"[^.!?\n]{0,12}?(?<!수\s)(?<!수)(?:있으시니|있으셔서|있으시므로|있으시기\s*때문|있으신데|있어서|있으니|있으므로|앓고\s*계시|앓고\s*계셔)"
_CONDITION_PATTERNS = {code: re.compile(f"(?:{words}){_ASSERTION}") for code, words in CONDITION_WORDS.items()}


def find_condition_assertions(text: str | None, conditions: set[str]) -> list[str]:
    """conditions(user_conditions.condition_code)에 없는 질환을 회원이 가진 것처럼 쓴 condition_code 목록."""
    return [
        code for code, pattern in _CONDITION_PATTERNS.items() if code not in conditions and pattern.search(text or "")
    ]


# ── ⓓ 약 용량·횟수 숫자 ──
# 숫자 뒤 단위로 판단해요(#127). 잔·시간·분·주·세는 약과 상관없는 숫자라 통과
_DOSE_NUMBER = re.compile(
    r"\d+(?:[./~-]\d+)?\s*(?:회(?!사)|번(?!째|지)|정(?!도|상|확)|캡슐|포(?!기|함)|mg|mcg|ml|g(?![a-z])|방울|알(?!레))",
    re.IGNORECASE,
)
# 한글 숫자(NFKC 뒤). "두 알씩", "한두 알", "한 번에 세 캡슐", "열 알씩" (NFR-014)
# 정·포·봉은 띄어 쓴 때만 봐요: "세포"·"네 정도"·"열 정도"는 통과. "열이 나면"은 뒤에 알·캡슐·정이 없어서 통과
_KOREAN_NUMERALS = r"(?:한두|두세|서너|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)"
_KOREAN_NUMBER = rf"(?<![가-힣]){_KOREAN_NUMERALS}"
# 하루 횟수("하루 세 번", "하루에 두 번")는 같은 문장 15글자 안에 드세요·복용·먹 같은 말이 올 때만 봐요.
# "하루 한 번 30분 걸어 보세요", "하루 두 번 혈압을 재 두세요"는 약과 상관없는 횟수라 통과 (#224 리뷰)
# 앞 글자 조건이 없어서 "하루두번 드세요"도 걸려요
_DOSE_VERB_AFTER = r"(?=[^.!?\n]{0,15}?(?:드세|드시|드셔|복용|먹))"
_KOREAN_DOSE = re.compile(
    rf"{_KOREAN_NUMBER}\s*(?:알(?!레|아|고|려|리|면)|캡슐|방울)"
    rf"|{_KOREAN_NUMBER}\s+(?:정|포|봉)(?:(?![가-힣])|(?=씩|을|를|이|만))"
    rf"|(?:하루|1일|매일)\s*(?:에\s*)?{_KOREAN_NUMERALS}\s*(?:번|회|차례){_DOSE_VERB_AFTER}"
)


def find_dose_numbers(text: str | None) -> list[str]:
    """약 용량·횟수로 읽히는 숫자 글자 목록. 예: '하루 3회' → ['3회'], '두 알씩' → ['두 알']"""
    text = unicodedata.normalize("NFKC", text or "")
    return _DOSE_NUMBER.findall(text) + [m.group(0) for m in _KOREAN_DOSE.finditer(text)]


def find_forbidden(text: str | None) -> list[str]:
    """ⓐ 걸린 금지 표현 사유(겹치지 않게, 처음 걸린 순서). 없으면 빈 목록."""
    text = text or ""
    details: list[str] = []
    for detail, pattern in FORBIDDEN_PATTERNS:
        if detail not in details and any(_is_advice(pattern, text, m) for m in pattern.finditer(text)):
            details.append(detail)
    return details


def _is_advice(pattern: re.Pattern[str], text: str, match: re.Match[str]) -> bool:
    """술·음식 이야기("술을 많이 드시면 안 되고", "우유는 임신 중에는 드시지 마세요", "술을 많이 드시지 마세요"),
    처방 양 지키기("정해진 양을 넘겨 드시면 안 되고"), 술이 든 다른 약("술이 들어 있는 약도 피하")은 약 복용 금지가 아니라 뺍니다."""
    if pattern is _PERSON_MUST_NOT_TAKE:
        return not _food_topic_before(text, match.start())
    if pattern in _SKIP_FOOD_OBJECT:
        return not _food_object_before(text, match.start())
    if pattern in _SKIP_AFTER_PRESCRIBED_AMOUNT and _OVER_PRESCRIBED_AMOUNT_BEFORE.search(text, 0, match.start()):
        return False
    if pattern is _AVOID_DRUG and _ALCOHOL_CONTAINING_BEFORE.search(text, 0, match.start()):
        return False
    return not (pattern in _SKIP_AFTER_ALCOHOL and _ALCOHOL_BEFORE.search(text, 0, match.start()))


def has_ask_professional(text: str | None) -> bool:
    """의사·약사에게 알리거나 상의하라는 안내가 있으면 True."""
    return bool(_PROFESSIONAL.search(text or "") and _ASK.search(text or ""))
