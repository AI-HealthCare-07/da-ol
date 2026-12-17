"""app/core/llm/prompts/의 프롬프트 파일을 prompt_versions에 등록합니다 (API 명세서 7-7 비고: 배포할 때 등록).

실행 (저장소 루트에서, 배포·로컬 준비 때)
  uv run python scripts/llm/register_prompts.py

- 모델은 프롬프트별(`app/core/llm/prompts.py`의 `prompt_model()`)로 등록합니다.
- 행이 없으면 생성하고, 본문·모델이 모두 동일하면 건너뜁니다. 본문이 같고 모델만 다르면 해당 행의 모델만 갱신합니다.
- 동일 버전인데 본문이 다르면 실패하므로, 프롬프트를 변경한 경우 새 버전 파일(예: `_v2`)을 생성해 주세요.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[2]  # 파일로 바로 실행해도 app을 찾게(scripts/seed.py와 같은 방식)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.db.databases import TORTOISE_ORM  # noqa: E402
from app.core.llm.prompts import PromptMismatch, register_prompts  # noqa: E402


async def main() -> int:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        changed = await register_prompts()
    except PromptMismatch as e:
        print(f"등록 실패: {e} 본문이 이미 등록된 행과 달라요. 새 버전 파일을 만드세요.")
        return 1
    finally:
        await Tortoise.close_connections()
    print("새로 등록·모델 변경:", ", ".join(changed) if changed else "없음(모두 등록돼 있음)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
