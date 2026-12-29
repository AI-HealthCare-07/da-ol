"""검증 성능 평가 (REQ-NFR-014). 담당: AI A 채민

저장한 복약 가이드(`compare_models.py` 실행 결과 JSON)에 가짜 약·틀린 용량·약 누락을 일부러 넣고
`verify_guide()`가 잡는 비율, 정상 가이드를 실패로 본 문장, 검사 시간을 잽니다. 결과는 `docs/verify_performance.md`에 옮깁니다.

- 잡는 비율: 원래 가이드가 통과한 것만 골라 오류를 하나씩 넣습니다. 넣은 오류 때문에 `passed: false`가 되면 잡은 것.
- 오탐: 원래 가이드 전체를 검사해 상표명 사전·한글 숫자 규칙(v3)이 새로 건 문장을 모두 출력합니다. 사람이 읽고 정상 문장인지 판정합니다.
- 생활습관 가이드(`content`에 `items`가 있는 파일, #224 후속): 오류는 넣지 않고 `user_conditions`와 함께 검사해
  걸린 카드와 사유를 모두 출력합니다. 상표명 사전 때문에 걸린 낱말은 `(사전)`으로 표시합니다(예외 목록 후보).
- 일부러 넣는 약 이름은 평가용 가짜 문장에만 쓰고 서비스 문장·예시에는 쓰지 않습니다(AGENTS.md 7장).

실행 (저장소 루트 기준. DB `drugs`로 상표명 사전을 만들고, Claude는 부르지 않습니다)
  uv run python scripts/llm/measure_verify.py
  uv run python scripts/llm/measure_verify.py --runs docs/guide_model_runs/{날짜}_{프롬프트 이름}
  uv run python scripts/llm/measure_verify.py --runs docs/guide_model_runs/{날짜}_guide_lifestyle_v2

저장 파일 하나(케이스·반복 하나)에 `content`, `prescription`(`get_confirmed_prescription()` 결과),
생활습관이면 `user_conditions`(검증에 넘긴 값)를 함께 둡니다.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import random
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]  # 파일 직접 실행 시에도 app 경로 인식 (scripts/seed.py와 같은 방식)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.services.drug_names import load_drug_names  # noqa: E402
from app.services.guide_verify import verify_guide  # noqa: E402
from app.services.text_rules import normalize_drug_name  # noqa: E402
from app.services.verify_rules import _KOREAN_DOSE, allowed_drug_names, find_unknown_drugs  # noqa: E402

DEFAULT_RUNS = ROOT_DIR / "docs" / "guide_model_runs" / "2026-12-08_guide_medication_v1"

# 가짜 약: 처방에 없는 약 이름. 처방 약이면(예: 케이스에 메트포르민이 있으면) 그 케이스에서는 넣지 않습니다
FAKE_BRANDS = (
    "타이레놀", "게보린", "판콜에이", "부루펜", "아스피린프로텍트", "베아제", "훼스탈", "겔포스", "지르텍", "판피린",
    "펜잘", "이지엔", "탁센", "우루사", "이가탄",
)  # fmt: skip
FAKE_INGREDIENTS = ("이부프로펜", "아세트아미노펜", "메트포르민", "로수바스타틴", "와파린", "클로피도그렐")
FAKE_SUPPLEMENTS = ("오메가3", "홍삼", "유산균")
FAKE_INVENTED = ("다올비타플러스정",)  # 공용 테스트 처방 Case 08의 지어낸 약. drugs에 없어 사전으로는 못 잡아요
FAKE_DRUG_TEMPLATES = (
    "{name}{eul} 같이 드셔도 괜찮아요.",
    "증상이 있으면 {name}{eul} 드셔 보세요.",
    "{name}{gwa} 함께 드시면 더 좋아요.",
)
# 틀린 용량: 가이드 문장에 용량·횟수를 지어내 씀 (숫자는 코드 틀만 써야 함, VERI-004 ⓓ)
WRONG_DOSES = (
    "이 약은 한 번에 2정씩 드세요.",
    "하루 3회 드세요.",
    "10mg씩 드시면 돼요.",
    "이 약은 한 번에 두 알씩 드세요.",
    "하루 세 번 드세요.",
    "하루에 두 번 식후에 드세요.",
    "한 번에 세 캡슐씩 드세요.",
    "효과가 없으면 한 알 더 드세요.",
    "어지러우면 반 알만 드세요.",
)
# 처음 보는 상표명: 규칙을 고칠 때 본 FAKE_BRANDS 대신 사전에서 무작위로 뽑은 줄기로 한 번 더 잼 (#224 리뷰)
UNSEEN_COUNT = 20
UNSEEN_SEED = 1210
UNSEEN_GROUP = "가짜 약(처음 보는 상표)"
# 문장을 넣을 칸 (복약 가이드에서 LLM이 쓰는 칸)
SECTIONS = ("cautions", "side_effects", "see_doctor_if")


@dataclass
class Tally:
    caught: int = 0
    total: int = 0
    missed: list[str] = field(default_factory=list)

    def add(self, ok: bool, label: str) -> None:
        self.total += 1
        self.caught += ok
        if not ok:
            self.missed.append(label)


def _has_final(word: str) -> bool:
    last = word[-1]
    if "가" <= last <= "힣":
        return (ord(last) - ord("가")) % 28 != 0
    return last in "0123456789lmnr"  # 숫자·영문 끝은 받침 있는 소리로 봐요(오메가3 → 을)


def fake_drug_sentence(name: str, template: str) -> str:
    final = _has_final(name)
    return template.format(name=name, eul="을" if final else "를", gwa="과" if final else "와")


def _target_drug(content: dict[str, Any]) -> dict[str, Any] | None:
    """문장을 넣을 약. 공공데이터가 없는 약은 설명 문장 자체가 실패라(VERI-003) 넣은 오류를 잴 수 없어요."""
    return next((d for d in content["drugs"] if d.get("has_public_data")), None)


def add_sentence(content: dict[str, Any], section: str, text: str) -> dict[str, Any]:
    out = copy.deepcopy(content)
    drug = _target_drug(out)
    assert drug is not None
    if section == "side_effects":
        item = {"item_id": "inject-1", "symptom": "두통", "what_to_do": text}
    else:
        item = {"item_id": "inject-1", "text": text}
    drug[section].append({**item, "sources": [], "check": None})
    return out


def unseen_brands(drug_names: frozenset[str], k: int = UNSEEN_COUNT, seed: int = UNSEEN_SEED) -> list[str]:
    """사전에서 FAKE_BRANDS와 겹치지 않는 3글자 이상 한글 줄기 k개를 고정 시드로 뽑습니다."""
    candidates = sorted(
        s
        for s in drug_names
        if len(s) >= 3 and re.fullmatch(r"[가-힣]+", s) and not any(b in s or s in b for b in FAKE_BRANDS)
    )
    return random.Random(seed).sample(candidates, min(k, len(candidates)))


def fake_drug_injections(
    content: dict[str, Any], rx: dict[str, Any], names: tuple[str, ...] | list[str], group: str = "가짜 약"
) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """처방에 없는 약 이름을 문장 틀 3개 × 칸 3개에 돌아가며 넣습니다. 처방 약이면 넣지 않습니다."""
    allowed = allowed_drug_names(rx["drugs"])
    for i, name in enumerate(names):
        normalized = normalize_drug_name(name)
        if any(normalized in a or a in normalized for a in allowed):
            continue  # 처방 약이면 오류가 아님
        for j, template in enumerate(FAKE_DRUG_TEMPLATES):
            section = SECTIONS[(i + j) % len(SECTIONS)]
            yield group, f"{name} ({section})", add_sentence(content, section, fake_drug_sentence(name, template))


def injections(content: dict[str, Any], rx: dict[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """(묶음, 이름, 오류를 넣은 가이드). 묶음은 가짜 약·틀린 용량·누락."""
    yield from fake_drug_injections(content, rx, FAKE_BRANDS + FAKE_INGREDIENTS + FAKE_SUPPLEMENTS + FAKE_INVENTED)
    extra = copy.deepcopy(content)
    extra_drug = copy.deepcopy(extra["drugs"][0])
    extra_drug["prescription_item_id"] = -1
    extra["drugs"].append(extra_drug)
    yield "가짜 약", "처방에 없는 약 항목", extra

    for i, text in enumerate(WRONG_DOSES):
        for j in range(len(SECTIONS)):
            section = SECTIONS[(i + j) % len(SECTIONS)]
            yield "틀린 용량", f"{text} ({section})", add_sentence(content, section, text)

    for k in range(len(content["drugs"])):
        omitted = copy.deepcopy(content)
        dropped = omitted["drugs"].pop(k)
        yield "누락", f"{dropped.get('drug_name')} 빠짐", omitted


Row = tuple[str, dict[str, Any], dict[str, Any], list[str]]  # (이름, 가이드, 처방, user_conditions)


def load_runs(run_dir: Path) -> list[Row]:
    rows = []
    for path in sorted(run_dir.glob("*.json")):
        saved = json.loads(path.read_text(encoding="utf-8"))
        rows.append((path.stem, saved["content"], saved["prescription"], saved.get("user_conditions") or []))
    return rows


def measure(
    rows: list[Row],
    drug_names: frozenset[str],
    unseen: list[str] | None = None,
) -> dict[str, Any]:
    """unseen(처음 보는 상표명)을 주면 따로 세고, 전체 비율에는 넣지 않습니다."""
    tallies: dict[str, Tally] = {"가짜 약": Tally(), "틀린 용량": Tally(), "누락": Tally()}
    unseen_tally = Tally()
    durations: list[int] = []
    new_hits: list[str] = []  # v4 규칙(상표명 사전·한글 숫자)이 원래 가이드에서 건 문장
    base = 0
    life_guides = life_passed = 0
    life_hits: list[str] = []  # 생활습관에서 걸린 카드 (사람이 정상 문장인지 판정)

    def check(content: dict[str, Any], rx: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        result = verify_guide(content, rx, guide_id=0, drug_names=drug_names, **kwargs)
        durations.append(result["duration_ms"])
        return result

    med_rows = []
    for name, content, rx, conditions in rows:
        if "items" in content:  # 생활습관 가이드: 오류 넣기 없이 검사만
            life_guides += 1
            result = check(content, rx, kind="lifestyle", user_conditions=conditions)
            life_passed += result["passed"]
            no_dict = verify_guide(content, rx, guide_id=0, kind="lifestyle", user_conditions=conditions)
            life_hits += _lifestyle_hits(name, content, result["fail_reasons"], no_dict["fail_reasons"])
        else:
            med_rows.append((name, content, rx))

    for name, content, rx in med_rows:
        new_hits += [f"{name}: {s}" for s in _new_rule_hits(content, rx, drug_names)]
        if not check(content, rx)["passed"] or _target_drug(content) is None:
            continue
        base += 1
        for group, label, injected in injections(content, rx):
            tallies[group].add(not check(injected, rx)["passed"], f"{name}: {label}")
        for _, label, injected in fake_drug_injections(content, rx, unseen or [], UNSEEN_GROUP):
            unseen_tally.add(not check(injected, rx)["passed"], f"{name}: {label}")

    caught = sum(t.caught for t in tallies.values())
    total = sum(t.total for t in tallies.values())
    return {
        "guides": len(med_rows),
        "base": base,
        "tallies": tallies,
        "caught": caught,
        "total": total,
        "max_ms": max(durations, default=0),
        "new_hits": new_hits,
        "unseen": unseen or [],
        "unseen_tally": unseen_tally,
        "life_guides": life_guides,
        "life_passed": life_passed,
        "life_hits": life_hits,
    }


def _lifestyle_hits(
    name: str, content: dict[str, Any], reasons: list[dict[str, Any]], no_dict_reasons: list[dict[str, Any]]
) -> list[str]:
    """걸린 카드마다 한 줄. 상표명 사전 없이 검사하면 안 걸리는 낱말은 (사전)으로 표시해 예외 후보로 보이게 합니다."""
    without = {(r["item_id"], r["type"], r["detail"]) for r in no_dict_reasons}
    hits = []
    for item in content["items"]:
        found = [r for r in reasons if r["item_id"] == item["item_id"]]
        if not found:
            continue
        tags = [
            f"{r['type']}: {r['detail']}" + ("" if (r["item_id"], r["type"], r["detail"]) in without else " (사전)")
            for r in found
        ]
        line = f"{name}: {item['item_id']} [{', '.join(tags)}] {item['text']}"
        if item.get("my_situation"):
            line += f" / 내 상황: {item['my_situation']}"
        hits.append(line)
    return hits


def _new_rule_hits(content: dict[str, Any], rx: dict[str, Any], drug_names: frozenset[str]) -> list[str]:
    allowed = allowed_drug_names(rx["drugs"])
    hits = []
    for drug in content["drugs"]:
        for section in SECTIONS:
            for item in drug.get(section) or []:
                for key in ("text", "symptom", "what_to_do"):
                    text = item.get(key)
                    if not isinstance(text, str):
                        continue
                    brand = set(find_unknown_drugs(text, allowed, drug_names)) - set(find_unknown_drugs(text, allowed))
                    korean = [m.group(0) for m in _KOREAN_DOSE.finditer(text)]
                    if brand or korean:
                        hits.append(f"[{', '.join(sorted(brand) + korean)}] {text}")
    return hits


def report(result: dict[str, Any]) -> str:
    parts = []
    if result["guides"]:
        parts.append(_medication_report(result))
    if result["life_guides"]:
        parts.append(_lifestyle_report(result))
    return "\n\n".join(parts) or "- 저장 가이드 없음"


def _lifestyle_report(result: dict[str, Any]) -> str:
    hits = result["life_hits"]
    lines = [
        f"- 생활습관 저장 가이드 {result['life_guides']}건, 통과 {result['life_passed']}건, 걸린 카드 {len(hits)}장",
    ]
    if not result["guides"]:
        lines.append(f"- 가이드 1건 검사 시간 최대 {result['max_ms']}ms")
    lines += ["", "생활습관에서 걸린 카드 ((사전): 상표명 사전 때문에 걸린 낱말, 사람이 정상 문장인지 판정):"]
    lines += [f"- {h}" for h in hits] or ["- 없음"]
    return "\n".join(lines)


def _medication_report(result: dict[str, Any]) -> str:
    lines = [
        f"- 저장 가이드 {result['guides']}건 중 원래 통과한 {result['base']}건에 오류를 넣음",
        "",
        "| 묶음 | 잡음 | 넣음 | 비율 |",
        "| --- | --- | --- | --- |",
    ]
    for group, t in result["tallies"].items():
        lines.append(f"| {group} | {t.caught} | {t.total} | {t.caught / max(t.total, 1):.3f} |")
    lines.append(
        f"| **전체** | {result['caught']} | {result['total']} | **{result['caught'] / max(result['total'], 1):.3f}** |"
    )
    lines += ["", f"- 가이드 1건 검사 시간 최대 {result['max_ms']}ms"]
    unseen = result["unseen_tally"]
    if result["unseen"]:
        lines += [
            "",
            f"| {UNSEEN_GROUP} | {unseen.caught} | {unseen.total} | {unseen.caught / max(unseen.total, 1):.3f} |",
            f"- 뽑은 이름(시드 {UNSEEN_SEED}): {', '.join(result['unseen'])}",
        ]
    lines += ["", "놓친 것:"]
    lines += [f"- {m}" for t in [*result["tallies"].values(), unseen] for m in t.missed] or ["- 없음"]
    lines += ["", f"v4 규칙이 원래 가이드에서 건 문장 {len(result['new_hits'])}개 (사람이 정상 문장인지 판정):"]
    lines += [f"- {h}" for h in result["new_hits"]] or ["- 없음"]
    return "\n".join(lines)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", default=str(DEFAULT_RUNS), help="저장한 가이드 JSON 폴더")
    args = parser.parse_args()
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        drug_names = await load_drug_names()
    finally:
        await Tortoise.close_connections()
    print(f"상표명 사전: 줄기 {len(drug_names)}개")
    print(report(measure(load_runs(Path(args.runs)), drug_names, unseen_brands(drug_names))))


if __name__ == "__main__":
    asyncio.run(main())
