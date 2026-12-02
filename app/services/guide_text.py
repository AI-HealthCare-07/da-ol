"""가이드 '먹는 법' 문장(easy_text) 만들기 (API 명세서 7-1·7-7, VERI-001).

- build_easy_text(drug): 확정 처방의 약 하나 → 쉬운 말 한 문장.
- 7-1 가이드 조회와 채민님 verify_guide()(VERI-001)가 같이 부릅니다.
  같은 ConfirmedDrug면 항상 같은 글자가 나와야 해서 시각·랜덤 값을 쓰지 않습니다.
- 숫자(횟수·용량·분)는 확정 처방 값만 옮기고, 모르는 복용 시간은 지어내지 않습니다.
"""

from app.dtos.prescription import ConfirmedDose, ConfirmedDrug

TIMES_KO = {1: "한 번", 2: "두 번", 3: "세 번", 4: "네 번"}
MEAL_KO = {"breakfast": "아침", "lunch": "점심", "dinner": "저녁"}
# 먹는 약이 분명할 때만 "드세요", 그 밖에는 "사용하세요"(AGENTS.md 7장 의료 안전)
TAKE_WORDS = {"do": "드세요", "time": "드시는 시간은", "can": "드실 수 있어요"}
USE_WORDS = {"do": "사용하세요", "time": "사용하시는 시간은", "can": "사용하실 수 있어요"}
# 이름에 이 말이 있으면 먹지 않는 약으로 봐요. 공공데이터에 먹는 약으로 잘못 들어간 점안액이 있어서 is_oral보다 먼저 봐요
# ('질정'은 도네페질정·세프로질정 같은 먹는 약에도 들어가서 이 목록에서 제외, 공공데이터와 일치하지 않은 약일 때만 따로 확인)
NOT_ORAL_IN_NAME = (
    "점안",
    "점이",
    "점비",
    "외용",
    "연고",
    "크림",
    "로션",
    "패치",
    "플라스타",
    "좌제",
    "좌약",
    "스프레이",
    "흡입",
    "가글",
    "주사",
    "정주",
    "의료용",
)
# 공공데이터에서 못 찾은 약은 이름이나 용량 단위에 이 말이 있을 때만 먹는 약으로 봐요("액"·"mL"는 시럽과 안약에 다 써서 빼요)
ORAL_IN_NAME = ("정", "캡슐", "시럽", "과립", "내용액")
ORAL_UNITS = ("정", "캡슐", "포", "알")


def _times(n: int) -> str:
    """2 → '두 번'"""
    return TIMES_KO.get(n, f"{n}번")


def _amount(drug: ConfirmedDrug) -> str:
    """'1정씩 '. 숫자로 읽지 못한 용량(예: '적당량')은 '씩' 없이."""
    text = drug["dose_per_time"]["text"].strip()
    if not text:
        return ""
    return f"{text}씩 " if drug["dose_per_time"]["parsed"] else f"{text} "


def _base(dose: ConfirmedDose) -> str | None:
    """끼니를 뺀 때. 예: '식사 후 30분', '식사 30분 전', '자기 전'. 모르거나 1차에 없는 조건은 None."""
    timing, offset = dose["timing"], dose["offset_min"]
    if timing == "after_meal":
        return f"식사 후 {offset}분" if offset else "식사 후"
    if timing == "before_meal":
        return f"식사 {offset}분 전" if offset else "식사 전"
    if timing == "bedtime":
        return "자기 전"
    return None


def _meal(dose: ConfirmedDose) -> str:
    """식전·식후 회차의 끼니 이름. 모르면 빈 글자."""
    if dose["timing"] not in ("after_meal", "before_meal"):
        return ""
    return MEAL_KO.get(dose["meal"] or "", "")


def _join_meals(meals: list[str]) -> str:
    """['아침', '저녁'] → '아침과 저녁 ', ['아침', '점심', '저녁'] → '아침, 점심, 저녁 '. 하나라도 모르면 빈 글자."""
    if not meals or not all(meals):
        return ""
    if len(meals) == 2:
        return f"{meals[0]}과 {meals[1]} "  # 아침·점심·저녁 모두 받침이 있어 '과'
    return ", ".join(meals) + " "


def _taken_by_mouth(drug: ConfirmedDrug) -> bool:
    """먹는 약이 분명하면 True. 먹지 않는 약이거나 알 수 없으면 False."""
    names = f"{drug['drug_name']} {drug['drug_name_raw']}"
    if any(word in names for word in NOT_ORAL_IN_NAME):
        return False
    if drug["has_public_data"]:
        return drug["is_oral"] is True
    # 공공데이터와 일치하지 않는 약 이름에 '질정'이 있으면 "사용하세요"를 출력합니다(질에 넣는 약에 "드세요" 출력 방지).
    if "질정" in names:
        return False
    unit = drug["dose_per_time"]["unit"] or ""
    return any(word in names for word in ORAL_IN_NAME) or unit in ORAL_UNITS


def build_easy_text(drug: ConfirmedDrug) -> str:
    """약 하나의 먹는 법 문장. 예: '하루 두 번, 아침과 저녁 식사 후 30분에 1캡슐씩 드세요.'"""
    amount = _amount(drug)
    words = TAKE_WORDS if _taken_by_mouth(drug) else USE_WORDS
    check_time = f"{words['time']} 의사·약사에게 확인해 주세요."

    # 1. 필요시 약
    if drug["is_as_needed"]:
        limit = drug["times_per_day"]
        text = f"필요할 때 {amount}{words['do']}."
        return f"{text} 하루 {_times(limit)}까지 {words['can']}." if limit else text

    doses = drug["doses"]
    count = drug["times_per_day"] or len(doses)
    bases = [b for b in (_base(d) for d in doses) if b is not None]

    # 2. 복용 시간을 모르는 회차가 있으면 때를 지어내지 않음
    if not bases or len(bases) < len(doses):
        return f"하루 {_times(count)}, {amount}{words['do']}. {check_time}"

    # 3. 회차의 때가 모두 같으면 끼니를 묶어서: '아침과 저녁 식사 후 30분에'
    meals = [_meal(d) for d in doses]
    if len(set(bases)) == 1:
        return f"하루 {_times(count)}, {_join_meals(meals)}{bases[0]}에 {amount}{words['do']}."

    # 4. 회차마다 다르면 괄호 안에 차례대로: '하루 두 번(아침 식사 후 30분, 자기 전) 1정씩 드세요.'
    labels = [f"{m} {b}" if m else b for m, b in zip(meals, bases, strict=True)]
    return f"하루 {_times(count)}({', '.join(labels)}) {amount}{words['do']}."
