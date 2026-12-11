"""DB에 저장하는 민감 정보 암호화 (NFR-004, ERD 공통 규칙 '암호화 표시 컬럼은 AES-256').

어디에 쓰나: ERD에 '암호화'로 표시된 text 칸. 지금은 medical_documents.parsed_result·masked_lines(#104)이고
(document_pages.ocr_text는 저장하지 않고 평문만 막음, #125),
건강 프로필(allergies, condition_text)·챗봇 질문(chat_messages.content)도 같은 함수를 쓰면 됩니다.

방식
- AES-256-GCM(cryptography 패키지). 값마다 새 nonce(12바이트)를 만들고, 태그로 위변조를 확인합니다.
- 저장 형식: "v1:" + base64(nonce + 암호문 + 태그). 앞의 "v1:"로 암호화된 값인지 알아보고, 방식이 바뀌면 v2로 올립니다.
- 같은 글자를 두 번 암호화해도 결과가 다르므로, 암호화한 칸으로는 검색·비교·정렬을 할 수 없습니다.

키
- 환경 변수 DATA_ENCRYPTION_KEY: 32바이트를 base64로 적은 값. 만드는 법:
  python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"
- .env·배포 환경에만 두고 커밋하지 않습니다. 키를 잃으면 암호화한 값은 되살릴 수 없습니다.
- 앱이 시작할 때 check_encryption_key()로 키가 없거나 형식이 틀린지 먼저 확인합니다(app/main.py).
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from functools import lru_cache
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core import config

TOKEN_PREFIX = "v1:"
KEY_BYTES = 32  # AES-256
NONCE_BYTES = 12
KEY_ENV_NAME = "DATA_ENCRYPTION_KEY"
KEY_HELP = (
    f'.env에 {KEY_ENV_NAME}를 넣어 주세요. 만드는 법: python -c "import base64, os; '
    'print(base64.b64encode(os.urandom(32)).decode())"'
)


class EncryptionKeyError(RuntimeError):
    """키가 없거나 형식이 틀림. 앱 시작을 멈춥니다."""


class DecryptionError(RuntimeError):
    """저장된 값을 풀 수 없음: 키가 바뀌었거나, 값이 손상됐거나, 암호화하지 않은(평문) 값."""


def _load_key(raw: str) -> bytes:
    if not raw:
        raise EncryptionKeyError(f"암호화 키가 없어요. {KEY_HELP}")
    try:
        key = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise EncryptionKeyError(f"{KEY_ENV_NAME}가 base64 형식이 아니에요. {KEY_HELP}") from None
    if len(key) != KEY_BYTES:
        raise EncryptionKeyError(
            f"{KEY_ENV_NAME}는 {KEY_BYTES}바이트(AES-256)여야 해요(지금 {len(key)}바이트). {KEY_HELP}"
        )
    return key


@lru_cache(maxsize=1)
def _cipher() -> AESGCM:
    return AESGCM(_load_key(config.DATA_ENCRYPTION_KEY))


def reset_key_cache() -> None:
    """키를 바꾼 뒤(테스트 등) 다시 읽게 합니다."""
    _cipher.cache_clear()


def check_encryption_key() -> None:
    """키가 없거나 형식이 틀리면 EncryptionKeyError. 앱 시작 때 부릅니다."""
    _cipher()


def is_encrypted(value: str | None) -> bool:
    return value is not None and value.startswith(TOKEN_PREFIX)


def encrypt_text(plaintext: str) -> str:
    nonce = os.urandom(NONCE_BYTES)
    sealed = _cipher().encrypt(nonce, plaintext.encode("utf-8"), None)
    return TOKEN_PREFIX + base64.b64encode(nonce + sealed).decode("ascii")


def decrypt_text(token: str) -> str:
    if not is_encrypted(token):
        raise DecryptionError("암호화되지 않은 값이에요(평문 행). scripts/encrypt_scan_rows.py로 바꿔 주세요")
    try:
        raw = base64.b64decode(token[len(TOKEN_PREFIX) :], validate=True)
        plain = _cipher().decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], None)
    except (binascii.Error, ValueError, InvalidTag):
        # 내용은 메시지·로그에 남기지 않음
        raise DecryptionError(
            f"저장된 값을 풀 수 없어요. {KEY_ENV_NAME}가 암호화할 때와 같은지 확인해 주세요"
        ) from None
    return plain.decode("utf-8")


def encrypt_json(value: Any) -> str:
    """JSON으로 바꾼 뒤 암호화. parsed_result·masked_lines처럼 구조가 있는 값을 text 칸에 넣을 때."""
    return encrypt_text(json.dumps(value, ensure_ascii=False))


def decrypt_json(token: str | None) -> Any:
    return None if token is None else json.loads(decrypt_text(token))
