"""테스트 처방(가상 데이터)으로 복약 가이드를 실제 Claude로 만들어 보고 응답을 저장합니다.

하는 일
  1) scripts/seed_data.json의 케이스 약 이름으로 drugs에서 약을 찾고 주의사항·부작용을 읽습니다.
  2) 실제 Claude를 한 번 부르고, 응답 글자를 app/tests/guide/fixtures/medication/caseNN.json에 저장합니다.
  3) 7-1 medication.content 모양(how_to_take 제외)으로 화면에 출력합니다.

준비 (저장소 루트에서)
  1) .env에 ANTHROPIC_API_KEY 입력 (키는 .env에만, 커밋 금지)
  2) docker compose up -d db, drugs에 약 데이터 적재(scripts/drugs/load_drugs.py)
  3) uv run python scripts/llm/register_prompts.py   # 호출 기록(llm_call_logs)에 프롬프트 버전이 필요

실행 (Claude를 한 번 부릅니다)
  uv run python scripts/llm/record_medication.py --case 1
  uv run python scripts/llm/record_medication.py --case 1 --dry-run   # Claude를 부르지 않고 보낼 원문만 출력

개인정보: 테스트 처방은 모두 가상 데이터입니다. 실제 회원 정보로는 돌리지 마세요.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]  # 파일 직접 실행 시에도 app 경로 인식 (scripts/seed.py와 같은 방식)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.client import build_llm_client  # noqa: E402
from app.models.drugs import Drug  # noqa: E402
from app.repositories.drug_repository import DrugRepository  # noqa: E402
from app.services.medication_guide import (  # noqa: E402
    MedicationDrug,
    MedicationWriter,
    build_content,
    build_user_content,
)

SEED = ROOT_DIR / "scripts" / "seed_data.json"
OUT_DIR = ROOT_DIR / "app" / "tests" / "guide" / "fixtures" / "medication"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, default=1, help="seed_data.json의 case_no")
    p.add_argument("--dry-run", action="store_true", help="Claude를 부르지 않고 보낼 원문만 출력")
    return p.parse_args()


async def load_drugs(case_no: int) -> list[MedicationDrug]:
    cases = json.loads(SEED.read_text(encoding="utf-8"))["cases"]
    case = next(c for c in cases if c["case_no"] == case_no)
    repo = DrugRepository()
    drugs = []
    for no, item in enumerate(case["items"], start=1):
        name = item["drug_name_raw"]
        found = await repo.search(name, 1, oral_only=True)
        if not found:  # 공공데이터와 일치하지 않은 약도 처방 목록에 포함
            print(f"약을 찾지 못함(안내 정보 없음): {name}")
            drugs.append(MedicationDrug(prescription_item_id=no, drug_name=name, has_public_data=False))
            continue
        row = await Drug.get(id=found[0].drug_id)
        print(f"{name} → {row.item_name} ({found[0].matched_by})")
        drugs.append(
            MedicationDrug(
                prescription_item_id=no,  # 저장된 처방이 아닌 가상 번호
                drug_name=row.item_name,
                has_public_data=True,
                drug_id=row.id,
                data_source=row.data_source,
                data_fetched_at=row.data_fetched_at,
                precautions=row.precautions,
                side_effects=row.side_effects,
            )
        )
    return drugs


async def main() -> None:
    args = parse_args()
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        drugs = await load_drugs(args.case)
        if args.dry_run:
            print(build_user_content(drugs))
            return
        llm_text = await MedicationWriter(build_llm_client()).write(drugs, user_id=None)
        if llm_text is not None:
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            out = OUT_DIR / f"case{args.case:02d}.json"
            out.write_text(llm_text, encoding="utf-8")
            print(f"응답 저장: {out.relative_to(ROOT_DIR)}")
        print(json.dumps(build_content(drugs, llm_text), ensure_ascii=False, indent=2))
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())
