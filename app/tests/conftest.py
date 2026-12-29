import asyncio
import base64
import os
from collections.abc import Generator
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
import pytest_asyncio
from _pytest.fixtures import FixtureRequest
from tortoise import Tortoise, connections, generate_config
from tortoise.contrib.test import finalizer, initializer

from app.core import config
from app.core.crypto import reset_key_cache
from app.core.db.databases import TORTOISE_APP_MODELS

TEST_BASE_URL = "http://test"
TEST_DB_LABEL = "models"
TEST_DB_TZ = "Asia/Seoul"

# 테스트용 암호화 키(32바이트, 실제 키 아님). .env에 키가 없어도 테스트가 돌고, 실제 키를 쓰지 않게 항상 덮어씁니다.
TEST_ENCRYPTION_KEY = base64.b64encode(b"daol-test-key-not-for-production").decode()
config.DATA_ENCRYPTION_KEY = TEST_ENCRYPTION_KEY
reset_key_cache()

# Tortoise는 테스트 DB를 만들 때 DB 이름 없이 먼저 접속하는데, 이때 asyncpg는 사용자 이름과 같은 DB로 접속합니다.
# DB_USER가 postgres가 아니면 그런 DB가 없으므로, 항상 존재하는 postgres DB로 접속하게 합니다.
os.environ.setdefault("PGDATABASE", "postgres")


def get_test_db_config() -> dict[str, Any]:
    tortoise_config = generate_config(
        db_url=f"postgres://{config.DB_USER}:{config.DB_PASSWORD}@{config.DB_HOST}:{config.DB_PORT}/test",
        app_modules={TEST_DB_LABEL: TORTOISE_APP_MODELS},
        connection_label=TEST_DB_LABEL,
        testing=True,
    )
    tortoise_config["timezone"] = TEST_DB_TZ

    return tortoise_config


_generate_schemas = Tortoise.generate_schemas

TEST_DB_EXTENSIONS = (
    "vector",  # rag_chunks.embedding이 vector 타입이라 확장이 없으면 표를 만들 수 없음
    "pg_trgm",  # 약 이름 유사도 검색(drug_repository의 similarity()·% 연산자)
)


async def generate_schemas_with_extensions(*args: Any, **kwargs: Any) -> None:
    """테스트 DB에 표를 만들기 전에 확장(TEST_DB_EXTENSIONS)을 켭니다."""
    sql = "".join(f"CREATE EXTENSION IF NOT EXISTS {name};" for name in TEST_DB_EXTENSIONS)
    await connections.get(TEST_DB_LABEL).execute_script(sql)
    await _generate_schemas(*args, **kwargs)


class FakeQueue:
    """작업 큐(arq `ArqRedis`) 대역. 넣은 작업을 (함수 이름, 인자, 키워드 인자) 목록으로 기록합니다.
    데모 IP 한도(app/services/demo_service.py)가 쓰는 카운터(`incr`·`expireat`)도 흉내 냅니다."""

    def __init__(self) -> None:
        self.jobs: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.counters: dict[str, int] = {}
        self.expire_at: dict[str, datetime] = {}

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> None:
        self.jobs.append((function, args, kwargs))

    async def incr(self, key: str) -> int:
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    async def expireat(self, key: str, when: datetime) -> bool:
        self.expire_at[key] = when
        return True


@pytest.fixture(autouse=True)
def fake_queue() -> Generator[FakeQueue]:
    """API 테스트가 응답 뒤 작업을 넣을 때 진짜 Redis에 접속하거나 작업을 쌓지 않게 큐를 가짜로 바꿉니다(app/core/queue.py, NFR-002)."""
    fake = FakeQueue()
    with patch("app.core.queue.get_queue", new=AsyncMock(return_value=fake)):
        yield fake


@pytest.fixture(autouse=True)
def fake_server_log_writes() -> Generator[None]:
    """API 테스트가 TestCase 단일 트랜잭션 연결에서 백그라운드 server_logs 적재와 충돌하지 않게 기본 비활성화합니다.

    적재·예외 격리·태스크 대기 동작은 app/tests/core/test_server_logs.py에서 직접 검증합니다.
    """
    with (
        patch("app.core.middleware.schedule_access_log", return_value=None),
        patch("app.core.exceptions.schedule_error_log", return_value=None),
    ):
        yield


@pytest.fixture(scope="session", autouse=True)
def initialize(request: FixtureRequest) -> Generator[None]:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    with (
        patch("tortoise.contrib.test.getDBConfig", Mock(return_value=get_test_db_config())),
        patch.object(Tortoise, "generate_schemas", generate_schemas_with_extensions),
    ):
        initializer(modules=TORTOISE_APP_MODELS)
    yield
    finalizer()
    loop.close()


@pytest_asyncio.fixture(autouse=True, scope="session")  # type: ignore[type-var]
def event_loop() -> None:
    pass
