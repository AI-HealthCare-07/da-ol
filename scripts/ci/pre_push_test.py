"""pre-push 훅: DB 컨테이너가 켜져 있는지 확인한 뒤 백엔드 pytest를 돌립니다.

실행: uv run --group app python -m scripts.ci.pre_push_test (.pre-commit-config.yaml의 backend-test)
run_test.sh와 달리 DB가 꺼져 있으면 건너뛰지 않고 푸시를 막습니다.
"""

import os
import socket
import subprocess
import sys

from app.core import config

LOCAL_HOST = "localhost"
CONNECT_TIMEOUT_SECONDS = 1


def is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT_SECONDS):
            return True
    except OSError:
        return False


def find_db() -> tuple[str, int] | None:
    # .env의 DB_HOST가 컨테이너 이름(db)일 수 있어서, 안 닿으면 localhost + 노출 포트(DB_EXPOSE_PORT)로 다시 시도함
    expose_port = int((config.model_extra or {}).get("db_expose_port") or config.DB_PORT)
    for host, port in ((config.DB_HOST, config.DB_PORT), (LOCAL_HOST, expose_port)):
        if is_port_open(host, port):
            return host, port
    return None


def main() -> int:
    found = find_db()
    if found is None:
        print(
            "[실패] DB에 연결할 수 없어 푸시를 멈춥니다. `docker compose up -d db`로 DB를 켠 뒤 다시 푸시해 주세요.",
            file=sys.stderr,
        )
        return 1

    host, port = found
    env = {
        **os.environ,
        # 환경변수가 .env보다 우선이라, 실제로 닿은 주소로 테스트가 붙음
        "DB_HOST": host,
        "DB_PORT": str(port),
        # Windows 기본 인코딩(cp949)으로 한국어 파일을 읽다 깨지는 것 방지
        "PYTHONUTF8": "1",
    }
    # coverage.exe는 Windows 앱 제어 정책에 막힐 수 있어 python -m pytest로 실행 (troubleshooting 11-6)
    return subprocess.run([sys.executable, "-m", "pytest", "app", "-q"], env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
