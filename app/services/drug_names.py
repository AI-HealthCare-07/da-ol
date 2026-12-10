"""drugs 제품명 사전 (API 명세서 6-4 load_drug_names(), VERI-004 ⓑ 상표명, NFR-014). 담당: AI A 채민

verify_guide()가 처방에 없는 상표명(예: "타이레놀을 같이 드세요")을 찾을 때 쓰는 제품명 줄기입니다.
- drug_name_stems(name): normalize_drug_name()으로 맞춘 제품명 하나 → 줄기 집합
- build_drug_names(names): 제품명 목록 → 줄기 frozenset (DB 없이 테스트할 때 씀). 제품 2개 이상이 같이 쓰는
  앞부분(상표 이름)도 줄기로 넣어요. 예: "판피린큐액"·"판피린티정" → "판피린"
  2글자 상표("탁센", "펜잘")는 제형을 뺀 이름이 2글자이고 같은 이름으로 시작하는 제품이 2개 이상일 때만 넣어요.
  2글자 줄기는 verify_rules가 "이름+조사"와 딱 맞을 때만 봐요(보통 낱말과 겹치기 쉬워서)
- load_drug_names(): drugs.item_name_norm을 처음 한 번 읽어 서버 메모리에 둡니다. drugs는 사전 적재라
  서버가 떠 있는 동안 바뀌지 않습니다(ARCHITECTURE D7 검증 사전).
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable

from app.models.drugs import Drug

# 줄기는 3글자 이상만 씁니다. "위", "비타" 같은 짧은 줄기는 보통 낱말과 겹쳐요. 2글자 상표는 아래 규칙으로 따로
MIN_STEM_LEN = 3
SHORT_STEM_LEN = 2

# 이름 앞쪽 글자(한글·영문·하이픈). 숫자·괄호·슬래시 앞에서 끊어요. "타이레놀정500mg" → "타이레놀정"
_HEAD = re.compile(r"[가-힣a-z][가-힣a-z\-]*")
# 줄기 끝의 제형. "타이레놀정" → "타이레놀", "게보린소프트연질캡슐" → "게보린소프트"
_FORM_SUFFIX = re.compile(
    r"(.+?)(?:서방정|장용정|츄어블정|발포정|필름코팅정|연질캡슐|경질캡슐|캡슐|건조시럽|시럽|현탁액|내복액|주사액|점안액|점이액"
    r"|정|액|과립|산|주|겔|크림|연고|패치|좌제|스프레이|로션|트로키|환|엑스)$"
)

_HANGUL_ONLY = re.compile(r"[가-힣]+")

_cache: frozenset[str] | None = None


def drug_name_stems(name: str) -> set[str]:
    """정규화한 제품명 하나의 줄기. 예: "판콜에이내복액" → {"판콜에이내복액", "판콜에이"}"""
    head = _HEAD.match(name or "")
    if not head:
        return set()
    stem = head.group(0).strip("-")
    stems = {stem}
    form = _FORM_SUFFIX.match(stem)
    if form:
        stems.add(form.group(1).strip("-"))
    return {s for s in stems if len(s) >= MIN_STEM_LEN}


def build_drug_names(names: Iterable[str]) -> frozenset[str]:
    """제품명 목록(item_name_norm) → 줄기 모음. 각 이름의 줄기 + 제품 2개 이상이 같이 쓰는 한글 앞부분(3글자 이상)."""
    stems: set[str] = set()
    heads_by_prefix: dict[str, set[str]] = defaultdict(set)
    short_cores: set[str] = set()
    for name in names:
        stems |= drug_name_stems(name)
        head = _HEAD.match(name or "")
        if not head:
            continue
        word = head.group(0).strip("-")
        for n in range(SHORT_STEM_LEN, len(word) + 1):
            if _HANGUL_ONLY.fullmatch(word[:n]):
                heads_by_prefix[word[:n]].add(word)
        form = _FORM_SUFFIX.match(word)
        core = form.group(1) if form else word
        if len(core) == SHORT_STEM_LEN and _HANGUL_ONLY.fullmatch(core):
            short_cores.add(core)
    families = {prefix for prefix, heads in heads_by_prefix.items() if len(heads) >= 2}
    stems |= {p for p in families if len(p) >= MIN_STEM_LEN}
    stems |= short_cores & families
    return frozenset(stems)


async def load_drug_names() -> frozenset[str]:
    """drugs 제품명 줄기. 처음 부를 때만 DB를 읽습니다(약 3.5만 건)."""
    global _cache
    if not _cache:  # drugs가 비어 있을 때 읽은 빈 사전은 남기지 않음(새 DB에서 적재 전에 서버가 먼저 뜬 경우)
        names = await Drug.all().values_list("item_name_norm", flat=True)
        _cache = build_drug_names(n for n in names if isinstance(n, str))
    return _cache


def clear_drug_names_cache() -> None:
    """테스트에서 drugs를 바꾼 뒤 다시 읽게 합니다."""
    global _cache
    _cache = None
