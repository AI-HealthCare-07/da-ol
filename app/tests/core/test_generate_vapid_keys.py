"""scripts/generate_vapid_keys.py가 만든 키가 pywebpush(py_vapid)에서 그대로 쓰이는지 확인합니다."""

import base64

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02

from scripts.generate_vapid_keys import generate_vapid_keys


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def test_private_key_is_accepted_and_matches_public_key() -> None:
    private, public = generate_vapid_keys()

    loaded = Vapid02.from_string(private)  # pywebpush가 VAPID_PRIVATE_KEY를 읽는 방법
    loaded_public = b64url(
        loaded.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )

    assert loaded_public == public  # 브라우저에 주는 공개키와 서버 비밀키가 한 쌍
    assert "authorization" in {k.lower() for k in loaded.sign({"sub": "mailto:t@example.com", "aud": "https://x.test"})}


def test_keys_fit_one_env_line_and_differ_each_time() -> None:
    first, second = generate_vapid_keys(), generate_vapid_keys()

    assert first != second
    for key in first:
        assert key.isascii() and "\n" not in key and "=" not in key and " " not in key
    assert (len(first[0]), len(first[1])) == (43, 87)  # 32바이트 비밀키, 65바이트 공개키
