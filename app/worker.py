"""워커: 큐(Redis)에서 일을 꺼내 실행하는 별도 프로세스 (NFR-002, 12/9 회의 B안). 담당: 민정

API(uvicorn)와 같은 이미지로 compose의 `worker` 서비스에서 따로 돕니다. 가이드 생성(generate_guide)과
처방 읽기(read_scan: PDF 그리기·OCR·약 정보 정리)를 하고, 1분마다 복용 시각 웹 푸시(send_dose_pushes_job)와 파트너 카카오톡 알림(send_partner_alerts_job)을 보냅니다. 넣는 쪽은 `app/core/queue.py`입니다.

실행: `uv run --no-sync arq app.worker.WorkerSettings`
- Linux 컨테이너용입니다. arq가 Windows에 없는 신호(SIGUSR1 등)를 써서, Windows에서는 Docker로 띄웁니다.
"""

import logging
from datetime import datetime
from typing import Any

from arq import cron, func
from tortoise import Tortoise

from app.core import config
from app.core.crypto import check_encryption_key
from app.core.db.databases import TORTOISE_ORM
from app.core.queue import SCAN_JOB, redis_settings
from app.dependencies.scan import get_file_store_dep, get_scan_deps
from app.jobs.dose_push import run_dose_pushes
from app.jobs.partner_alert import run_partner_alerts
from app.models.enums import AttemptType, GuideStatus
from app.models.guides import Guide
from app.services.guide_service import run_guide_generation
from app.services.log_store import save_job_error
from app.services.scan_service import JOB_TIMEOUT, run_scan_job

logger = logging.getLogger(__name__)

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"  # app/jobs/cleanup.py와 같은 형식


def setup_app_logging() -> None:
    """app.* 로거(guide_service 등)의 INFO를 워커 로그에 찍습니다(12/11 유정 리뷰).

    arq는 자기 로거(arq)만 설정해서, 이게 없으면 app 쪽은 WARNING 이상만 시각 없이 나옵니다.
    루트(basicConfig)에 붙이면 루트로도 넘어가는 arq 로그가 두 번 찍혀서 app 로거에만 붙입니다.
    """
    app_logger = logging.getLogger("app")
    if app_logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    app_logger.addHandler(handler)
    app_logger.setLevel(logging.INFO)


async def restart_guide_timer(guide_id: int) -> None:
    """'만드는 중'인 가이드의 updated_at을 지금으로 바꿔, 5분 제한(7-1)을 큐에서 꺼낸 때부터 다시 세게 합니다.

    큐에서 기다린 시간 때문에 시작하자마자 실패로 보이지 않게 하려는 것입니다(12/11 유정 리뷰).
    이미 실패로 바뀐 가이드(큐에서 5분 넘게 기다림)는 건드리지 않고, run_guide_generation이 건너뜁니다.
    """
    await Guide.filter(id=guide_id, status=GuideStatus.GENERATING).update(updated_at=datetime.now(config.TIMEZONE))


async def generate_guide(
    _ctx: dict[str, Any], guide_id: int, use_cache: bool = True, attempt_type: str = AttemptType.INITIAL.value
) -> None:
    """가이드 하나를 만듭니다(명세 7-7). '만드는 중'이 아닌 가이드는 run_guide_generation이 건너뛰어서 두 번 들어와도 안전합니다.

    예상 못 한 에러도 밖으로 던지지 않습니다. 던지면 arq가 에러 메시지와 스택을 그대로 로그에 남기는데,
    거기에 처방 내용이 섞일 수 있어서 종류 이름만 남깁니다(be-code-convention 5장). 가이드는 5분 뒤 실패로 보입니다.
    """
    try:
        await restart_guide_timer(guide_id)
        await run_guide_generation(guide_id, use_cache=use_cache, attempt_type=AttemptType(attempt_type))
    except Exception as e:
        logger.error("guide job failed: guide_id=%s error=%s", guide_id, type(e).__name__)
        await save_job_error(job_name="generate_guide", target_id=guide_id, error_type=type(e).__name__)


async def read_scan(_ctx: dict[str, Any], scan_id: int, from_saved_lines: bool = False) -> None:
    """처방 하나를 읽습니다(명세 6장 POST /scans 처리 순서). 부품은 API와 같은 get_scan_deps로 만듭니다.

    run_scan_job이 취소·시간 초과·실패를 문서 상태로 남깁니다. 그 밖의 예상 못 한 에러도 밖으로 던지지 않고
    종류 이름만 남깁니다(처방 글자가 섞일 수 있어 arq가 메시지·스택을 찍지 않게). 문서는 90초 뒤 timeout으로 보입니다.
    """
    try:
        deps = get_scan_deps(get_file_store_dep())
        await run_scan_job(deps, scan_id, from_saved_lines=from_saved_lines)
    except Exception as e:
        logger.error("scan job failed: scan_id=%s error=%s", scan_id, type(e).__name__)
        await save_job_error(job_name="read_scan", target_id=scan_id, error_type=type(e).__name__)


async def send_dose_pushes_job(_ctx: dict[str, Any]) -> None:
    """복용 시각이 된 회차에 웹 푸시를 보냅니다(명세 7-G, NOTI-002). 1분마다 돕니다."""
    await run_dose_pushes()


async def send_partner_alerts_job(_ctx: dict[str, Any]) -> None:
    """파트너에게 미복용·체크 카카오톡 알림을 보냅니다(명세 7-G, NOTI-006). VAPID와 상관없이 1분마다 돕니다."""
    await run_partner_alerts()


async def startup(_ctx: dict[str, Any]) -> None:
    setup_app_logging()
    check_encryption_key()  # 처방을 풀어 읽으므로 앱과 같은 키가 필요 (app/jobs/cleanup.py와 같음)
    await Tortoise.init(config=TORTOISE_ORM)


async def shutdown(_ctx: dict[str, Any]) -> None:
    await Tortoise.close_connections()


class WorkerSettings:
    # 읽기는 90초 제한(JOB_TIMEOUT, 업로드 시각부터)을 스스로 지켜서, 워커 기본 제한(job_timeout)과 따로 정함
    cron_jobs = [
        cron(send_dose_pushes_job),  # 기본값이 매분 0초(arq)
        cron(send_partner_alerts_job, second=30),  # 웹 푸시와 겹치지 않게 매분 30초
    ]
    functions = [generate_guide, func(read_scan, name=SCAN_JOB, timeout=JOB_TIMEOUT.total_seconds() + 30)]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = redis_settings()
    # 실패는 회원의 [다시 시도](7-2)로. 같은 가이드를 다시 돌려도 안전하지만 LLM을 두 번 부르지 않게.
    # 처방 읽기도 다시 돌리지 않음(CLOVA·LLM 두 번 방지). 워커 재시작으로 끊기면 90초 뒤 timeout으로 보임
    max_tries = 1
    job_timeout = 330  # 가이드 자체 제한 5분(GUIDE_TIMEOUT)보다 넉넉히
