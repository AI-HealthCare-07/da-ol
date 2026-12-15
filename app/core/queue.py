"""작업 큐: FastAPI가 오래 걸리는 일을 Redis에 넣는 쪽 (NFR-002, 12/9 회의 B안). 담당: 민정

FastAPI는 일을 Redis에 넣기만 하고, 워커(`app/worker.py`)가 꺼내 실행합니다. 큐 도구는 arq입니다(ARCHITECTURE D3).
- 연결은 처음 넣을 때 만듭니다. Redis가 꺼져 있어도 앱은 뜨고, 연결에 실패하면 다음 작업 때 다시 시도합니다.
- 넣기에 실패해도 API 응답은 바꾸지 않습니다. 가이드는 30초 뒤 실패로 보이고 회원이 다시 시도합니다(명세 7-2).
  처방 읽기는 90초 뒤 조회할 때 `ocr_failed(timeout)`으로 보입니다(명세 6장).
- 가이드 30초 제한(`GUIDE_TIMEOUT`)은 워커가 꺼낸 때부터 다시 셉니다(`app/worker.py`). 큐에서 기다리는 동안에도
  30초가 지나면 화면이 조회할 때 실패로 바뀌고, 그 뒤에 꺼낸 작업은 건너뜁니다(7-1, 12/11 유정 리뷰).
"""

import asyncio
import logging

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.core import config
from app.models.enums import AttemptType

logger = logging.getLogger(__name__)

GUIDE_JOB = "generate_guide"  # app/worker.py의 함수 이름과 같아야 워커가 찾음
SCAN_JOB = "read_scan"  # 처방 읽기(PDF 그리기·OCR·정리). app/worker.py에 같은 이름으로 등록

_queue: ArqRedis | None = None
_lock = asyncio.Lock()


def redis_settings() -> RedisSettings:
    """넣는 쪽과 워커가 같은 Redis를 보도록 한 곳에서 만듭니다. 연결 대기를 짧게 해서 Redis가 꺼졌을 때 오래 매달리지 않게 합니다."""
    return RedisSettings(host=config.REDIS_HOST, port=config.REDIS_PORT, conn_timeout=2, conn_retries=1)


async def get_queue() -> ArqRedis:
    global _queue
    async with _lock:
        if _queue is None:
            _queue = await create_pool(redis_settings())
        return _queue


async def close_queue() -> None:
    """앱이 끝날 때 연결을 닫습니다(app/main.py lifespan)."""
    global _queue
    if _queue is not None:
        await _queue.aclose()
        _queue = None


async def enqueue_guide(
    guide_id: int, *, use_cache: bool = True, attempt_type: AttemptType = AttemptType.INITIAL
) -> None:
    """가이드 생성 작업을 큐에 넣습니다. BackgroundTasks로 등록해서 응답·커밋이 끝난 뒤에 넣어야
    워커가 커밋 전 가이드 행을 읽지 않습니다. 실패하면 에러 종류만 남깁니다(be-code-convention 5장).

    `use_cache`는 run_guide_generation에 그대로 넘깁니다. 2차 '다시 만들기'(GUIDE-005)가 False로 부릅니다(12/11 유정 리뷰).
    `attempt_type`도 그대로 넘겨 guide_attempts에 시도 종류로 남깁니다(VERI-006, 명세 6-5). 7-2 [다시 시도]는 `user_retry`.
    """
    try:
        q = await get_queue()
        await q.enqueue_job(GUIDE_JOB, guide_id, use_cache=use_cache, attempt_type=attempt_type.value)
    except Exception as e:
        logger.warning("guide enqueue failed: guide_id=%s error=%s", guide_id, type(e).__name__)


async def enqueue_scan(scan_id: int, *, from_saved_lines: bool = False) -> None:
    """처방 읽기 작업(run_scan_job)을 큐에 넣습니다. 업로드·문서 종류 다시 고르기가 커밋 뒤 BackgroundTasks로 부릅니다.

    90초 제한은 업로드 시각(processing_started_at)부터라 워커에서 다시 재지 않습니다. 큐에서 기다린 시간도 들어갑니다.
    같은 문서를 다시 넣을 수 있게(다시 고르기) 작업 id를 고정하지 않습니다. 실패하면 에러 종류만 남깁니다.
    """
    try:
        q = await get_queue()
        await q.enqueue_job(SCAN_JOB, scan_id, from_saved_lines=from_saved_lines)
    except Exception as e:
        logger.warning("scan enqueue failed: scan_id=%s error=%s", scan_id, type(e).__name__)
