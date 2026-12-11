"""가이드 일관성 평가 (REQ-NFR-013). 담당: 채민

`compare_models.py --repeat N`이 저장한 복약 가이드 JSON을 읽어, 같은 처방으로 여러 번 만든 결과가 얼마나 같은지 잽니다.
저장된 결과는 캐시를 거치지 않고 매번 Claude로 새로 만든 것이라, 요구사항의 "일관성 평가는 캐시를 끈 상태로" 조건을 따릅니다.

- 구조 일치: 약마다 (주의사항, 부작용, 병원 갈 증상) 개수가 가장 많이 나온 모양과 같은 회차 수.
  REQ-NFR-017 기준(5번 중 4번 이상)에 맞춰 회차의 80% 이상이면 '충족'으로 봅니다.
- 문장 유사도: 같은 자리(item_id) 문장끼리 회차 두 개씩 짝지어 difflib 비율을 낸 평균(0~1). 한쪽에만 있는 자리는 0.
- 검증 통과: 저장된 status가 '통과'·'대체'인 회차 수.

실행 (저장소 루트 기준. DB·Claude를 부르지 않습니다)
  uv run python scripts/llm/measure_consistency.py --runs docs/guide_model_runs/{날짜}_{프롬프트 이름}
  uv run python scripts/llm/measure_consistency.py --runs ... --out docs/consistency_runs.md
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path
from typing import Any

ITEM_KEYS = ("cautions", "side_effects", "see_doctor_if")
PASS_STATUSES = ("통과", "대체")
PASS_RATIO = 0.8  # NFR-017: 5번 중 4번
FILE_RE = re.compile(r"^(?P<model>.+)_case(?P<case>\d+)_(?P<run>\d+)\.json$")


def shape(content: dict[str, Any] | None) -> tuple[tuple[int, int, int], ...] | None:
    """약마다 (cautions, side_effects, see_doctor_if) 개수. 생성 실패(content 없음)는 None."""
    if content is None:
        return None
    return tuple(tuple(len(d[key]) for key in ITEM_KEYS) for d in content["drugs"])  # type: ignore[misc]


def structure_agreement(contents: list[dict[str, Any] | None]) -> int:
    """가장 많이 나온 모양과 같은 회차 수. 생성 실패는 어느 모양과도 같지 않습니다."""
    shapes = Counter(s for s in map(shape, contents) if s is not None)
    return shapes.most_common(1)[0][1] if shapes else 0


def _texts(content: dict[str, Any] | None) -> dict[str, str]:
    if content is None:
        return {}
    out: dict[str, str] = {}
    for d in content["drugs"]:
        for item in d["cautions"] + d["see_doctor_if"]:
            out[item["item_id"]] = item["text"]
        for item in d["side_effects"]:
            out[item["item_id"]] = f"{item['symptom']} {item['what_to_do']}"
    return out


def text_similarity(contents: list[dict[str, Any] | None]) -> float:
    """회차 두 개씩 짝지어 같은 item_id 문장의 유사도 평균. 비교할 문장이 없으면 0."""
    scores: list[float] = []
    for a, b in combinations([_texts(c) for c in contents], 2):
        for item_id in a.keys() | b.keys():
            if item_id in a and item_id in b:
                scores.append(SequenceMatcher(None, a[item_id], b[item_id]).ratio())
            else:
                scores.append(0.0)
    return sum(scores) / len(scores) if scores else 0.0


def group_runs(run_dir: Path) -> dict[tuple[str, int], list[dict[str, Any]]]:
    """(모델, 케이스) → 회차 순 결과 목록. 파일 이름은 `{모델}_case{N}_{회차}.json`."""
    groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for path in sorted(run_dir.glob("*.json")):
        m = FILE_RE.match(path.name)
        if m is None:
            continue
        row = json.loads(path.read_text(encoding="utf-8"))
        groups.setdefault((m["model"], int(m["case"])), []).append(row)
    for rows in groups.values():
        rows.sort(key=lambda r: r["run"])
    return dict(sorted(groups.items()))


def report(groups: dict[tuple[str, int], list[dict[str, Any]]], title: str) -> str:
    """모델·케이스별 일관성 표(마크다운)."""
    lines = [
        f"## {title}",
        "",
        "| 모델 | 케이스 | 회차 수 | 구조 일치 | NFR-017 기준 | 문장 유사도 | 검증 통과 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for (model, case), rows in groups.items():
        contents = [r["content"] for r in rows]
        n = len(rows)
        same = structure_agreement(contents)
        verdict = "충족" if same >= n * PASS_RATIO else "미달"
        passed = sum(r["status"] in PASS_STATUSES for r in rows)
        lines.append(
            f"| {model} | {case} | {n} | {same}/{n} | {verdict} | {text_similarity(contents):.2f} | {passed} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--runs", required=True, help="compare_models.py가 저장한 JSON 폴더")
    p.add_argument("--out", help="결과 마크다운을 저장할 파일. 없으면 화면에만 출력")
    args = p.parse_args()
    run_dir = Path(args.runs)
    md = report(group_runs(run_dir), run_dir.name)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
