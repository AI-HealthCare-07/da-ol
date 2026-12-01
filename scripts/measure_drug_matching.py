"""공용 테스트 처방 13건 + OCR 오인식 변형 케이스 기준 약품 매칭률 및 유사도 기준값 측정 스크립트. 담당: 재경

실행 방법 (DB 컨테이너 및 공공데이터 drugs 적재 상태 필요):
    uv run python scripts/measure_drug_matching.py
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from tortoise import Tortoise

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.db.databases import TORTOISE_ORM
from app.dtos.scan import DrugMatch, MatchStatus
from app.models.drugs import Drug
from app.repositories import drug_repository as dr
from app.repositories.drug_repository import DrugRepository
from app.services.text_rules import normalize_drug_name

SPEC_PATH = Path(__file__).resolve().parent.parent / "docs" / "test-prescriptions" / "README.md"
# Case 08 함정 2: 공공데이터에 없는 가상 약품 (none으로 걸러져야 정상)
EXPECTED_NONE_DRUGS = frozenset({"다올비타플러스정"})
THRESHOLDS_TO_COMPARE = (0.20, 0.25, 0.30, 0.35, 0.40)

# OCR 오인식 변형 케이스: (입력 오인식 약품명, 기대 정답 약품명, 변형 유형)
OCR_NOISY_VARIANTS: tuple[tuple[str, str, str], ...] = (
    ("노바스크점 5mg", "노바스크정 5mg", "한 글자 오인식(정→점)"),
    ("쎄레브렉스캡술 200mg", "쎄레브렉스캡슐 200mg", "한 글자 오인식(슐→술)"),
    ("노바스크정5밀리그램", "노바스크정 5mg", "단위·띄어쓰기(mg→밀리그램)"),
    ("노바스크 정 5mg", "노바스크정 5mg", "단위·띄어쓰기(공백 삽입)"),
    ("크레스토정", "크레스토정 10mg", "용량 누락"),
)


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
            drugs = re.findall(r"^\s*\d+\.\s*`([^`]+)`", section, flags=re.MULTILINE)
        cases.append(TestCaseDrugs(case_title=title, drugs=drugs))

    return cases


def _is_expected_drug_name(candidate_item_name: str, expected_drug_name: str) -> bool:
    """정규화 약품명 완전 일치 또는 제조사·성분 괄호 접두어 일치를 판별합니다."""
    cand_norm = normalize_drug_name(candidate_item_name)
    exp_norm = normalize_drug_name(expected_drug_name)
    if not cand_norm or not exp_norm:
        return False
    return cand_norm == exp_norm or cand_norm.startswith(exp_norm) or exp_norm.startswith(cand_norm)


async def check_answer_rank(match: DrugMatch, expected_drug_name: str) -> tuple[bool, bool]:
    """매칭 결과에서 (정답 포함 여부, 1순위 정답 여부)를 반환합니다."""
    if match.status == MatchStatus.EXACT and match.drug_id is not None:
        drug = await Drug.get_or_none(id=match.drug_id)
        if drug is not None and _is_expected_drug_name(drug.item_name, expected_drug_name):
            return True, True
        return False, False

    if match.status == MatchStatus.CANDIDATES and match.candidates:
        matched_flags = [_is_expected_drug_name(c.item_name, expected_drug_name) for c in match.candidates]
        return any(matched_flags), matched_flags[0]

    return False, False


async def evaluate_threshold(repo: DrugRepository, cases: list[TestCaseDrugs], threshold: float) -> dict[str, int | float]:
    """특정 SIMILARITY_THRESHOLD에서의 정답 포함률, 1순위 정답률, 오탐, 오인식 복구율, 소요 시간을 집계합니다."""
    stats: dict[str, int | float] = {
        "valid_total": 0,
        "exact": 0,
        "candidates": 0,
        "answer_hit": 0,
        "top1_hit": 0,
        "false_positive": 0,
        "noisy_total": len(OCR_NOISY_VARIANTS),
        "noisy_hit": 0,
        "noisy_top1": 0,
    }

    start = time.perf_counter()
    with patch.object(dr, "SIMILARITY_THRESHOLD", threshold):
        for case in cases:
            for drug_name in case.drugs:
                match, _ = await repo.match(drug_name)
                if drug_name in EXPECTED_NONE_DRUGS:
                    if match.status != MatchStatus.NONE:
                        stats["false_positive"] += 1
                    continue

                stats["valid_total"] += 1
                if match.status == MatchStatus.EXACT:
                    stats["exact"] += 1
                elif match.status == MatchStatus.CANDIDATES:
                    stats["candidates"] += 1

                hit, top1 = await check_answer_rank(match, drug_name)
                if hit:
                    stats["answer_hit"] += 1
                if top1:
                    stats["top1_hit"] += 1

        for noisy_input, expected_name, _ in OCR_NOISY_VARIANTS:
            match, _ = await repo.match(noisy_input)
            hit, top1 = await check_answer_rank(match, expected_name)
            if hit:
                stats["noisy_hit"] += 1
            if top1:
                stats["noisy_top1"] += 1

    stats["elapsed_ms"] = (time.perf_counter() - start) * 1000
    return stats


async def main() -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        drug_count = await Drug.all().count()
        cases = parse_test_cases(SPEC_PATH.read_text(encoding="utf-8"))
        repo = DrugRepository()

        print(f"=== 약품 매칭률 측정 결과 (drugs 적재 건수: {drug_count:,}건, 현재 기준값: {dr.SIMILARITY_THRESHOLD}) ===\n")

        for case in cases:
            print(f"[{case.case_title}]")
            for drug_name in case.drugs:
                match, is_oral = await repo.match(drug_name)
                if drug_name in EXPECTED_NONE_DRUGS:
                    tag = "정상 미매칭(가상 약)" if match.status == MatchStatus.NONE else "오탐(확인 필요)"
                    print(f"  - {drug_name} -> {match.status.value.upper()} ({tag})")
                    continue

                hit, top1 = await check_answer_rank(match, drug_name)
                rank_tag = "정답 1순위" if top1 else ("후보 내 정답 포함" if hit else "정답 미포함")
                if match.status == MatchStatus.EXACT:
                    detail = f"EXACT (drug_id={match.drug_id}, is_oral={is_oral}) | {rank_tag}"
                elif match.status == MatchStatus.CANDIDATES:
                    cand_str = ", ".join(f"{c.item_name}({c.similarity})" for c in match.candidates)
                    detail = f"CANDIDATES [{cand_str}] | {rank_tag}"
                else:
                    detail = f"NONE | {rank_tag}"
                print(f"  - {drug_name} -> {detail}")
            print()

        print(f"[OCR 오인식 변형 케이스 (기준값: {dr.SIMILARITY_THRESHOLD})]")
        for noisy_input, expected_name, kind in OCR_NOISY_VARIANTS:
            match, _ = await repo.match(noisy_input)
            hit, top1 = await check_answer_rank(match, expected_name)
            rank_tag = "정답 1순위" if top1 else ("후보 내 정답 포함" if hit else "미매칭")
            cand_str = ", ".join(f"{c.item_name}({c.similarity})" for c in match.candidates)
            extra = f" [{cand_str}]" if cand_str else ""
            print(f"  - [{kind}] '{noisy_input}' (정답: {expected_name}) -> {match.status.value.upper()}{extra} | {rank_tag}")
        print()

        print("=== 유사도 기준값(SIMILARITY_THRESHOLD)별 비교 ===")
        print("| 기준값 | 정상 정답 포함 | 정상 1순위 정답 | 오인식 정답 포함(1순위) | 가상 약 오탐(FP) | 소요 시간 |")
        print("| :---: | :---: | :---: | :---: | :---: | :---: |")
        for threshold in THRESHOLDS_TO_COMPARE:
            s = await evaluate_threshold(repo, cases, threshold)
            valid = int(s["valid_total"])
            hit = int(s["answer_hit"])
            top1 = int(s["top1_hit"])
            n_tot = int(s["noisy_total"])
            n_hit = int(s["noisy_hit"])
            n_top1 = int(s["noisy_top1"])
            print(
                f"| {threshold:.2f} "
                f"| {hit}/{valid} ({hit / valid * 100:.1f}%) "
                f"| {top1}/{valid} ({top1 / valid * 100:.1f}%) "
                f"| {n_hit}/{n_tot} ({n_top1}/{n_tot}) "
                f"| {int(s['false_positive'])} "
                f"| {s['elapsed_ms']:.1f}ms |"
            )
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())