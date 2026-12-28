import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import ORJSONResponse

from app.apis.v1 import v1_routers
from app.core.crypto import check_encryption_key
from app.core.db.databases import initialize_tortoise
from app.core.exceptions import register_exception_handlers
from app.core.middleware import RequestLoggingMiddleware, install_drop_traceback_filter
from app.core.queue import close_queue
from app.repositories.scan_repository import check_stored_rows_readable
from app.services.log_store import drain_log_tasks
from app.services.rag_keyword import get_kiwi

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
install_drop_traceback_filter()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """앱이 시작할 때 암호화 키를 확인합니다(NFR-004, #104).

    register_tortoise가 이 lifespan을 감싸서 DB 연결 뒤에 실행됩니다. 키가 없거나 형식이 틀리면
    EncryptionKeyError, 저장된 값을 이 키로 풀 수 없으면 DecryptionError로 시작이 멈춥니다.
    """
    check_encryption_key()
    await check_stored_rows_readable()
    await asyncio.to_thread(get_kiwi)  # 첫 챗봇 질문이 기다리지 않도록 형태소 분석기를 미리 불러옴(GUIDE-003)
    yield
    await drain_log_tasks()
    await close_queue()  # 작업 큐 연결 닫기 (연결은 처음 넣을 때 생김, app/core/queue.py)


app = FastAPI(
    default_response_class=ORJSONResponse,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)
initialize_tortoise(app)
register_exception_handlers(app)
app.add_middleware(RequestLoggingMiddleware)

app.include_router(v1_routers)
