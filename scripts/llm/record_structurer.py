"""테스트 처방(가상 데이터)의 실제 CLOVA 응답을 실제 Claude로 정리해 저장하고, run_scan_job을 끝까지 돌려 봅니다 (#102).

하는 일 (케이스마다)
  1) app/tests/scan/fixtures/clova/real/caseNN.json → 줄로 묶기 → mask_lines()로 가리기
  2) ClaudeStructurer로 실제 Claude 호출 → 응답 글자를 app/tests/scan/fixtures/claude/caseNN.json에 저장
  3) 같은 응답으로 run_scan_job을 끝까지 실행(저장소·약 DB는 가짜, 복용법은 실제 규칙 사전)하고 결과 출력
     - 같은 응답을 다시 쓰므로 Claude는 케이스마다 한 번만 부릅니다.

준비 (저장소 루트에서)
  1) .env에 ANTHROPIC_API_KEY 입력 (키는 .env에만, 커밋 금지)
  2) docker compose up -d db
  3) uv run python scripts/llm/register_prompts.py   # 호출 기록(llm_call_logs)에 프롬프트 버전이 필요

실행
  uv run python scripts/llm/record_structurer.py
  uv run python scripts/llm/record_structurer.py --cases 10 11   # 일부만

개인정보: 테스트 처방은 모두 가상 데이터라 응답을 저장해도 됩니다. **실제 처방전으로는 돌리지 마세요.**
저장 파일에는 요청 본문을 넣지 않고 응답 글자만 넣습니다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]  # 파일로 바로 실행해도 app을 찾게(scripts/seed.py와 같은 방식)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app.services.scan_service as sp  # noqa: E402
from app.core import config  # noqa: E402
from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.client import build_llm_client  # noqa: E402
from app.core.llm.prompts import PARSE_DOCUMENT_V1  # noqa: E402
from app.dtos.scan import DocType  # noqa: E402
from app.services.clova_ocr import parse_clova_response  # noqa: E402
from app.services.instruction_parser import RuleInstructionParser  # noqa: E402
from app.services.structurer import ClaudeStructurer  # noqa: E402
from app.tests.scan.fakes import NOW, FakeCatalog, FakeFiles, FakeRepo, new_doc  # noqa: E402

ROOT = ROOT_DIR
CLOVA_DIR = ROOT / "app" / "tests" / "scan" / "fixtures" / "clova" / "real"
OUT_DIR = ROOT / "app" / "tests" / "scan" / "fixtures" / "claude"
DOC_TYPES = {11: DocType.PILL_ENVELOPE}  # 나머지는 처방전


class SavedOcr:
    """가리기 전 줄을 돌려줍니다. run_scan_job이 받자마자 가립니다(실제 흐름과 같음)."""

    def __init__(self, lines):
        self.lines = lines

    async def read_page(self, image):
        return self.lines


class ReplayStructurer:
    def __init__(self, text: str):
        self.text = text

    async def structure(self, numbered_lines, doc_type, *, user_id):
        return self.text


async def record(case: int, structurer: ClaudeStructurer) -> None:
    raw_lines = parse_clova_response(json.loads((CLOVA_DIR / f"case{case:02d}.json").read_text(encoding="utf-8")))
    lines = sp.mask_lines([replace(ln, page_no=1) for ln in raw_lines])
    doc_type = DOC_TYPES.get(case, DocType.PRESCRIPTION)
    text = await structurer.structure([f"[{ln.ref}] {ln.text}" for ln in lines], doc_type, user_id=None)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    saved = {"case": case, "doc_type": doc_type.value, "prompt": PARSE_DOCUMENT_V1.name, "model": config.LLM_MODEL}
    saved["text"] = text
    path = OUT_DIR / f"case{case:02d}.json"
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    _, dropped = sp.drop_drugs_not_in_lines(sp.parse_llm_output(text), lines)
    repo = FakeRepo(new_doc(doc_type=doc_type))

    async def page_images(scan_id):
        return [(1, b"")]

    repo.page_images = page_images
    deps = sp.Deps(
        repo=repo,
        ocr=SavedOcr(raw_lines),
        llm=ReplayStructurer(text),
        catalog=FakeCatalog(),
        instructions=RuleInstructionParser(),
        files=FakeFiles(),
        now=lambda: NOW,
    )
    await sp.run_scan_job(deps, 42)
    doc = repo.doc
    drugs = len(doc.parsed_result["drugs"]) if doc.parsed_result else 0
    reason = doc.fail_reason.value if doc.fail_reason else "-"
    print(f"case{case:02d}: {doc.status.value} (실패 사유 {reason}), 약 {drugs}개, 뺀 약 {dropped}개 → {path.name}")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=int, nargs="+", default=list(range(1, 14)))
    args = parser.parse_args()

    await Tortoise.init(config=TORTOISE_ORM)
    try:
        structurer = ClaudeStructurer(build_llm_client())
        for case in args.cases:
            await record(case, structurer)
    finally:
        await Tortoise.close_connections()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
