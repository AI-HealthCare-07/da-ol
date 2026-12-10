"""먹는 약 아닌 이름 목록(text_rules.py)이 약 데이터에서 먹는 약을 잘못 거르지 않는지 확인.

- 기본: NOT_ORAL_NAME_SURE·NOT_ORAL_NAME_HINT의 말마다 먹는 약(is_oral=true)·모르는 약(NULL) 이름에
  몇 건 걸리는지 원래 이름 / 공백 뺀 이름으로 셉니다. 말을 더하거나 뺄 때 돌립니다.
  기준: 확실한 말은 true·NULL 모두 0건(처방 저장을 막으므로), 힌트 말은 true 0건(#195·#236 리뷰).
  기준을 어기면 종료 코드 1.
- --rows <파일>: build_drug_rows.py로 다시 만든 줄 파일과 지금 DB의 is_oral을 품목기준코드로 맞대어
  바뀐 건수와 예시를 보여 줍니다. load_drugs.py로 적재하기 전에 돌립니다.
- 레포 맨 위 .env의 DB 설정을 씁니다. docker의 db가 켜져 있어야 합니다.

실행 (레포 맨 위에서):
    uv run python -m scripts.drugs.check_non_oral_words
    uv run python -m scripts.drugs.check_non_oral_words --rows ~/Documents/final_project/data/processed/drugs_rows_<날짜>.jsonl
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from tortoise import Tortoise

from app.core.db.databases import TORTOISE_ORM
from app.models.drugs import Drug
from app.services.text_rules import NOT_ORAL_NAME_HINT, NOT_ORAL_NAME_SURE, name_has_word

EXAMPLES = 5  # 말·변화마다 보여 줄 약 이름 수


def oral_label(is_oral: bool | None) -> str:
    return "null" if is_oral is None else str(is_oral).lower()


def count_word_hits(drugs: Iterable[tuple[str, bool | None]], words: Iterable[str]) -> dict[str, dict]:
    """말마다 먹는 약·모르는 약 이름에 걸린 건수. 먹지 않는 약(false)은 걸려도 되므로 세지 않습니다.
    compact는 text_rules.name_has_word()와 같은 기준(공백 뺌, '정주'는 원래 이름)으로 셉니다.

    결과 예: {"크림": {"raw": Counter({"null": 1}), "compact": Counter({"null": 1}), "examples": ["아젤리아크림"]}}
    """
    targets = [(name, oral_label(is_oral)) for name, is_oral in drugs if is_oral is not False]
    hits = {}
    for word in words:
        raw, compact, examples = Counter(), Counter(), []
        for name, label in targets:
            if word in name:
                raw[label] += 1
            if name_has_word(name, word):  # 실제 검사와 같은 기준(공백 뺌, KEEP_SPACE_WORDS는 원래 이름)
                compact[label] += 1
                if len(examples) < EXAMPLES:
                    examples.append(name)
        hits[word] = {"raw": raw, "compact": compact, "examples": examples}
    return hits


def broken_rules(hits_sure: dict[str, dict], hits_hint: dict[str, dict]) -> list[str]:
    """기준을 어긴 말. 확실한 말은 true·NULL, 힌트 말은 true에 공백 뺀 이름으로 한 건이라도 걸리면 어김."""
    broken = [f"확실한 말 '{w}'" for w, h in hits_sure.items() if h["compact"]["true"] or h["compact"]["null"]]
    broken += [f"힌트 말 '{w}'" for w, h in hits_hint.items() if w not in hits_sure and h["compact"]["true"]]
    return broken


def diff_is_oral(
    old: dict[str, tuple[str, bool | None]], new: dict[str, tuple[str, bool | None]]
) -> dict[tuple[str, str], list[str]]:
    """품목기준코드별 is_oral 비교. {("true", "false"): [약 이름, ...]}처럼 바뀐 방향마다 약 이름을 모읍니다.
    한쪽에만 있는 약은 "없음"으로 둡니다."""
    changes: dict[tuple[str, str], list[str]] = {}
    for seq in old.keys() | new.keys():
        before = oral_label(old[seq][1]) if seq in old else "없음"
        after = oral_label(new[seq][1]) if seq in new else "없음"
        if before != after:
            name = (new.get(seq) or old[seq])[0]
            changes.setdefault((before, after), []).append(name)
    return changes


def print_hits(title: str, hits: dict[str, dict]) -> None:
    print(f"\n[{title}] 말 | true 원래/공백 뺌 | null 원래/공백 뺌 | 예시")
    for word, h in hits.items():
        raw, compact = h["raw"], h["compact"]
        line = f"  {word} | {raw['true']}/{compact['true']} | {raw['null']}/{compact['null']}"
        print(f"{line} | {', '.join(h['examples'])}" if h["examples"] else line)


def read_rows(rows_file: Path) -> dict[str, tuple[str, bool | None]]:
    with rows_file.open(encoding="utf-8") as f:
        rows = (json.loads(line) for line in f)
        return {r["item_seq"]: (r["item_name"], r["is_oral"]) for r in rows}


async def read_db() -> dict[str, tuple[str, bool | None]]:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        rows = await Drug.all().values_list("item_seq", "item_name", "is_oral")
        return {seq: (name, is_oral) for seq, name, is_oral in rows}
    finally:
        await Tortoise.close_connections()


def check_words(db: dict[str, tuple[str, bool | None]]) -> int:
    hits_sure = count_word_hits(db.values(), NOT_ORAL_NAME_SURE)
    hits_hint = count_word_hits(db.values(), [w for w in NOT_ORAL_NAME_HINT if w not in NOT_ORAL_NAME_SURE])
    print(f"약 {len(db)}개")
    print_hits("확실한 말 NOT_ORAL_NAME_SURE (true·null 모두 0건이어야 함)", hits_sure)
    print_hits("힌트 말 NOT_ORAL_NAME_HINT (true 0건이어야 함)", hits_hint)
    broken = broken_rules(hits_sure, hits_hint)
    print(f"\n기준을 어긴 말: {', '.join(broken)}" if broken else "\n모든 말이 기준을 지킴")
    return 1 if broken else 0


def check_rebuild(db: dict[str, tuple[str, bool | None]], rows_file: Path) -> int:
    changes = diff_is_oral(db, read_rows(rows_file))
    print(f"is_oral 비교: 지금 DB → {rows_file.name}")
    if not changes:
        print("바뀐 약 없음")
    for (before, after), names in sorted(changes.items()):
        print(f"  {before} → {after}: {len(names)}개 (예: {', '.join(sorted(names)[:EXAMPLES])})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=Path, help="DB와 is_oral을 비교할 drugs 줄 파일(JSON Lines)")
    args = parser.parse_args()
    if args.rows and not args.rows.exists():
        print(f"파일이 없어요: {args.rows}")
        return 1
    db = asyncio.run(read_db())
    return check_rebuild(db, args.rows) if args.rows else check_words(db)


if __name__ == "__main__":
    sys.exit(main())
