"""처방전 원본 정리 작업 (#105, NFR-004) — 담당: AI A 채민

10분마다 `cleanup_candidates(now)`로 대상을 고르고 `run_cleanup()`으로 정리합니다.
- 3시간 지난 미확정 문서 → `expired`로 바꾸고 원본·페이지 이미지 삭제
- 확정·만료됐는데 사진이 남은 문서(지우다 실패한 경우 등) → 남은 사진 삭제
- 만료·무효화된 지 30일 지난 refresh_tokens 행 삭제 (#51, `delete_stale_refresh_tokens`)

uvicorn이 프로세스 3개라 API 안에서 돌리면 세 번 실행되므로, 같은 이미지로 이 작업만 도는 compose 서비스
(`cleanup`)를 따로 둡니다(ARCHITECTURE D4). 한 번 실패해도 멈추지 않고 다음 주기에 다시 시도합니다.
로그에는 처방 내용이 섞이지 않도록 에러 종류 이름만 남깁니다.

실행: `uv run python -m app.jobs.cleanup` (한 번만: `--once`)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from tortoise import Tortoise, timezone

from app.core import config
from app.core.crypto import check_encryption_key
from app.core.db.databases import TORTOISE_ORM
from app.dependencies.scan import NotConnected
from app.repositories.drug_repository import DrugRepository
from app.repositories.scan_repository import ScanRepository
from app.services.file_store import FileStore, get_file_store
from app.services.instruction_parser import RuleInstructionParser
from app.services.refresh_token_cleanup import delete_stale_refresh_tokens
from app.services.scan_files import ScanPageFiles
from app.services.scan_service import Deps, run_cleanup

INTERVAL_SECONDS = 600  # 10분 (11/27 회의)

logger = logging.getLogger(__name__)


def build_cleanup_deps(store: FileStore) -> Deps:
    """정리에 쓰는 부품만 실제로 연결합니다. OCR·LLM은 정리에서 부르지 않으므로 자리 채움."""
    repo = ScanRepository(read_file=store.read)
    return Deps(
        repo=repo,
        ocr=NotConnected(),
        llm=NotConnected(),
        catalog=DrugRepository(),
        instructions=RuleInstructionParser(),
        files=ScanPageFiles(store, repo.page_paths, repo.pdf_page_paths),
        now=timezone.now,
    )


async def run_once(deps: Deps) -> int:
    """한 번 정리하고 후보 문서 수를 돌려줍니다."""
    candidates = await deps.repo.cleanup_candidates(deps.now())
    await run_cleanup(deps, candidates)
    return len(candidates)


async def run_forever(
    deps: Deps,
    *,
    interval: float = INTERVAL_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    cycles: int | None = None,
    purge_tokens: Callable[[datetime], Awaitable[int]] = delete_stale_refresh_tokens,
) -> None:
    """interval초마다 run_once와 토큰 정리(#51). 하나가 실패해도 다른 하나는 돌고, 에러 종류만 남기고
    다음 주기에 다시 시도합니다(cycles는 테스트용)."""
    done = 0
    while cycles is None or done < cycles:
        try:
            count = await run_once(deps)
            if count:
                logger.info("scan cleanup done: candidates=%d", count)
        except Exception as e:
            logger.warning("scan cleanup failed: error=%s", type(e).__name__)
        try:
            deleted = await purge_tokens(deps.now())
            if deleted:
                logger.info("refresh token cleanup done: deleted=%d", deleted)
        except Exception as e:
            logger.warning("refresh token cleanup failed: error=%s", type(e).__name__)
        done += 1
        if cycles is None or done < cycles:
            await sleep(interval)


async def main(once: bool = False) -> None:
    check_encryption_key()  # 인식 결과를 풀어 읽으므로 앱과 같은 키가 필요
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        await run_forever(build_cleanup_deps(get_file_store(config)), cycles=1 if once else None)
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="처방전 원본 정리 작업 (10분마다)")
    parser.add_argument("--once", action="store_true", help="한 번만 정리하고 끝냄")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main(once=parser.parse_args().once))
