"""근거 출처 대조(REQ-VERI-003 3차)의 기준값(HIGH·LOW)을 정하려고 유사도를 잽니다.

하는 일
  1) dump: 저장해 둔 실제 Claude 응답(app/tests/guide/fixtures/medication/caseNN.json)으로 복약 가이드 문장을 만들고,
     문장마다 같은 칸 원문 문장과의 최고 유사도(OpenAI 임베딩)를 CSV로 씁니다. label 칸은 비워 둡니다.
     - kind=generated: 실제 생성 문장. 사람이 label을 verified / needs_check / no_evidence 중 하나로 채웁니다.
     - kind=cross_section: 같은 약의 **다른 칸** 원문 문장을 이 칸 문장처럼 넣은 것(label=no_evidence로 미리 채움).
       약 정보를 지어내지 않고(AGENTS.md 7장) 그럴듯한 "근거 없는" 예를 만들려는 것입니다.
  2) score: 후보 기준값(HIGH)마다 verified가 되는 생성 문장 수와, 근거 없는 예(cross_section 또는 label=no_evidence)가
     verified가 되는 수를 출처(e약은요·허가정보)별로 표로 출력합니다. label은 선택(채우면 근거 없음 예에 더해짐).
     12/15 결과로 '표시에만' 쓰기로 해서(문장 제거 없음) 기준값은 하나(HIGH)만 정합니다.

준비 (저장소 루트에서)
  1) .env에 OPENAI_API_KEY (키는 .env에만, 커밋 금지)
  2) docker compose up -d db, drugs 적재(scripts/drugs/load_drugs.py)
  3) 케이스별 응답 저장: uv run python scripts/llm/record_medication.py --case N  (Claude를 부름, 13건 모두)

실행
  uv run python scripts/llm/measure_evidence.py dump --out evidence.csv      # OpenAI 임베딩을 부름
  (선택) evidence.csv의 generated 줄 label에 no_evidence를 채우면 근거 없는 예로 같이 셈
  uv run python scripts/llm/measure_evidence.py score --csv evidence.csv     # 아무것도 부르지 않음

개인정보: 테스트 처방은 가상 데이터이고, 보내는 것은 LLM 문장과 공공데이터 원문뿐입니다. CSV는 커밋하지 않고 결과 표만 문서에 옮깁니다.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from collections import defaultdict
from pathlib import Path

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from record_medication import OUT_DIR, load_drugs  # noqa: E402

from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.embedding import embed_texts  # noqa: E402
from app.services.guide_evidence import HIGH, SECTIONS, best_score, evidence_targets, source_sentences  # noqa: E402
from app.services.medication_guide import build_content, build_drug_sources  # noqa: E402

FIELDS = ["case", "kind", "data_source", "section", "item_id", "text", "best_score", "best_source", "label"]
GRID = [x / 100 for x in range(60, 91, 3)]  # 후보 HIGH 0.60 ~ 0.90


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command", required=True)
    dump = sub.add_parser("dump", help="문장별 최고 유사도를 CSV로 씀 (OpenAI 임베딩 호출)")
    dump.add_argument("--out", type=Path, required=True)
    score = sub.add_parser("score", help="dump CSV로 기준값별 verified 수 출력")
    score.add_argument("--csv", type=Path, required=True)
    return p.parse_args()


def _case_numbers() -> list[int]:
    return sorted(int(path.stem.removeprefix("case")) for path in OUT_DIR.glob("case*.json"))


async def _rows_for_case(case_no: int) -> list[dict]:
    drugs = await load_drugs(case_no)
    content = build_content(drugs, (OUT_DIR / f"case{case_no:02d}.json").read_text(encoding="utf-8"))
    by_item = {d.prescription_item_id: d for d in drugs}
    rows: list[dict] = []
    section_of = {
        item["item_id"]: section for entry in content["drugs"] for section in SECTIONS for item in entry[section]
    }
    for target in evidence_targets(content, drugs):
        rows.append(
            {
                "case": case_no,
                "kind": "generated",
                "data_source": by_item[target.prescription_item_id].data_source.value,
                "section": section_of[target.item_id],
                "item_id": target.item_id,
                "text": target.text,
                "pool": target.pool,
                "label": "",
            }
        )
    # 같은 약의 다른 칸 원문 문장을 "근거 없음" 예로 (주의할 점 칸에 부작용 원문 문장을 넣는 식)
    for drug in drugs:
        if drug.drug_id is None:
            continue
        sources = build_drug_sources(drug)
        pools = {section: tuple(source_sentences(getattr(sources, field))) for section, (_, field) in SECTIONS.items()}
        for section, other in (("cautions", "side_effects"), ("side_effects", "cautions")):
            own = set(pools[section])
            for k, text in enumerate([s for s in pools[other] if s not in own][:3], start=1):
                rows.append(
                    {
                        "case": case_no,
                        "kind": "cross_section",
                        "data_source": drug.data_source.value,
                        "section": section,
                        "item_id": f"x{drug.prescription_item_id}-{section[0]}{k}",
                        "text": text,
                        "pool": pools[section],
                        "label": "no_evidence",
                    }
                )
    return rows


async def dump(out: Path) -> None:
    cases = _case_numbers()
    if not cases:
        raise SystemExit(f"저장된 응답이 없습니다: {OUT_DIR}. record_medication.py로 먼저 저장하세요.")
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        rows = [row for case_no in cases for row in await _rows_for_case(case_no)]
    finally:
        await Tortoise.close_connections()
    texts = sorted({row["text"] for row in rows} | {s for row in rows for s in row["pool"]})
    vectors = dict(zip(texts, await embed_texts(texts), strict=True))
    for row in rows:
        pool = list(row.pop("pool"))
        scores = [best_score(vectors[row["text"]], [vectors[s]]) for s in pool]
        best = max(range(len(pool)), key=scores.__getitem__) if pool else None
        row["best_score"] = f"{max(scores, default=0.0):.4f}"
        row["best_source"] = pool[best] if best is not None else ""
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"케이스 {cases} 문장 {len(rows)}개 → {out}. generated 줄의 label을 채운 뒤 score를 실행하세요.")


def score(path: Path) -> None:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["data_source"]].append(row)
        groups["전체"].append(row)
    for name, group in groups.items():
        negatives = [r for r in group if r["label"] == "no_evidence"]
        generated = [r for r in group if r["kind"] == "generated" and r["label"] != "no_evidence"]
        top = max((float(r["best_score"]) for r in negatives), default=0.0)
        print(f"\n### {name} (생성 {len(generated)}개, 근거 없는 예 {len(negatives)}개, 근거 없는 예 최고 {top:.3f})\n")
        print("| HIGH | verified 생성 문장 | 근거 없는 예가 verified (위험) |")
        print("| --- | --- | --- |")
        for high in GRID:
            ok = sum(float(r["best_score"]) >= high for r in generated)
            risky = sum(float(r["best_score"]) >= high for r in negatives)
            mark = " ← 지금 값" if abs(high - HIGH) < 1e-9 else ""
            print(f"| {high:.2f}{mark} | {ok} ({ok / max(len(generated), 1):.1%}) | {risky} |")


def main() -> None:
    args = parse_args()
    if args.command == "dump":
        asyncio.run(dump(args.out))
    else:
        score(args.csv)


if __name__ == "__main__":
    main()
