"""가상 처방 데이터로 복약 가이드를 모델별로 생성하고, 검증 결과·토큰·비용을 비교합니다(이슈#72).

하는 일
  1) `scripts/seed_data.json` 케이스별로 의약품을 조회(`record_medication.py`와 동일 방식)하고 모델별 가이드를 생성합니다.
  2) `verify_guide()`로 검증한 뒤, `llm_call_logs`에서 토큰과 응답 시간을 읽어 비용을 계산합니다.
  3) 요약 표와 케이스별 문장을 `docs/guide_model_runs/{날짜}_{프롬프트 이름}.md`에 저장합니다.

사전 준비: `record_medication.py`와 동일합니다(`.env` 키, DB·`drugs` 적재, `register_prompts.py` 실행).

실행 (저장소 루트 기준. Claude를 케이스 수 × 모델 수 × 반복 수만큼 호출합니다)
  uv run python scripts/llm/compare_models.py --dry-run     # Claude 호출 없이 예상 호출 횟수만 출력
  uv run python scripts/llm/compare_models.py --repeat 3

- `prompt_versions.model`과 다른 모델로 호출하면 경고 로그가 남지만, 모델 비교 목적의 호출이므로 무시해도 됩니다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]  # 파일 직접 실행 시에도 app 경로 인식 (scripts/seed.py와 같은 방식)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.client import LlmCallFailed, build_llm_client  # noqa: E402
from app.core.llm.prompts import GUIDE_MEDICATION_V1  # noqa: E402
from app.models.drugs import Drug  # noqa: E402
from app.models.llm_logs import LlmCallLog  # noqa: E402
from app.services.guide_verify import verify_guide  # noqa: E402
from app.services.medication_guide import (  # noqa: E402
    MedicationDrug,
    MedicationFormatError,
    MedicationWriter,
    build_content,
    has_llm_target,
)
from scripts.llm.record_medication import SEED, load_drugs  # noqa: E402

# 100만 토큰당 달러(입력, 출력). 2026-12 Anthropic 가격표 기준, 프롬프트 10만 토큰 이하
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00)}
# 약 2~4개, 공공데이터 없는 약 포함(case 8) 케이스
DEFAULT_CASES = "1,2,4,5,7,8"
OUT_DIR = ROOT_DIR / "docs" / "guide_model_runs"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default=DEFAULT_CASES, help="seed_data.json의 case_no, 쉼표로 구분")
    p.add_argument("--models", default=",".join(PRICES), help="비교할 모델, 쉼표로 구분")
    p.add_argument("--repeat", type=int, default=1, help="케이스·모델마다 부르는 횟수")
    p.add_argument("--dry-run", action="store_true", help="Claude를 부르지 않고 호출 횟수만 출력")
    return p.parse_args()


def call_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


async def to_prescription(case_no: int, drugs: list[MedicationDrug]) -> dict[str, Any]:
    """`verify_guide()` 검증에 필요한 필드만 채운 확정 처방을 만듭니다. 허용 약품명 검증을 위해 처방전 품목명과 성분명이 포함되어야 합니다."""
    cases = json.loads(SEED.read_text(encoding="utf-8"))["cases"]
    items = next(c for c in cases if c["case_no"] == case_no)["items"]
    rx_drugs = []
    for drug, item in zip(drugs, items, strict=True):
        row = await Drug.get(id=drug.drug_id) if drug.drug_id else None
        rx_drugs.append(
            {
                "prescription_item_id": drug.prescription_item_id,
                "drug_id": drug.drug_id,
                "drug_name": drug.drug_name,
                "drug_name_raw": item["drug_name_raw"],
                "ingredient_name": row.ingredient_name if row else None,
                "has_public_data": drug.has_public_data,
            }
        )
    return {"drugs": rx_drugs}


async def run_once(
    writer: MedicationWriter, model: str, case_no: int, drugs: list[MedicationDrug], rx: dict[str, Any]
) -> dict[str, Any]:
    row: dict[str, Any] = {"model": model, "case": case_no, "content": None, "item_checks": {}}
    try:
        row["content"] = build_content(drugs, await writer.write(drugs, user_id=None))
    except LlmCallFailed as e:
        if e.kind == "prompt":  # 호출 기록이 남지 않아 토큰 정보 조회 불가
            raise SystemExit("프롬프트가 등록되지 않았어요. register_prompts.py를 먼저 실행하세요.") from None
        row["status"] = f"실패({e.kind})"
    except MedicationFormatError:
        row["status"] = "실패(형식)"
    log = await LlmCallLog.filter(model=model).order_by("-id").first()
    row["input_tokens"], row["output_tokens"] = log.input_tokens, log.output_tokens  # type: ignore[union-attr]
    row["latency_ms"] = log.latency_ms  # type: ignore[union-attr]
    row["cost"] = call_cost(model, log.input_tokens, log.output_tokens)  # type: ignore[union-attr]
    if row["content"] is None:
        return row
    result = verify_guide(row["content"], rx, guide_id=0, kind="medication")
    row["item_checks"] = result["item_checks"]
    if any(r["item_id"] is None for r in result["fail_reasons"]):
        row["status"] = "실패(약 단위)"
    else:
        row["status"] = "대체" if result["item_checks"] else "통과"
    return row


def summary_table(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| 모델 | 호출 | 통과 | 대체 | 실패 | 대체 문장 수 | 평균 입력 토큰 | 평균 출력 토큰 | 평균 응답 시간(초) | 호출당 비용($) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for model in dict.fromkeys(r["model"] for r in rows):
        mine = [r for r in rows if r["model"] == model]
        n = len(mine)
        lines.append(
            f"| `{model}` | {n} | {sum(r['status'] == '통과' for r in mine)} | {sum(r['status'] == '대체' for r in mine)}"
            f" | {sum(r['status'].startswith('실패') for r in mine)} | {sum(len(r['item_checks']) for r in mine)}"
            f" | {sum(r['input_tokens'] for r in mine) // n} | {sum(r['output_tokens'] for r in mine) // n}"
            f" | {sum(r['latency_ms'] for r in mine) / n / 1000:.1f} | {sum(r['cost'] for r in mine) / n:.4f} |"
        )
    return "\n".join(lines)


def case_sections(rows: list[dict[str, Any]]) -> str:
    """케이스·모델별 첫 번째 실행 결과 문장입니다. 검증에서 불일치한 문장 끝에는 `(검증 실패)`를 덧붙입니다."""
    parts = []
    for case_no in dict.fromkeys(r["case"] for r in rows):
        parts.append(f"## case {case_no}")
        for model in dict.fromkeys(r["model"] for r in rows):
            mine = [r for r in rows if r["case"] == case_no and r["model"] == model]
            row = next((r for r in mine if r["content"]), mine[0])  # 문장이 있는 결과 우선
            parts.append(f"### `{model}` ({row['status']})")
            for drug in (row["content"] or {}).get("drugs", []):
                parts.append(f"- **{drug['drug_name']}**")
                for item in drug["cautions"] + drug["side_effects"] + drug["see_doctor_if"]:
                    text = item.get("text") or f"{item['symptom']} → {item['what_to_do']}"
                    mark = " (검증 실패)" if item["item_id"] in row["item_checks"] else ""
                    parts.append(f"  - `{item['item_id']}` {text}{mark}")
    return "\n".join(parts)


async def main() -> None:
    args = parse_args()
    cases = [int(c) for c in args.cases.split(",")]
    models = args.models.split(",")
    print(f"Claude 호출 {len(cases) * len(models) * args.repeat}번 (케이스 {cases}, 모델 {models}, 반복 {args.repeat})")
    if args.dry_run:
        return
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        rows = []
        for model in models:
            writer = MedicationWriter(build_llm_client(model))
            for case_no in cases:
                drugs = await load_drugs(case_no)
                if not has_llm_target(drugs):  # Claude를 부르지 않는 케이스라 비교에서 제외
                    print(f"case {case_no}: 공공데이터 있는 약이 없어 건너뜀")
                    continue
                rx = await to_prescription(case_no, drugs)
                for _ in range(args.repeat):
                    rows.append(await run_once(writer, model, case_no, drugs, rx))
                    print(f"{model} case {case_no}: {rows[-1]['status']}")
    finally:
        await Tortoise.close_connections()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{date.today().isoformat()}_{GUIDE_MEDICATION_V1.name}.md"
    header = (
        f"# 복약 가이드 모델 비교 기록 ({GUIDE_MEDICATION_V1.name})\n\n"
        f"> 측정일: {date.today().isoformat()} · 케이스: {cases} · 반복: {args.repeat} · effort: low\n"
    )
    out.write_text(f"{header}\n{summary_table(rows)}\n\n{case_sections(rows)}\n", encoding="utf-8")
    print(summary_table(rows))
    print(f"기록 저장: {out.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    asyncio.run(main())
