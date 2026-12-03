"""테스트 처방(가상 데이터)으로 생활습관 가이드를 실제 Claude로 만들어 보고 응답을 저장합니다 (#71).

하는 일
  1) scripts/seed_data.json의 케이스 약 이름으로 drugs에서 약을 찾고 주의사항(precautions)을 읽습니다.
  2) 직접 넣은 건강 프로필로 주제를 정하고 카드를 만듭니다(build_cards).
  3) 실제 Claude를 한 번 부르고, 응답 글자를 app/tests/guide/fixtures/lifestyle/caseNN.json에 저장합니다.
  4) 7-1 lifestyle.content 모양으로 화면에 출력합니다.

준비 (저장소 루트에서)
  1) .env에 ANTHROPIC_API_KEY 입력 (키는 .env에만, 커밋 금지)
  2) docker compose up -d db, drugs에 약 데이터 적재(scripts/drugs/load_drugs.py)
  3) uv run python scripts/llm/register_prompts.py   # 호출 기록(llm_call_logs)에 프롬프트 버전이 필요

실행 (Claude를 한 번 부릅니다)
  uv run python scripts/llm/record_lifestyle.py --case 1 --drinks 3 --age 70
  uv run python scripts/llm/record_lifestyle.py --case 1 --dry-run   # Claude를 부르지 않고 카드만 출력

개인정보: 테스트 처방과 프로필은 모두 가상 데이터입니다. 실제 회원 정보로는 돌리지 마세요.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]  # 파일로 바로 실행해도 app을 찾게(scripts/seed.py와 같은 방식)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.client import build_llm_client  # noqa: E402
from app.models.drugs import Drug  # noqa: E402
from app.repositories.drug_repository import DrugRepository  # noqa: E402
from app.services.lifestyle_guide import (  # noqa: E402
    LifestyleDrug,
    LifestyleWriter,
    apply_llm_text,
    build_cards,
    build_content,
)
from app.services.lifestyle_rules import LifestyleProfile, topics_for  # noqa: E402

SEED = ROOT_DIR / "scripts" / "seed_data.json"
OUT_DIR = ROOT_DIR / "app" / "tests" / "guide" / "fixtures" / "lifestyle"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, default=1, help="seed_data.json의 case_no")
    p.add_argument("--drinks", type=int, default=0, help="일주일 음주 횟수")
    p.add_argument("--smoker", action="store_true")
    p.add_argument("--pregnant", action="store_true", help="임신 중이거나 수유 중")
    p.add_argument("--conditions", nargs="*", default=[], help="kidney liver 등")
    p.add_argument("--age", type=int, default=None)
    p.add_argument("--dry-run", action="store_true", help="Claude를 부르지 않고 카드만 출력")
    return p.parse_args()


async def load_drugs(case_no: int) -> list[LifestyleDrug]:
    cases = json.loads(SEED.read_text(encoding="utf-8"))["cases"]
    case = next(c for c in cases if c["case_no"] == case_no)
    repo = DrugRepository()
    drugs = []
    for no, item in enumerate(case["items"], start=1):
        found = await repo.search(item["drug_name_raw"], 1, oral_only=True)
        if not found:
            print(f"약을 찾지 못함(건너뜀): {item['drug_name_raw']}")
            continue
        row = await Drug.get(id=found[0].drug_id)
        print(f"{item['drug_name_raw']} → {row.item_name} ({found[0].matched_by})")
        drugs.append(
            LifestyleDrug(
                prescription_item_id=no,  # 저장한 처방이 아니라 가상 번호
                drug_id=row.id,
                drug_name=row.item_name,
                precautions=row.precautions,
                data_source=row.data_source,
                data_fetched_at=row.data_fetched_at,
            )
        )
    return drugs


async def main() -> None:
    args = parse_args()
    profile = LifestyleProfile(
        drinks_per_week=args.drinks,
        is_smoker=args.smoker,
        is_pregnant_or_nursing=args.pregnant,
        condition_codes=frozenset(args.conditions),
        age=args.age,
    )
    topics = topics_for(profile)
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        cards = build_cards(await load_drugs(args.case), topics)
        print(f"주제: {topics}, 카드 {len(cards)}개")
        if not cards or args.dry_run:
            print(json.dumps(build_content(cards, topics), ensure_ascii=False, indent=2))
            return
        llm_text = await LifestyleWriter(build_llm_client()).write(cards, topics, user_id=None)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUT_DIR / f"case{args.case:02d}.json"
        out.write_text(llm_text, encoding="utf-8")
        print(f"응답 저장: {out.relative_to(ROOT_DIR)}")
        apply_llm_text(cards, llm_text)
        print(json.dumps(build_content(cards, topics), ensure_ascii=False, indent=2))
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())
