"""테스트 처방 13건으로 처방 인식의 칸별 정확도를 잽니다 (#67). 담당: AI A 채민

흐름 (run_scan_job ①~④와 같은 함수 사용)
  CLOVA 응답(fixtures/clova/real/caseNN.json) → 줄로 묶기 → mask_lines() → Claude 정리(parse_document_v1)
  → 형식 오류면 1번 다시 → 줄에 없는 약 빼기 → assemble_parsed_result(표현 사전 RuleInstructionParser)
  → docs/test-prescriptions/README.md의 정답과 칸별 비교

정답 기준
  - Case 01~12: README의 확정 정답 JSON. 단 Case 09 용량은 "인식 단계 정답"인 처방전 글자 그대로 10정(README 기대값).
  - Case 13: README에 JSON이 없어 약 목록 요약 값을 아래 CASE13에 옮겨 둠.
  - 복용 조건은 두 단계로 셉니다.
      글자: instruction_text가 정답과 같은지(공백·가운뎃점 무시)
      시간표: 표현 사전 결과(필요시 여부, 회차별 끼니·식전후·분)가 정답과 같은지. 끼니는 fill_default_meals()로 채운 뒤 비교.
  - 약을 못 찾으면 그 약의 모든 칸을 틀림으로 셉니다. 정답에 없는 약이 나오면 "더 나온 약"으로 따로 셉니다.

실행 (저장소 루트에서. DB 컨테이너와 프롬프트 등록 필요: scripts/llm/register_prompts.py)
  uv run python scripts/ocr/measure_field_accuracy.py --label "시도2 기본"
  uv run python scripts/ocr/measure_field_accuracy.py --replay ../daol_ocr_runs/accuracy_20261203_1000  # Claude 안 부르고 다시 채점

휴대폰 사진(#165): run_clova_test_prescriptions.py --photos-dir ... --save-raw 결과 폴더를 넘기면
  그 폴더의 caseNN_조건_clova_raw.json마다 채점합니다(정답은 앞의 caseNN).
  uv run python scripts/ocr/measure_field_accuracy.py --clova-dir ../daol_ocr_runs/photos_20261208 --label "휴대폰 사진"

결과는 저장소 밖 ../daol_ocr_runs/accuracy_날짜시각/ 에 저장합니다(summary.md, result.json, caseNN_claude.json).
개인정보: 테스트 처방은 모두 가상 데이터입니다. **실제 처방전으로는 돌리지 마세요.**
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ruff: noqa: E402
import app.services.scan_service as sp
from app.dtos.prescription import DoseIn
from app.dtos.scan import DocType
from app.services.clova_ocr import parse_clova_response
from app.services.instruction_parser import INSTRUCTION_DICT_VERSION, RuleInstructionParser
from app.services.prescription_service import fill_default_meals
from app.tests.scan.fakes import FakeCatalog

CLOVA_DIR = ROOT / "app" / "tests" / "scan" / "fixtures" / "clova" / "real"
# 사진 이름 규칙: run_clova_test_prescriptions.py의 PHOTO_NAME과 같음(caseNN_조건)
PHOTO_NAME = re.compile(r"^case(\d{2})_\w+$")
README = ROOT / "docs" / "test-prescriptions" / "README.md"
DOC_TYPES = {11: DocType.PILL_ENVELOPE}
FIELDS = ["drug_name", "dose", "times_per_day", "total_days", "instruction_text", "dosage"]
FIELD_LABELS = {
    "drug_name": "약 이름",
    "dose": "1회 용량",
    "times_per_day": "1일 횟수",
    "total_days": "총 일수",
    "instruction_text": "복용 조건(글자)",
    "dosage": "복용 조건(시간표)",
}
CASE09_DOSE = {"타이레놀8시간이알서방정": "10정"}  # 인식 단계 정답 = 처방전 글자 그대로
CASE13 = {
    "hospital_name": None,
    "prescribed_date": None,
    "drugs": [
        {
            "drug_name": "히알유니점안액 0.15%",
            "dose_per_time": {"text": "1방울"},
            "times_per_day": 4,
            "total_days": 14,
            "instruction_text": "양안 점안",
            "dosage": None,
        },
        {
            "drug_name": "에스로반연고",
            "dose_per_time": {"text": "적당량"},
            "times_per_day": 2,
            "total_days": 7,
            "instruction_text": "환부 도포",
            "dosage": None,
        },
    ],
}


def norm(s) -> str:
    return re.sub(r"[\s·ㆍ・.,]", "", str(s)) if s is not None else ""


def load_truth() -> dict[int, dict]:
    text = README.read_text(encoding="utf-8")
    parts = re.split(r"\n## Case (\d+)", text)
    truth: dict[int, dict] = {}
    for i in range(1, len(parts), 2):
        n, body = int(parts[i]), parts[i + 1]
        blocks = [json.loads(b) for b in re.findall(r"```json\n(.*?)```", body, re.S)]
        docs = [b for b in blocks if "drugs" in b]
        if docs:
            truth[n] = docs[-1]
    truth[13] = CASE13
    for d in truth[9]["drugs"]:
        if norm(d["drug_name"]) in CASE09_DOSE:
            d["dose_per_time"] = {"text": CASE09_DOSE[norm(d["drug_name"])]}
    return truth


def dose_key(doses: list[dict], times: int | None) -> list[tuple]:
    filled = fill_default_meals([DoseIn(**{k: d.get(k) for k in DoseIn.model_fields}) for d in doses], times)
    return [(d.meal, d.timing, d.offset_min) for d in sorted(filled, key=lambda d: d.dose_no)]


def dosage_equal(pred: dict, truth: dict | None, times: int | None) -> bool | None:
    if truth is None:  # 먹는 약이 아님(Case 13) → 시간표 비교 대상 아님
        return None
    if bool(pred.get("as_needed")) != bool(truth.get("as_needed")):
        return False
    return dose_key(pred.get("doses", []), times) == dose_key(truth.get("doses", []), times)


def pair_drugs(pred: list[dict], truth: list[dict]) -> list[tuple[dict | None, dict | None]]:
    """약 이름 앞부분(함량 앞)으로 짝짓기. 못 짝지은 정답 약 = 빠짐, 남은 결과 약 = 더 나옴."""
    left = list(pred)
    pairs: list[tuple[dict | None, dict | None]] = []
    for t in truth:
        core = norm(re.split(r"\s\d", t["drug_name"])[0])
        hit = next((p for p in left if core and core in norm(p["drug_name"]["value"])), None)
        if hit is not None:
            left.remove(hit)
        pairs.append((hit, t))
    pairs += [(p, None) for p in left]
    return pairs


def score_drug(p: dict, t: dict) -> dict:
    times_true = t.get("times_per_day")
    return {
        "drug_name": norm(p["drug_name"]["value"]) == norm(t["drug_name"]),
        "dose": norm(p["dose_per_time"]["text"]) == norm(t["dose_per_time"]["text"]),
        "times_per_day": p["times_per_day"]["value"] == times_true,
        "total_days": p["total_days"]["value"] == t.get("total_days"),
        "instruction_text": norm(p["instruction_text"]) == norm(t.get("instruction_text")),
        "dosage": dosage_equal(p["dosage"], t.get("dosage"), times_true),
    }


def show(p: dict, field: str):
    return {
        "drug_name": lambda: p["drug_name"]["value"],
        "dose": lambda: p["dose_per_time"]["text"],
        "times_per_day": lambda: p["times_per_day"]["value"],
        "total_days": lambda: p["total_days"]["value"],
        "instruction_text": lambda: p["instruction_text"],
        "dosage": lambda: [(d["meal"], d["timing"], d["offset_min"]) for d in p["dosage"]["doses"]]
        + (["필요시"] if p["dosage"]["as_needed"] else []),
    }[field]()


def show_truth(t: dict, field: str):
    return {
        "drug_name": lambda: t["drug_name"],
        "dose": lambda: t["dose_per_time"]["text"],
        "times_per_day": lambda: t.get("times_per_day"),
        "total_days": lambda: t.get("total_days"),
        "instruction_text": lambda: t.get("instruction_text"),
        "dosage": lambda: [
            (d["meal"], d["timing"], d.get("offset_min")) for d in (t.get("dosage") or {}).get("doses", [])
        ]
        + (["필요시"] if (t.get("dosage") or {}).get("as_needed") else []),
    }[field]()


def masked_lines(clova_json: Path) -> list[sp.OcrLine]:
    data = json.loads(clova_json.read_text(encoding="utf-8"))
    return sp.mask_lines([replace(ln, page_no=1) for ln in parse_clova_response(data)])


async def structure_case(
    case: int, name: str, lines, structurer, replay_dir: Path | None, out: Path
) -> tuple[list[str], int]:
    """Claude 응답 글자 목록(형식 오류면 2개)과 재요청 횟수."""
    if replay_dir is not None:
        saved = json.loads((replay_dir / f"{name}_claude.json").read_text(encoding="utf-8"))
        return saved["texts"], len(saved["texts"]) - 1
    doc_type = DOC_TYPES.get(case, DocType.PRESCRIPTION)
    numbered = [f"[{ln.ref}] {ln.text}" for ln in lines]
    texts = []
    for _ in range(1 + sp.LLM_MAX_RETRY):
        texts.append(await structurer.structure(numbered, doc_type, user_id=None))
        try:
            sp.parse_llm_output(texts[-1])
            break
        except ValueError:
            continue
    (out / f"{name}_claude.json").write_text(
        json.dumps(
            {"case": case, "image": name, "doc_type": doc_type.value, "texts": texts}, ensure_ascii=False, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    return texts, len(texts) - 1


async def run_case(
    case: int, name: str, clova_json: Path, truth: dict, structurer, replay_dir: Path | None, out: Path
) -> dict:
    lines = masked_lines(clova_json)
    texts, retries = await structure_case(case, name, lines, structurer, replay_dir, out)
    try:
        doc = sp.parse_llm_output(texts[-1])
    except ValueError:
        return {"case": case, "image": name, "error": "structure_error", "retries": retries}
    kept, dropped = sp.drop_drugs_not_in_lines(doc, lines)
    parsed = await sp.assemble_parsed_result(
        kept, lines, today=date(2026, 12, 3), catalog=FakeCatalog(), instructions=RuleInstructionParser()
    )

    drugs = []
    for p, t in pair_drugs(parsed["drugs"], truth["drugs"]):
        row = {"truth": t["drug_name"] if t else None, "pred": p["drug_name"]["value"] if p else None}
        if p and t:
            row["fields"] = score_drug(p, t)
            row["wrong"] = {
                f: {"pred": show(p, f), "truth": show_truth(t, f)} for f, ok in row["fields"].items() if ok is False
            }
            row["needs_check"] = {
                "drug_name": p["drug_name"]["needs_check"],
                "dose": p["dose_per_time"]["needs_check"],
                "times_per_day": p["times_per_day"]["needs_check"],
                "total_days": p["total_days"]["needs_check"],
                "dosage": p["dosage"]["needs_confirm"],
            }
        elif t:  # 못 찾은 약: 모든 칸 틀림(먹는 약이 아니면 시간표는 비교 안 함)
            row["fields"] = {f: False for f in FIELDS} | {"dosage": False if t.get("dosage") else None}
        drugs.append(row)
    return {
        "case": case,
        "image": name,
        "retries": retries,
        "dropped": dropped,
        "hospital_name": norm(parsed["hospital_name"]["value"]) == norm(truth.get("hospital_name"))
        if truth.get("hospital_name")
        else None,
        "prescribed_date": parsed["prescribed_date"]["value"] == truth.get("prescribed_date")
        if truth.get("prescribed_date")
        else None,
        "hospital_pred": parsed["hospital_name"]["value"],
        "date_pred": parsed["prescribed_date"]["value"],
        "drugs": drugs,
    }


def tally(results: list[dict]) -> dict:
    t = {f: [0, 0] for f in FIELDS} | {"hospital_name": [0, 0], "prescribed_date": [0, 0]}
    missing = extra = errors = 0
    for r in results:
        if "error" in r:
            errors += 1
            continue
        for k in ("hospital_name", "prescribed_date"):
            if r[k] is not None:
                t[k][0] += r[k]
                t[k][1] += 1
        for d in r["drugs"]:
            if d["truth"] is None:
                extra += 1
                continue
            if d["pred"] is None:
                missing += 1
            for f in FIELDS:
                ok = d["fields"][f]
                if ok is None:
                    continue
                t[f][0] += bool(ok)
                t[f][1] += 1
    return {"fields": t, "missing": missing, "extra": extra, "errors": errors}


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b:.1%})" if b else "-"


def write_summary(out: Path, label: str, model: str, results: list[dict]) -> None:
    s = tally(results)
    f = s["fields"]
    total_drugs = sum(1 for r in results if "error" not in r for d in r["drugs"] if d["truth"])
    rows = [
        f"# 칸별 정확도 — {label}",
        "",
        f"- 실행: {datetime.now():%Y-%m-%d %H:%M}, 모델 {model}, 프롬프트 {sp.PROMPT_VERSION}, 표현 사전 {INSTRUCTION_DICT_VERSION}",
        f"- 이미지 {len(results)}건, 정답 약 {total_drugs}개, 못 찾은 약 {s['missing']}개, 더 나온 약 {s['extra']}개, "
        f"형식 오류로 실패 {s['errors']}건",
        "",
        "| 칸 | 맞음 / 전체 |",
        "| --- | --- |",
        *[f"| {FIELD_LABELS[k]} | {pct(*f[k])} |" for k in FIELDS],
        f"| 병원 이름 | {pct(*f['hospital_name'])} |",
        f"| 처방일 | {pct(*f['prescribed_date'])} |",
        "",
        "## 틀린 칸",
        "",
        "| 케이스 | 약 | 칸 | 결과 | 정답 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in results:
        if "error" in r:
            rows.append(f"| {r['image']} | - | 전체 | {r['error']} | - |")
            continue
        for d in r["drugs"]:
            if d["truth"] is None:
                rows.append(f"| {r['image']} | {d['pred']} | (더 나온 약) | - | - |")
            elif d["pred"] is None:
                rows.append(f"| {r['image']} | {d['truth']} | (못 찾음) | - | - |")
            else:
                for k, v in d["wrong"].items():
                    rows.append(f"| {r['image']} | {d['truth']} | {FIELD_LABELS[k]} | {v['pred']} | {v['truth']} |")
        if r["hospital_name"] is False:
            rows.append(f"| {r['image']} | - | 병원 이름 | {r['hospital_pred']} | - |")
        if r["prescribed_date"] is False:
            rows.append(f"| {r['image']} | - | 처방일 | {r['date_pred']} | - |")
    (out / "summary.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (out / "result.json").write_text(
        json.dumps({"label": label, "model": model, "tally": s, "cases": results}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=int, nargs="*", default=None, help="케이스 번호(기본 1~13, 사진은 전부)")
    parser.add_argument("--label", default="기본")
    parser.add_argument("--replay", type=Path, default=None, help="저장해 둔 Claude 응답 폴더(Claude 안 부름)")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--clova-dir", type=Path, default=None, help="caseNN_조건_clova_raw.json 폴더(휴대폰 사진, #165)"
    )
    args = parser.parse_args()

    out = args.out or ROOT.parent / "daol_ocr_runs" / f"accuracy_{datetime.now():%Y%m%d_%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    truth = load_truth()
    if args.clova_dir is not None:
        targets = []
        for path in sorted(args.clova_dir.glob("case*_clova_raw.json")):
            name = path.name.removesuffix("_clova_raw.json")
            m = PHOTO_NAME.match(name)
            if m is None:
                print(f"건너뜀(이름 규칙 다름): {path.name}")
                continue
            case = int(m.group(1))
            if args.cases is None or case in args.cases:
                targets.append((case, name, path))
    else:
        cases = args.cases or list(range(1, 14))
        targets = [(c, f"case{c:02d}", CLOVA_DIR / f"case{c:02d}.json") for c in cases]

    structurer, model = None, "replay"
    if args.replay is None:
        from tortoise import Tortoise

        from app.core import config
        from app.core.db.databases import TORTOISE_ORM
        from app.core.llm.client import build_llm_client
        from app.services.structurer import ClaudeStructurer

        await Tortoise.init(config=TORTOISE_ORM)
        structurer, model = ClaudeStructurer(build_llm_client()), config.LLM_MODEL
    try:
        results = []
        for case, name, clova_json in targets:
            r = await run_case(case, name, clova_json, truth[case], structurer, args.replay, out)
            results.append(r)
            wrong = sum(
                len(d.get("wrong", {})) + (d["pred"] is None) + (d["truth"] is None) for d in r.get("drugs", [])
            )
            print(f"{name}: {'실패 ' + r['error'] if 'error' in r else f'틀린 칸 {wrong}개'}")
    finally:
        if structurer is not None:
            from tortoise import Tortoise

            await Tortoise.close_connections()
    write_summary(out, args.label, model, results)
    print(f"요약: {out / 'summary.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
