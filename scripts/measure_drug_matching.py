"""공용 테스트 처방 13건 기준 약품 매칭률 및 추천 유사도 기준값 측정 스크립트. 담당: 재경

실행 방법 (DB 컨테이너 및 공공데이터 drugs 적재 상태 필요):
    uv run python scripts/measure_drug_matching.py
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from tortoise import Tortoise

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.core.db.databases import TORTOISE_ORM
from app.dtos.scan import MatchStatus
from app.models.drugs import Drug
from app.repositories import drug_repository as dr
from app.repositories.drug_repository import DrugRepository
from app.services.text_rules import normalize_drug_name

SPEC_PATH = Path(__file__).resolve().parent.parent / "docs" / "test-prescriptions" / "README.md"
# Case 08 함정 2: 공공데이터에 없는 가상 약품 (none으로 걸러져야 정상)
EXPECTED_NONE_DRUGS = frozenset({"다올비타플러스정"})
THRESHOLDS_TO_COMPARE = (0.20, 0.25, 0.30, 0.35, 0.40)


@dataclass(frozen=True)
class TestCaseDrugs:
    case_title: str
    drugs: list[str]


def parse_test_cases(markdown_text: str) -> list[TestCaseDrugs]:
    """docs/test-prescriptions/README.md에서 Case 01~13의 약품명 목록을 추출합니다."""
    sections = re.split(r"(?=^## Case \d+)", markdown_text, flags=re.MULTILINE)
    cases: list[TestCaseDrugs] = []

    for section in sections:
        if not section.startswith("## Case "):
            continue
        title = section.splitlines()[0].removeprefix("## ").strip()
        json_match = re.search(r"```json\s*(\{.*?\})\s*```", section, flags=re.DOTALL)
        if json_match:
            payload = json.loads(json_match.group(1))
            drugs = [item["drug_name"] for item in payload.get("drugs", [])]
        else:
            # Case 13처럼 확정 JSON이 없는 케이스는 약 목록 요약 불릿에서 추출
            drugs = re.findall(r"^\s*\d+\.\s*`([^`]+)`", section, flags=re.MULTILINE)
        cases.append(TestCaseDrugs(case_title=title, drugs=drugs))

    return cases


async def evaluate_threshold(repo: DrugRepository, cases: list[TestCaseDrugs], threshold: float) -> dict[str, int]:
    """특정 SIMILARITY_THRESHOLD에서의 매칭 통계를 집계합니다."""
    counts = {
        "total": 0,
        "valid_total": 0,
        "exact": 0,
        "candidates": 0,
        "none_valid": 0,  # 등록되어야 하는데 못 찾은 건수 (FN)
        "false_positive": 0,  # 미등록 가상 약품인데 후보가 잡힌 건수 (FP)
    }
    with patch.object(dr, "SIMILARITY_THRESHOLD", threshold):
        for case in cases:
            for drug_name in case.drugs:
                counts["total"] += 1
                match, _ = await repo.match(drug_name)
                if drug_name in EXPECTED_NONE_DRUGS:
                    if match.status != MatchStatus.NONE:
                        counts["false_positive"] += 1
                    continue

                counts["valid_total"] += 1
                if match.status == MatchStatus.EXACT:
                    counts["exact"] += 1
                elif match.status == MatchStatus.CANDIDATES:
                    counts["candidates"] += 1
                else:
                    counts["none_valid"] += 1
    return counts


async def main() -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        drug_count = await Drug.all().count()
        cases = parse_test_cases(SPEC_PATH.read_text(encoding="utf-8"))
        repo = DrugRepository()

        print(
            f"=== 약품 매칭률 측정 결과 (drugs 테이블 적재 건수: {drug_count:,}건, 기준값: {dr.SIMILARITY_THRESHOLD}) ===\n"
        )
        if drug_count == 0:
            print("⚠️ 경고: drugs 테이블이 비어 있습니다. 식약처 공공데이터 적재 후 다시 실행해 주세요.\n")

        for case in cases:
            print(f"[{case.case_title}]")
            for drug_name in case.drugs:
                norm = normalize_drug_name(drug_name)
                match, is_oral = await repo.match(drug_name)
                if match.status == MatchStatus.EXACT:
                    detail = f"EXACT (drug_id={match.drug_id}, is_oral={is_oral})"
                elif match.status == MatchStatus.CANDIDATES:
                    cand_str = ", ".join(f"{c.item_name}({c.similarity})" for c in match.candidates)
                    detail = f"CANDIDATES [{cand_str}]"
                else:
                    expected_tag = "정상 미매칭(가상 약)" if drug_name in EXPECTED_NONE_DRUGS else "미매칭(확인 필요)"
                    detail = f"NONE ({expected_tag})"
                print(f"  - {drug_name} (norm='{norm}') -> {detail}")
            print()

        print("=== 유사도 기준값(SIMILARITY_THRESHOLD)별 비교 ===")
        print("| 기준값 | 실제 약품 매칭률 (exact + candidates) | exact | candidates | 미매칭(FN) | 가상 약 오탐(FP) |")
        print("| :---: | :---: | :---: | :---: | :---: | :---: |")
        for threshold in THRESHOLDS_TO_COMPARE:
            stats = await evaluate_threshold(repo, cases, threshold)
            matched = stats["exact"] + stats["candidates"]
            valid = stats["valid_total"]
            rate = (matched / valid * 100) if valid else 0.0
            print(
                f"| {threshold:.2f} | {matched}/{valid} ({rate:.1f}%) "
                f"| {stats['exact']} | {stats['candidates']} | {stats['none_valid']} | {stats['false_positive']} |"
            )
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())
