"""app/core/llm/prompts/의 프롬프트 파일을 prompt_versions에 등록합니다 (API 명세서 7-7 비고: 배포할 때 등록).

실행 (저장소 루트에서, 배포·로컬 준비 때)
  uv run python scripts/llm/register_prompts.py

- 행이 없으면 만들고, 본문·모델이 같으면 넘어갑니다.
- 같은 버전인데 본문이나 모델(LLM_MODEL)이 다르면 실패합니다. 프롬프트를 바꿨다면 새 버전 파일(예: _v2)을 만드세요.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]  # 파일로 바로 실행해도 app을 찾게(scripts/seed.py와 같은 방식)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core import config  # noqa: E402
from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.prompts import PromptMismatch, register_prompts  # noqa: E402


async def main() -> int:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        created = await register_prompts(config.LLM_MODEL)
    except PromptMismatch as e:
        print(f"등록 실패: {e} 본문이나 모델이 이미 등록된 행과 달라요. 새 버전 파일을 만드세요.")
        return 1
    finally:
        await Tortoise.close_connections()
    print("새로 등록:", ", ".join(created) if created else "없음(모두 등록돼 있음)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
