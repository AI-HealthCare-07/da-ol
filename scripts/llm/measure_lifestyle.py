"""공용 테스트 처방 `13`건으로 생활습관 가이드를 생성하고 검증 통과 실패 카드 비율을 측정합니다 (`12/14` 회의 항목, 담당: AI B 유정).

수행 절차:
  1) `scripts/seed_data.json` 케이스마다 `record_medication.load_drugs()`로 약을 조회하고, 측정 프로필별 주제로 카드를 구성합니다.
  2) 카드가 존재하면 실제 Claude(`guide_lifestyle_v2`)를 호출하고, 앱과 동일한 순서로 `verify_guide(kind="lifestyle")` 검증 후 `apply_lifestyle_fallbacks()`로 대체합니다(명세 `7-1` 비고 표 기준: 금기 카드는 고정 문구로 대체하고 그 외 카드는 제외합니다).
  3) 실행마다 `docs/guide_model_runs/{날짜}_{프롬프트 이름}/{프로필}_case{N}_{회차}.json` 경로에 `model`, `content`, `prescription`, `user_conditions`를 저장합니다(`measure_verify.py --runs` 입력 형식, `#286`).
     측정 중에는 `{날짜}_{프롬프트 이름}_tmp/`에 저장하고, 전체 실행 완료 후 결과 폴더로 교체합니다(중단 시 기존 결과 유지).
  4) 요약 표와 검증 통과 실패 카드 목록을 `docs/guide_model_runs/{날짜}_{프롬프트 이름}.md`에 저장합니다.

사전 준비: `record_medication.py`와 동일하며(`.env` 키 설정, DB·`drugs` 적재, `register_prompts.py` 실행) 진행합니다.

실행 방법(저장소 루트 기준, 카드가 존재하는 케이스 수 × 프로필 수 × 반복 수만큼 Claude를 호출합니다):
  uv run python scripts/llm/measure_lifestyle.py --dry-run     # Claude 호출 없이 케이스·프로필별 카드 수만 출력
  uv run python scripts/llm/measure_lifestyle.py --repeat 3
  uv run python scripts/llm/measure_lifestyle.py --repeat 3 --overwrite   # 같은 날 결과 폴더가 있으면 삭제 후 재측정(미지정 시 중단)

개인정보 안내: 처방과 프로필은 모두 가상 데이터로 구성되어 있으며, 실제 회원 정보로는 실행하지 않습니다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]  # 파일 직접 실행 시에도 app 경로 인식 (scripts/seed.py와 같은 방식)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.client import LlmCallFailed, build_llm_client  # noqa: E402
from app.core.llm.prompts import prompt_model  # noqa: E402
from app.services.drug_names import load_drug_names  # noqa: E402
from app.services.guide_verify import verify_guide  # noqa: E402
from app.services.lifestyle_guide import (  # noqa: E402
    LIFESTYLE_PROMPT,
    LifestyleDrug,
    LifestyleFormatError,
    LifestyleWriter,
    apply_lifestyle_fallbacks,
    apply_llm_text,
    build_cards,
    build_content,
)
from app.services.lifestyle_rules import LifestyleProfile, topics_for  # noqa: E402
from app.services.medication_guide import MedicationDrug  # noqa: E402
from app.services.verify_rules import VERIFY_RULES_VERSION  # noqa: E402
from scripts.llm.compare_models import finish_run, start_run, to_prescription  # noqa: E402
from scripts.llm.record_medication import load_drugs  # noqa: E402

OUT_DIR = ROOT_DIR / "docs" / "guide_model_runs"
DEFAULT_CASES = ",".join(str(n) for n in range(1, 14))
# 측정 프로필 (가상 데이터). 임신·수유는 65세 이상 프로필과 분리
PROFILES: dict[str, LifestyleProfile | None] = {
    # 건강 프로필 없음 → 공통 주제만 (7-1 used_default_profile)
    "default": None,
    # 음주·흡연·신장·간·65세 이상
    "full": LifestyleProfile(drinks_per_week=3, is_smoker=True, condition_codes=frozenset({"kidney", "liver"}), age=70),
    # 임신·수유
    "pregnant": LifestyleProfile(is_pregnant_or_nursing=True, age=32),
}


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default=DEFAULT_CASES, help="seed_data.json의 case_no, 쉼표로 구분")
    p.add_argument("--profiles", default=",".join(PROFILES), help="측정 프로필, 쉼표로 구분")
    p.add_argument("--repeat", type=int, default=1, help="케이스·프로필마다 부르는 횟수")
    p.add_argument("--dry-run", action="store_true", help="Claude를 부르지 않고 카드 수만 출력")
    p.add_argument("--overwrite", action="store_true", help="같은 날 결과를 삭제 후 재측정")
    return p.parse_args()


def to_lifestyle_drugs(drugs: list[MedicationDrug]) -> list[LifestyleDrug]:
    """공공데이터와 이어진 약만 `LifestyleDrug`로 변환합니다(`guide_service._lifestyle_drugs()`와 같은 기준)."""
    return [
        LifestyleDrug(
            prescription_item_id=d.prescription_item_id,
            drug_id=d.drug_id,
            drug_name=d.drug_name,
            precautions=d.precautions,
            data_source=d.data_source,
            data_fetched_at=d.data_fetched_at,
        )
        for d in drugs
        if d.drug_id is not None and d.data_source is not None and d.data_fetched_at is not None
    ]


def user_conditions(profile: LifestyleProfile | None) -> list[str]:
    """검증에 넘기는 기저질환 코드 (`guide_service._write_lifestyle()`와 같은 값)."""
    return sorted(profile.condition_codes) if profile else []


def check_row(row: dict[str, Any], drug_names: frozenset[str]) -> dict[str, Any]:
    """앱과 같은 순서로 검증·대체해 status·item_checks·fail_reasons·final을 채웁니다."""
    row["item_checks"], row["fail_reasons"], row["final"] = {}, [], None
    content = row["content"]
    if content is None:  # 생성 실패 결과는 status 유지
        return row
    result = verify_guide(
        content,
        row["prescription"],
        guide_id=0,
        kind="lifestyle",
        user_conditions=row["user_conditions"],
        drug_names=drug_names,
    )
    row["item_checks"], row["fail_reasons"] = result["item_checks"], result["fail_reasons"]
    if any(r["item_id"] is None for r in result["fail_reasons"]):
        row["status"] = "실패(약 단위)"
    elif result["item_checks"]:
        row["status"] = "대체"
        row["final"] = apply_lifestyle_fallbacks(content, result["item_checks"])
    else:
        row["status"] = "통과" if content["items"] else "카드 없음"
        row["final"] = content
    return row


def card_counts(row: dict[str, Any]) -> tuple[int, int, int]:
    """(카드 수, 고정 문장으로 대체한 금기 카드 수, 제외한 카드 수)"""
    items = (row["content"] or {}).get("items", [])
    hit = [item for item in items if item["item_id"] in row["item_checks"]]
    fallback = sum(bool(item["is_contraindication"]) for item in hit)
    return len(items), fallback, len(hit) - fallback


def summary_table(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| 프로필 | 실행 | 카드 없음 | 통과 | 대체 | 실패 | 카드 | 고정 문장 대체 | 제외 | 검증 통과 실패 비율 |",
        "|" + " --- |" * 10,
    ]
    for profile in dict.fromkeys(r["profile"] for r in rows):
        mine = [r for r in rows if r["profile"] == profile]
        cards = fallback = removed = 0
        for r in mine:
            c, f, x = card_counts(r)
            cards, fallback, removed = cards + c, fallback + f, removed + x
        ratio = f"{(fallback + removed) / cards:.0%}" if cards else "-"
        lines.append(
            f"| `{profile}` | {len(mine)} | {sum(r['status'] == '카드 없음' for r in mine)}"
            f" | {sum(r['status'] == '통과' for r in mine)} | {sum(r['status'] == '대체' for r in mine)}"
            f" | {sum(r['status'].startswith('실패') for r in mine)} | {cards} | {fallback} | {removed} | {ratio} |"
        )
    return "\n".join(lines)


def hit_lines(rows: list[dict[str, Any]]) -> list[str]:
    """검증 통과 실패한 카드마다 한 줄: 위치, 처리(대체·제외), 사유, 문장."""
    lines = []
    for r in rows:
        for item in (r["content"] or {}).get("items", []):
            reasons = [f"{x['type']}: {x['detail']}" for x in r["fail_reasons"] if x["item_id"] == item["item_id"]]
            if not reasons:
                continue
            action = "대체" if item["is_contraindication"] else "제외"
            lines.append(
                f"- {r['profile']} case{r['case']:02d} {r['run']}회 `{item['item_id']}` {item['topic']} {action}"
                f" [{', '.join(reasons)}] {item['text']}"
            )
    return lines


def report(rows: list[dict[str, Any]]) -> str:
    cases = list(dict.fromkeys(r["case"] for r in rows))
    repeat = max(r["run"] for r in rows)
    failed = [
        f"- {r['profile']} case{r['case']:02d} {r['run']}회: {r['status']}"
        for r in rows
        if r["status"].startswith("실패")
    ]
    header = (
        f"# 생활습관 가이드 13건 측정 기록 ({LIFESTYLE_PROMPT.name})\n\n"
        f"> 기록일: {date.today().isoformat()} · 케이스: {cases} · 반복: {repeat}"
        f" · 모델: {prompt_model(LIFESTYLE_PROMPT)} · 검증 규칙: {VERIFY_RULES_VERSION}\n"
    )
    profiles = "\n".join(f"- `{name}`: {topics_for(p)}" for name, p in PROFILES.items())
    hits = "\n".join(hit_lines(rows)) or "- 없음"
    fails = "\n".join(failed) or "- 없음"
    return (
        f"{header}\n## 프로필별 주제\n\n{profiles}\n\n## 요약\n\n{summary_table(rows)}\n\n"
        f"- 검증 통과 실패 비율: (고정 문장 대체 + 제외) / 카드\n\n## 검증 통과 실패한 카드\n\n{hits}\n\n## 생성 실패\n\n{fails}\n"
    )


def save_run(run_dir: Path, row: dict[str, Any]) -> None:
    """`measure_verify.py --runs`용 저장. 카드가 있는 생성 결과만 저장합니다(검증 결과는 다시 계산하므로 제외)."""
    if not (row["content"] or {}).get("items"):
        return
    keep = (
        "profile",
        "case",
        "run",
        "model",
        "topics",
        "status",
        "latency_ms",
        "content",
        "prescription",
        "user_conditions",
    )
    path = run_dir / f"{row['profile']}_case{row['case']:02d}_{row['run']}.json"
    path.write_text(json.dumps({k: row[k] for k in keep}, ensure_ascii=False, indent=2), encoding="utf-8")


async def run_once(
    writer: LifestyleWriter, drugs: list[LifestyleDrug], topics: list[str], row: dict[str, Any]
) -> dict[str, Any]:
    cards = build_cards(drugs, topics)  # 실행마다 새로 생성 (apply_llm_text()의 카드 변경)
    if not cards:  # LLM 호출 없이 빈 본문 (앱과 동일)
        row["content"] = build_content(cards, topics)
        return row
    started = time.monotonic()
    try:
        apply_llm_text(cards, await writer.write(cards, topics, user_id=None))
        row["content"] = build_content(cards, topics)
    except LlmCallFailed as e:
        if e.kind == "prompt":
            raise SystemExit("프롬프트가 등록되지 않았어요. register_prompts.py를 먼저 실행하세요.") from None
        row["status"] = f"실패({e.kind})"
    except LifestyleFormatError:
        row["status"] = "실패(형식)"
    row["latency_ms"] = round((time.monotonic() - started) * 1000)
    return row


async def generate(
    cases: list[int], profiles: list[str], repeat: int, run_dir: Path, dry_run: bool
) -> list[dict[str, Any]]:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        drug_names = await load_drug_names()
        writer = None if dry_run else LifestyleWriter(build_llm_client())  # 키 없이 --dry-run 가능
        rows = []
        for case_no in cases:
            med_drugs = await load_drugs(case_no)
            rx = await to_prescription(case_no, med_drugs)
            drugs = to_lifestyle_drugs(med_drugs)
            for name in profiles:
                topics = topics_for(PROFILES[name])
                if writer is None:
                    print(f"case {case_no} {name}: 카드 {len(build_cards(drugs, topics))}장")
                    continue
                for run_no in range(1, repeat + 1):
                    row: dict[str, Any] = {
                        "profile": name,
                        "case": case_no,
                        "run": run_no,
                        "model": prompt_model(LIFESTYLE_PROMPT),
                        "topics": topics,
                        "user_conditions": user_conditions(PROFILES[name]),
                        "prescription": rx,
                        "content": None,
                        "status": None,
                        "latency_ms": 0,
                    }
                    row = check_row(await run_once(writer, drugs, topics, row), drug_names)
                    save_run(run_dir, row)
                    rows.append(row)
                    c, f, x = card_counts(row)
                    print(f"case {case_no} {name} {run_no}회: {row['status']} 카드 {c}장 중 대체 {f}·제외 {x}")
    finally:
        await Tortoise.close_connections()
    return rows


async def main() -> None:
    args = parse_args()
    cases = [int(c) for c in args.cases.split(",")]
    profiles = args.profiles.split(",")
    unknown = [p for p in profiles if p not in PROFILES]
    if unknown:
        raise SystemExit(f"--profiles 오류: {unknown} (가능한 값: {list(PROFILES)})")
    run_dir = OUT_DIR / f"{date.today().isoformat()}_{LIFESTYLE_PROMPT.name}"
    if args.dry_run:
        await generate(cases, profiles, args.repeat, run_dir, dry_run=True)
        return
    tmp = start_run(run_dir, args.overwrite)
    rows = await generate(cases, profiles, args.repeat, tmp, dry_run=False)
    finish_run(tmp, run_dir)
    out = OUT_DIR / f"{run_dir.name}.md"
    out.write_text(report(rows), encoding="utf-8")
    print(summary_table(rows))
    print(f"기록 저장: {out.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    asyncio.run(main())
