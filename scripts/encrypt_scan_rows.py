"""평문으로 저장된 medical_documents.parsed_result·masked_lines(#104)와 document_pages.ocr_text(#125)를 암호화합니다(NFR-004).

- 언제: 암호화가 들어간 뒤 처음 앱을 켰을 때 "암호화되지 않은 값이에요(평문 행)"로 시작이 멈추면 한 번 실행합니다.
- 사전 조건: .env에 DATA_ENCRYPTION_KEY가 있어야 합니다(앱과 같은 키).
- 이미 암호화된 값은 건너뛰므로 여러 번 실행해도 됩니다.
- 실행: uv run python scripts/encrypt_scan_rows.py
"""
# ruff: noqa: E402

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from tortoise import Tortoise

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.crypto import check_encryption_key
from app.core.db.databases import TORTOISE_ORM
from app.repositories.scan_repository import check_stored_rows_readable, encrypt_plain_rows


async def main() -> None:
    check_encryption_key()  # 키가 없으면 DB를 건드리기 전에 멈춤
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        changed = await encrypt_plain_rows()
        await check_stored_rows_readable()
        print(f"암호화한 행(문서·페이지) {changed}건. 이제 앱을 켤 수 있어요.")
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main())
