"""가상 처방 데이터로 복약 가이드를 모델별로 생성하고, 검증 결과·토큰·비용을 비교합니다(이슈#72).

하는 일
  1) `scripts/seed_data.json` 케이스별로 의약품을 조회(`record_medication.py`와 동일 방식)하고 모델별 가이드를 생성합니다.
  2) `verify_guide()`로 검증한 뒤, `llm_call_logs`에서 토큰과 응답 시간을 읽어 비용을 계산합니다.
  3) 실행마다 생성 문장을 `docs/guide_model_runs/{날짜}_{프롬프트 이름}_{모델-effort}/{모델}_case{N}_{회차}.json`에 저장합니다.
  4) 요약 표(실패 사유별 건수 포함)와 케이스별 문장을 `docs/guide_model_runs/{날짜}_{프롬프트 이름}_{모델-effort}.md`에 저장합니다.

사전 준비: `record_medication.py`와 동일합니다(`.env` 키, DB·`drugs` 적재, `register_prompts.py` 실행).

실행 (저장소 루트 기준. Claude를 케이스 수 × 모델 수 × 반복 수만큼 호출합니다)
  uv run python scripts/llm/compare_models.py --dry-run     # Claude 호출 없이 예상 호출 횟수만 출력
  uv run python scripts/llm/compare_models.py --repeat 3

effort 비교 (모델별 effort 지정, 지정하지 않은 모델은 low. 높은 effort는 생각 토큰이 늘어 max_tokens와 시간 제한을 같이 늘립니다)
  uv run python scripts/llm/compare_models.py --repeat 3 --efforts claude-haiku-5-5=max,claude-sonnet-5-5=medium \
    --max-tokens 16000 --timeout 120

재검증 (DB·Claude 호출 없음. 검증 규칙 수정 후 저장한 JSON을 다시 검증)
  uv run python scripts/llm/compare_models.py --replay docs/guide_model_runs/{날짜}_{프롬프트 이름}_{모델-effort}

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

from app.core import config  # noqa: E402
from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.client import LlmCallFailed, build_llm_client  # noqa: E402
from app.models.drugs import Drug  # noqa: E402
from app.models.llm_logs import LlmCallLog  # noqa: E402
from app.services.guide_verify import verify_guide  # noqa: E402
from app.services.medication_guide import (  # noqa: E402
    MEDICATION_MAX_TOKENS,
    MEDICATION_PROMPT,
    MedicationDrug,
    MedicationFormatError,
    MedicationWriter,
    build_content,
    build_drug_sources,
    has_llm_target,
    quote_lines,
    read_source_lines,
    source_lines_of,
)
from app.services.verify_rules import CONDITION_ASSERTION, DOSE_NUMBER, VERIFY_RULES_VERSION  # noqa: E402
from scripts.llm.record_medication import SEED, load_drugs  # noqa: E402

# 100만 토큰당 달러(입력, 출력). 2026-12 Anthropic 가격표 기준, 프롬프트 10만 토큰 이하
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00)}
# 약 2~4개, 공공데이터 없는 약 포함(case 8) 케이스
DEFAULT_CASES = "1,2,4,5,7,8"
OUT_DIR = ROOT_DIR / "docs" / "guide_model_runs"
# 요약 표의 실패 사유 열 (명세 6장 fail_reasons를 사유별로 묶음)
REASON_COLUMNS = ("중단·변경 권유", "처방에 없는 약 이름", "질환 단정", "숫자", "출처 없음", "약 단위")
# Claude API effort 단계 (low → max 순)
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default=DEFAULT_CASES, help="seed_data.json의 case_no, 쉼표로 구분")
    p.add_argument("--models", default=",".join(PRICES), help="비교할 모델, 쉼표로 구분")
    p.add_argument("--repeat", type=int, default=1, help="케이스·모델마다 부르는 횟수")
    p.add_argument("--dry-run", action="store_true", help="Claude를 부르지 않고 호출 횟수만 출력")
    p.add_argument("--replay", help="저장한 JSON 폴더. Claude를 부르지 않고 다시 검증만 합니다")
    p.add_argument("--efforts", default="", help="모델=effort, 쉼표로 구분. 지정하지 않은 모델은 low")
    p.add_argument("--max-tokens", type=int, default=MEDICATION_MAX_TOKENS, help="호출 한 번의 최대 출력 토큰")
    p.add_argument("--timeout", type=float, help="호출 한 번의 시간 제한(초). 지정하지 않으면 LLM_TIMEOUT_SEC")
    return p.parse_args()


def parse_efforts(text: str, models: list[str]) -> dict[str, str]:
    """`모델=effort,모델=effort` 형식을 모델별 `effort`로 변환합니다. 미지정 모델은 `low`로 처리합니다."""
    efforts = dict.fromkeys(models, "low")
    for pair in filter(None, text.split(",")):
        model, _, effort = pair.partition("=")
        if model not in efforts or effort not in EFFORTS:
            raise SystemExit(f"--efforts 형식 오류: {pair} (모델은 {models}, effort는 {EFFORTS} 중 하나)")
        efforts[model] = effort
    return efforts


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
    writer: MedicationWriter, model: str, case_no: int, run_no: int, drugs: list[MedicationDrug]
) -> dict[str, Any]:
    row: dict[str, Any] = {"model": model, "case": case_no, "run": run_no, "content": None, "status": None}
    last = await LlmCallLog.filter(model=model).order_by("-id").first()
    before_id = last.id if last else 0  # 이번 호출 전 마지막 기록 (이전 호출 기록 재사용 방지)
    try:
        llm_text = await writer.write(drugs, user_id=None)
        row["content"] = build_content(drugs, llm_text)
        row["source_quotes"] = source_quotes(drugs, llm_text)
    except LlmCallFailed as e:
        if e.kind == "prompt":  # 호출 기록이 남지 않아 토큰 정보 조회 불가
            raise SystemExit("프롬프트가 등록되지 않았어요. register_prompts.py를 먼저 실행하세요.") from None
        row["status"] = f"실패({e.kind})"
    except MedicationFormatError:
        row["status"] = "실패(형식)"
    logs = await LlmCallLog.filter(model=model, id__gt=before_id)  # 약이 많으면 나눠 불러서 여러 줄
    if not logs:
        raise SystemExit(f"{model} case {case_no}: 호출 기록이 저장되지 않았어요")
    row["input_tokens"] = sum(log.input_tokens for log in logs)
    row["output_tokens"] = sum(log.output_tokens for log in logs)
    row["latency_ms"] = max(log.latency_ms for log in logs)  # 동시에 부르므로 가장 오래 걸린 호출
    row["cost"] = call_cost(model, row["input_tokens"], row["output_tokens"])
    return row


def source_quotes(drugs: list[MedicationDrug], llm_text: str | None) -> dict[str, str]:
    """{item_id: LLM이 근거로 적은 원문 줄}. 검증에 걸리면 화면에 나올 글이라, 문장과 맞는지 사람이 확인합니다. 맞는 줄이 없으면 빈 글자."""
    quotes = {}
    numbers = read_source_lines(drugs, llm_text)
    for no, drug in enumerate(drugs, start=1):
        sources = build_drug_sources(drug)
        for letter, text in (("c", sources.caution), ("s", sources.side_effect)):
            lines = source_lines_of(text)
            for item_id, cited in numbers.items():
                if item_id.startswith(f"d{no}-{letter}"):
                    quotes[item_id] = quote_lines(lines, cited)
    return quotes


def check_row(row: dict[str, Any], rx: dict[str, Any]) -> dict[str, Any]:
    """생성 문장을 `verify_guide()`로 검증해 status·item_checks·fail_reasons를 채웁니다. 실행과 `--replay`가 함께 사용합니다."""
    row["item_checks"], row["fail_reasons"] = {}, []
    if row["content"] is None:  # 생성 실패 결과는 status 유지
        return row
    result = verify_guide(row["content"], rx, guide_id=0, kind="medication")
    row["item_checks"], row["fail_reasons"] = result["item_checks"], result["fail_reasons"]
    if any(r["item_id"] is None for r in result["fail_reasons"]):
        row["status"] = "실패(약 단위)"
    else:
        row["status"] = "대체" if result["item_checks"] else "통과"
    return row


def save_run(run_dir: Path, row: dict[str, Any], rx: dict[str, Any]) -> None:
    """`--replay` 재검증용으로 생성 문장과 확정 처방을 JSON으로 저장합니다(검증 결과는 재계산하므로 제외)."""
    saved = {k: v for k, v in row.items() if k not in ("item_checks", "fail_reasons")}
    path = run_dir / f"{row['model']}_case{row['case']}_{row['run']}.json"
    path.write_text(json.dumps({**saved, "prescription": rx}, ensure_ascii=False, indent=2), encoding="utf-8")


def replay(run_dir: Path) -> list[dict[str, Any]]:
    """저장한 JSON을 현재 검증 규칙으로 다시 검증합니다. DB·Claude 호출 없음."""
    rows = []
    for path in run_dir.glob("*.json"):
        saved = json.loads(path.read_text(encoding="utf-8"))
        rx = saved.pop("prescription")
        rows.append(check_row(saved, rx))
    if not rows:
        raise SystemExit(f"{run_dir}: 저장한 JSON이 없어요")
    return sorted(rows, key=lambda r: (r["model"], r["case"], r["run"]))


def reason_label(reason: dict[str, Any]) -> str:
    """fail_reasons 한 줄 → 요약 표 열 이름(REASON_COLUMNS)."""
    if reason["item_id"] is None:
        return "약 단위"
    if reason["type"] == "unknown_drug":
        return "처방에 없는 약 이름"
    if reason["type"] == "no_source":
        return "출처 없음"
    if reason["detail"] == CONDITION_ASSERTION:
        return "질환 단정"
    if reason["detail"] == DOSE_NUMBER:
        return "숫자"
    return "중단·변경 권유"


def summary_table(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| 모델 | 호출 | 통과 | 대체 | 실패 | 대체 문장 수 | "
        + " | ".join(REASON_COLUMNS)
        + " | 평균 입력 토큰 | 평균 출력 토큰 | 평균 응답 시간(초) | 최대 응답 시간(초) | 호출당 비용($) |",
        "|" + " --- |" * (11 + len(REASON_COLUMNS)),
    ]
    for model in dict.fromkeys(r["model"] for r in rows):
        mine = [r for r in rows if r["model"] == model]
        n = len(mine)
        labels = [reason_label(r) for row in mine for r in row["fail_reasons"]]
        reasons = " | ".join(str(labels.count(c)) for c in REASON_COLUMNS)
        lines.append(
            f"| `{model}` | {n} | {sum(r['status'] == '통과' for r in mine)} | {sum(r['status'] == '대체' for r in mine)}"
            f" | {sum(r['status'].startswith('실패') for r in mine)} | {sum(len(r['item_checks']) for r in mine)}"
            f" | {reasons}"
            f" | {sum(r['input_tokens'] for r in mine) // n} | {sum(r['output_tokens'] for r in mine) // n}"
            f" | {sum(r['latency_ms'] for r in mine) / n / 1000:.1f} | {max(r['latency_ms'] for r in mine) / 1000:.1f}"
            f" | {sum(r['cost'] for r in mine) / n:.4f} |"
        )
    return "\n".join(lines)


def fail_text(reason: dict[str, Any]) -> str:
    """기록 파일의 실패 표시 문구. 처방에 없는 약 이름은 걸린 이름을 함께 표시합니다."""
    if reason["type"] == "unknown_drug":
        return f"처방에 없는 약 이름 '{reason['detail']}'"
    return reason["detail"]


def case_sections(rows: list[dict[str, Any]]) -> str:
    """케이스·모델별 첫 번째 실행 결과 문장과 그 근거 원문 줄입니다. 검증에서 불일치한 문장 끝에는 `(검증 실패: 사유)`를 덧붙입니다."""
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
                    why = [fail_text(r) for r in row["fail_reasons"] if r["item_id"] == item["item_id"]]
                    mark = f" (검증 실패: {', '.join(why)})" if why else ""
                    parts.append(f"  - `{item['item_id']}` {text}{mark}")
                    quote = row.get("source_quotes", {}).get(item["item_id"])  # v2까지의 저장 기록에는 없음
                    if quote is not None:
                        parts.append(f"    - 근거 줄: {quote.replace('\n', ' / ') or '없음(걸리면 고정 문구)'}")
    return "\n".join(parts)


def report(rows: list[dict[str, Any]], title: str) -> str:
    cases = list(dict.fromkeys(r["case"] for r in rows))
    repeat = max(r["run"] for r in rows)
    # `effort`·`max_tokens` 미기재 레거시 기록(`12/08`)은 당시 값(`low`, `4096`)으로 표기
    efforts = ", ".join(dict.fromkeys(f"{r['model']}={r.get('effort', 'low')}" for r in rows))
    max_tokens = max(r.get("max_tokens", MEDICATION_MAX_TOKENS) for r in rows)
    header = (
        f"# 복약 가이드 모델 비교 기록 ({title})\n\n"
        f"> 기록일: {date.today().isoformat()} · 케이스: {cases} · 반복: {repeat} · effort: {efforts}"
        f" · max_tokens: {max_tokens} · 검증 규칙: {VERIFY_RULES_VERSION}\n"
    )
    return f"{header}\n{summary_table(rows)}\n\n{case_sections(rows)}\n"


async def generate(
    cases: list[int], models: list[str], repeat: int, run_dir: Path, efforts: dict[str, str], max_tokens: int
) -> list[dict[str, Any]]:
    run_dir.mkdir(parents=True, exist_ok=True)
    for old in run_dir.glob("*.json"):  # 같은 날 재실행 시 이전 실행 JSON 제거
        old.unlink()
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        rows = []
        for model in models:
            writer = MedicationWriter(build_llm_client(model), effort=efforts[model], max_tokens=max_tokens)
            for case_no in cases:
                drugs = await load_drugs(case_no)
                if not has_llm_target(drugs):  # Claude를 부르지 않는 케이스라 비교에서 제외
                    print(f"case {case_no}: 공공데이터 있는 약이 없어 건너뜀")
                    continue
                rx = await to_prescription(case_no, drugs)
                for run_no in range(1, repeat + 1):
                    row = check_row(await run_once(writer, model, case_no, run_no, drugs), rx)
                    row.update(effort=efforts[model], max_tokens=max_tokens)
                    save_run(run_dir, row, rx)
                    rows.append(row)
                    print(f"{model}({efforts[model]}) case {case_no}: {row['status']} {row['latency_ms'] / 1000:.1f}초")
    finally:
        await Tortoise.close_connections()
    return rows


async def main() -> None:
    args = parse_args()
    if args.replay:
        run_dir = Path(args.replay)
        rows = replay(run_dir)
        out = OUT_DIR / f"{run_dir.name}_replay_{date.today().isoformat()}.md"
        title = f"{run_dir.name} 재검증"
    else:
        cases = [int(c) for c in args.cases.split(",")]
        models = args.models.split(",")
        efforts = parse_efforts(args.efforts, models)
        print(
            f"Claude 호출 {len(cases) * len(models) * args.repeat}번 (케이스 {cases}, 모델 {models}, 반복 {args.repeat})"
            f" · effort {efforts} · max_tokens {args.max_tokens}"
        )
        if args.dry_run:
            return
        if args.timeout:
            config.LLM_TIMEOUT_SEC = args.timeout  # `build_llm_client()`가 읽기 전에 변경
        # 같은 날 `effort` 조합별 실행 결과 덮어쓰기 방지용 폴더명에 조합 표기
        tag = "_".join(f"{m.removeprefix('claude-')}-{efforts[m]}" for m in models)
        run_dir = OUT_DIR / f"{date.today().isoformat()}_{MEDICATION_PROMPT.name}_{tag}"
        rows = await generate(cases, models, args.repeat, run_dir, efforts, args.max_tokens)
        out = OUT_DIR / f"{run_dir.name}.md"
        title = MEDICATION_PROMPT.name
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text(report(rows, title), encoding="utf-8")
    print(summary_table(rows))
    print(f"기록 저장: {out.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    asyncio.run(main())
