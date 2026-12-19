"""웹 푸시(REQ-NOTI-002)용 VAPID 키 한 쌍을 새로 만들어 .env에 붙일 줄을 출력합니다.

- 서버(워커)는 VAPID_PRIVATE_KEY, 프론트 빌드는 VITE_VAPID_PUBLIC_KEY(공개키)를 씁니다. 한 쌍이어야 합니다.
- 비밀키는 .env에만 넣고 커밋하지 않습니다. 이 스크립트는 파일을 만들거나 읽지 않고 화면에만 출력합니다.
- 키를 바꾸면 기존 구독이 모두 못 쓰게 되니(푸시 서버가 거절), 배포 중인 서비스에서는 한 번 만든 키를 유지합니다.

실행: `uv run python scripts/generate_vapid_keys.py`
"""

import base64

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def generate_vapid_keys() -> tuple[str, str]:
    """(비밀키, 공개키). 둘 다 줄바꿈 없는 base64url이라 .env 한 줄에 들어갑니다."""
    vapid = Vapid02()
    vapid.generate_keys()
    private = _b64url(vapid.private_key.private_numbers().private_value.to_bytes(32, "big"))
    public = _b64url(
        vapid.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    return private, public


def main() -> None:
    private, public = generate_vapid_keys()
    print("# 서버: 배포용 envs/.prod.env와 로컬 .env 에 (연락처는 실제 쓰는 메일로)")
    print(f"VAPID_PRIVATE_KEY={private}")
    print("VAPID_SUBJECT=mailto:you@example.com")
    print()
    print("# 프론트: 배포는 envs/.prod.env, 로컬 개발은 frontend/.env.local 에 (공개키라 노출돼도 됨)")
    print(f"VITE_VAPID_PUBLIC_KEY={public}")


if __name__ == "__main__":
    main()
