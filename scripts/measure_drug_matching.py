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

# ruff: noqa: E402
from app.core.db.databases import TORTOISE_ORM
from app.dtos.scan import DrugMatch, MatchStatus
from app.models.drugs import Drug
from app.repositories import drug_repository as dr
from app.repositories.drug_repository import DrugRepository
from app.services.text_rules import normalize_drug_name

SPEC_PATH = Path(__file__).resolve().parent.parent / "docs" / "test-prescriptions" / "README.md"
# Case 08 함정 2: 공공데이터에 없는 가상 약품 (none으로 걸러져야 정상)
EXPECTED_NONE_DRUGS = frozenset({"다올비타플러스정"})
# 전체 공공데이터 기준 짧은 이름 오탐(FP) 추가 검증용 가상 약품
EXTRA_NONE_DRUGS: tuple[str, ...] = ("다올정", "햇살캡슐", "가온시럽")
THRESHOLDS_TO_COMPARE = (0.20, 0.25, 0.30, 0.35, 0.40)

# OCR 오인식 변형 케이스: (입력 오인식 약품명, 기대 정답 약품명, 매칭 유형, 변형 상세)
OCR_NOISY_VARIANTS: tuple[tuple[str, str, str, str], ...] = (
    # 1) 정규화로 해결 (기준값 무관)
    ("노바스크정5밀리그램", "노바스크정 5mg", "정규화로 해결", "단위·띄어쓰기(mg→밀리그램)"),
    ("노바스크 정 5mg", "노바스크정 5mg", "정규화로 해결", "단위·띄어쓰기(공백 삽입)"),
    # 2) 앞부분 일치 (기준값 무관)
    ("크레스토정", "크레스토정 10mg", "앞부분 일치", "용량 누락"),
    # 3) 유사도 필요 — 짧은 이름 1글자 오인식 (0.25 ~ 0.57 분포)
    ("무코스다정", "무코스타정", "유사도 필요", "짧은 이름 1글자(타→다)"),
    ("펠루비전", "펠루비정", "유사도 필요", "짧은 이름 1글자(정→전)"),
    ("베아제점", "베아제정", "유사도 필요", "짧은 이름 1글자(정→점)"),
    ("알마겔점", "알마겔정", "유사도 필요", "짧은 이름 1글자(정→점)"),
    ("리바로점 2mg", "리바로정 2mg", "유사도 필요", "짧은 이름 1글자(정→점)"),
    ("트라젠타점 5mg", "트라젠타정 5mg", "유사도 필요", "짧은 이름 1글자(정→점)"),
    ("가스모틴점 5mg", "가스모틴정 5mg", "유사도 필요", "짧은 이름 1글자(정→점)"),
    ("세토펜점 325mg", "세토펜정 325mg", "유사도 필요", "짧은 이름 1글자(정→점)"),
    ("타이레놀점 500mg", "타이레놀정 500mg", "유사도 필요", "짧은 이름 1글자(정→점)"),
    ("알마캘정", "알마겔정", "유사도 필요", "짧은 이름 1글자(겔→캘)"),
    # 4) 유사도 필요 — 짧은 이름 2글자 오인식 (하한선 확인용)
    ("베아재점", "베아제정", "유사도 필요", "짧은 이름 2글자(제정→재점)"),
    ("펠루피전", "펠루비정", "유사도 필요", "짧은 이름 2글자(비정→피전)"),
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
    """정규화 약품명 완전 일치 또는 후보명이 기대 약품명으로 시작하는 앞부분 일치만 판별합니다."""
    cand_norm = normalize_drug_name(candidate_item_name)
    exp_norm = normalize_drug_name(expected_drug_name)
    if not cand_norm or not exp_norm:
        return False
    return cand_norm == exp_norm or cand_norm.startswith(exp_norm)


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


async def _eval_normal_cases(repo: DrugRepository, cases: list[TestCaseDrugs], stats: dict[str, int | float]) -> float:
    elapsed = 0.0
    for case in cases:
        for drug_name in case.drugs:
            t0 = time.perf_counter()
            match, _ = await repo.match(drug_name)
            elapsed += time.perf_counter() - t0
            if drug_name in EXPECTED_NONE_DRUGS:
                if match.status != MatchStatus.NONE:
                    stats["false_positive"] += 1
                continue

            stats["valid_total"] += 1
            hit, top1 = await check_answer_rank(match, drug_name)
            if hit:
                stats["answer_hit"] += 1
            if top1:
                stats["top1_hit"] += 1
    return elapsed


async def _eval_extra_none_drugs(repo: DrugRepository, stats: dict[str, int | float]) -> float:
    elapsed = 0.0
    for drug_name in EXTRA_NONE_DRUGS:
        t0 = time.perf_counter()
        match, _ = await repo.match(drug_name)
        elapsed += time.perf_counter() - t0
        if match.status != MatchStatus.NONE:
            stats["false_positive"] += 1
    return elapsed


async def _eval_noisy_variants(repo: DrugRepository, stats: dict[str, int | float]) -> float:
    elapsed = 0.0
    for noisy_input, expected_name, category, _ in OCR_NOISY_VARIANTS:
        t0 = time.perf_counter()
        match, _ = await repo.match(noisy_input)
        elapsed += time.perf_counter() - t0
        hit, top1 = await check_answer_rank(match, expected_name)
        if hit:
            stats["noisy_hit"] += 1
        if top1:
            stats["noisy_top1"] += 1
        if category == "유사도 필요":
            stats["sim_total"] += 1
            if hit:
                stats["sim_hit"] += 1
            if top1:
                stats["sim_top1"] += 1
    return elapsed


async def evaluate_threshold(
    repo: DrugRepository, cases: list[TestCaseDrugs], threshold: float
) -> dict[str, int | float]:
    """특정 SIMILARITY_THRESHOLD에서의 정답 포함률, 1순위 정답률, 오탐, 오인식 복구율, 순수 match 소요 시간을 집계합니다."""
    stats: dict[str, int | float] = {
        "valid_total": 0,
        "answer_hit": 0,
        "top1_hit": 0,
        "false_positive": 0,
        "noisy_total": len(OCR_NOISY_VARIANTS),
        "noisy_hit": 0,
        "noisy_top1": 0,
        "sim_total": 0,
        "sim_hit": 0,
        "sim_top1": 0,
    }
    with patch.object(dr, "SIMILARITY_THRESHOLD", threshold):
        elapsed = await _eval_normal_cases(repo, cases, stats)
        elapsed += await _eval_extra_none_drugs(repo, stats)
        elapsed += await _eval_noisy_variants(repo, stats)

    stats["match_ms"] = elapsed * 1000
    return stats


async def main() -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        drug_count = await Drug.all().count()
        cases = parse_test_cases(SPEC_PATH.read_text(encoding="utf-8"))
        repo = DrugRepository()

        print(
            f"=== 약품 매칭률 측정 결과 (drugs 적재 건수: {drug_count:,}건, 현재 기준값: {dr.SIMILARITY_THRESHOLD}) ===\n"
        )

        for case in cases:
            print(f"[{case.case_title}]")
            for drug_name in case.drugs:
                match, is_oral = await repo.match(drug_name)
                if drug_name in EXPECTED_NONE_DRUGS:
                    cand_str = ", ".join(f"{c.item_name}({c.similarity})" for c in match.candidates)
                    extra = f" [{cand_str}]" if cand_str else ""
                    tag = "정상 미매칭(가상 약)" if match.status == MatchStatus.NONE else "오탐(확인 필요)"
                    print(f"  - {drug_name} -> {match.status.value.upper()}{extra} ({tag})")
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

        print(f"[짧은 이름 가상 약품 오탐 검증 (기준값: {dr.SIMILARITY_THRESHOLD})]")
        for fake_name in EXTRA_NONE_DRUGS:
            match, _ = await repo.match(fake_name)
            cand_str = ", ".join(f"{c.item_name}({c.similarity})" for c in match.candidates)
            extra = f" [{cand_str}]" if cand_str else ""
            tag = "정상 미매칭" if match.status == MatchStatus.NONE else "오탐(후보 잡힘)"
            print(f"  - {fake_name} -> {match.status.value.upper()}{extra} ({tag})")
        print()

        print(f"[OCR 오인식 변형 케이스 (기준값: {dr.SIMILARITY_THRESHOLD})]")
        for noisy_input, expected_name, category, detail in OCR_NOISY_VARIANTS:
            match, _ = await repo.match(noisy_input)
            hit, top1 = await check_answer_rank(match, expected_name)
            rank_tag = "정답 1순위" if top1 else ("후보 내 정답 포함" if hit else "미매칭")
            cand_str = ", ".join(f"{c.item_name}({c.similarity})" for c in match.candidates)
            extra = f" [{cand_str}]" if cand_str else ""
            print(
                f"  - [{category} | {detail}] '{noisy_input}' (정답: {expected_name}) "
                f"-> {match.status.value.upper()}{extra} | {rank_tag}"
            )
        print()

        total_fake = 1 + len(EXTRA_NONE_DRUGS)
        print("=== 유사도 기준값(SIMILARITY_THRESHOLD)별 비교 ===")
        print(
            "| 기준값 | 정상 정답 포함(1순위) | 오인식 전체(1순위) | 유사도 필요 구간(1순위) | 가상 약 오탐(FP) | repo.match() 시간 |"
        )
        print("| :---: | :---: | :---: | :---: | :---: | :---: |")
        for threshold in THRESHOLDS_TO_COMPARE:
            s = await evaluate_threshold(repo, cases, threshold)
            valid = int(s["valid_total"])
            hit = int(s["answer_hit"])
            top1 = int(s["top1_hit"])
            n_tot = int(s["noisy_total"])
            n_hit = int(s["noisy_hit"])
            n_top1 = int(s["noisy_top1"])
            sim_tot = int(s["sim_total"])
            sim_hit = int(s["sim_hit"])
            sim_top1 = int(s["sim_top1"])
            print(
                f"| {threshold:.2f} "
                f"| {hit}/{valid} ({top1}/{valid}) "
                f"| {n_hit}/{n_tot} ({n_top1}/{n_tot}) "
                f"| {sim_hit}/{sim_tot} ({sim_top1}/{sim_tot}) "
                f"| {int(s['false_positive'])}/{total_fake} "
                f"| {s['match_ms']:.1f}ms |"
            )
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())
