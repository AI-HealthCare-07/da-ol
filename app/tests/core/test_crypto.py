"""공용 암호화(app/core/crypto.py): 되돌리기, 값마다 다른 결과, 키 없음·형식 틀림·다른 키·위변조·평문 처리."""

import base64
from collections.abc import Iterator

import pytest

from app.core import config, crypto
from app.core.crypto import (
    DecryptionError,
    EncryptionKeyError,
    check_encryption_key,
    decrypt_json,
    decrypt_text,
    encrypt_json,
    encrypt_text,
    is_encrypted,
)

OTHER_KEY = base64.b64encode(b"another-32-byte-key-for-testing!").decode()


@pytest.fixture
def use_key() -> Iterator:
    """테스트 안에서 키를 바꾸고, 끝나면 conftest 키로 되돌립니다."""
    original = config.DATA_ENCRYPTION_KEY

    def set_key(value: str) -> None:
        config.DATA_ENCRYPTION_KEY = value
        crypto.reset_key_cache()

    yield set_key
    set_key(original)


def test_round_trip_korean_text():
    text = "[이름] 님 가상정 5mg 1일 3회"
    token = encrypt_text(text)
    assert token.startswith("v1:") and "가상정" not in token  # DB에서 보면 읽을 수 없음
    assert decrypt_text(token) == text


def test_same_text_gives_different_tokens():
    # 값마다 새 nonce라서 같은 글자도 결과가 다름 → 암호화한 칸으로는 비교·검색 불가
    assert encrypt_text("같은 글자") != encrypt_text("같은 글자")


def test_json_round_trip_and_none():
    value = {"drugs": [{"line_no": 1, "drug_name": {"value": "가상정"}}], "masked": True}
    assert decrypt_json(encrypt_json(value)) == value
    assert decrypt_json(None) is None


@pytest.mark.parametrize(
    ("key", "message"),
    [
        ("", "암호화 키가 없어요"),
        ("not base64!!", "base64 형식이 아니에요"),
        (base64.b64encode(b"short").decode(), "32바이트"),
    ],
)
def test_bad_key_stops_at_startup(use_key, key, message):
    use_key(key)
    with pytest.raises(EncryptionKeyError, match=message):
        check_encryption_key()


def test_other_key_cannot_decrypt(use_key):
    token = encrypt_text("민감 정보")
    use_key(OTHER_KEY)
    with pytest.raises(DecryptionError, match="DATA_ENCRYPTION_KEY"):
        decrypt_text(token)


def test_tampered_token_is_rejected():
    token = encrypt_text("민감 정보")
    raw = bytearray(base64.b64decode(token[3:]))
    raw[-1] ^= 1
    with pytest.raises(DecryptionError):
        decrypt_text("v1:" + base64.b64encode(bytes(raw)).decode())


def test_plaintext_row_is_not_read_silently():
    # 암호화 전에 저장된 평문 JSON은 그대로 읽지 않고 변환 스크립트를 안내
    assert not is_encrypted('{"drugs": []}')
    with pytest.raises(DecryptionError, match="encrypt_scan_rows"):
        decrypt_json('{"drugs": []}')


def test_error_messages_do_not_contain_value():
    token = encrypt_text("주민번호가 섞인 값")
    with pytest.raises(DecryptionError) as err:
        decrypt_text(token[:-4] + "AAAA")
    assert "주민번호" not in str(err.value) and token not in str(err.value)
