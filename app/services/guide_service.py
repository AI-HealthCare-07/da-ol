"""가이드 생성 시작·실행 (API 명세서 7-7, GUIDE-001·002·007).

- start_guide_generation(): create_prescription()(민정)이 처방 저장 마지막에 부릅니다.
  같은 트랜잭션에서 guides 2행(복약·생활습관)을 '만드는 중'으로 만들고, 실제 생성은 응답을 보낸 뒤 백그라운드에서 합니다.
- run_guide_generation(): 가이드 하나를 실제로 만드는 작업입니다. 7-2 [다시 시도]도 이 함수를 다시 부릅니다.
"""

import logging
from datetime import datetime, timedelta

from fastapi import BackgroundTasks
from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.models.enums import GuideStatus, GuideType
from app.models.guides import Guide
from app.models.prescriptions import Prescription

logger = logging.getLogger(__name__)

# 7-1 비고 30초 규칙. '만드는 중'인데 updated_at에서 이만큼 지나면 실패로 봅니다(7-1 조회·홈이 같이 씀)
GUIDE_TIMEOUT = timedelta(seconds=30)
IN_PROGRESS_STATUSES = (GuideStatus.GENERATING, GuideStatus.VERIFYING)


def is_guide_timed_out(status: GuideStatus, updated_at: datetime, now: datetime | None = None) -> bool:
    """만드는 중(generating·verifying)인데 updated_at에서 30초가 넘게 지났으면 True. 판단만 하고 상태는 failed로 변경되지 않습니다."""
    now = now or datetime.now(config.TIMEZONE)
    return status in IN_PROGRESS_STATUSES and now - updated_at > GUIDE_TIMEOUT


async def start_guide_generation(
    db: BaseDBAsyncClient, prescription_id: int, background_tasks: BackgroundTasks
) -> dict[str, int]:
    """복약·생활습관 가이드 행을 만들고 생성 작업을 등록합니다. 커밋은 부른 쪽 API가 합니다.

    반환: {"medication": guide_id, "lifestyle": guide_id}
    """
    prescription = await Prescription.get(id=prescription_id, using_db=db)
    guide_ids: dict[str, int] = {}
    for guide_type in (GuideType.MEDICATION, GuideType.LIFESTYLE):
        guide = await Guide.create(
            user_id=prescription.user_id,
            prescription_id=prescription_id,
            guide_type=guide_type,
            status=GuideStatus.GENERATING,
            using_db=db,
        )
        guide_ids[guide_type.value] = guide.id
        # 등록한 작업은 응답을 보낸 뒤(트랜잭션 커밋 뒤) 실행돼서, 가이드 행을 확실히 읽을 수 있어요.
        background_tasks.add_task(run_guide_generation, guide.id)
    return guide_ids


async def run_guide_generation(guide_id: int) -> None:
    """가이드 하나를 만듭니다. 백그라운드에서 돌아서 요청의 DB 연결을 쓰지 않습니다.

    1차 틀: LLM 생성(7-7 처리 순서 2~6)은 API 키를 받은 뒤 채웁니다.
    그 전까지는 '실패'로 바꿔서 화면이 '만드는 중'에 멈추지 않고 '다시 시도'를 보여 주게 합니다(GUIDE-007).
    """
    # '만드는 중'인 행만 바꿔 이미 끝난 가이드를 늦게 실행된 작업이 덮어쓰지 않도록 조치
    # update()는 updated_at을 자동으로 채우지 않아서 직접 넣음(7-1의 30초 규칙·7-2 재시도가 이 값 확인)
    updated = await Guide.filter(id=guide_id, status=GuideStatus.GENERATING).update(
        status=GuideStatus.FAILED, content=None, updated_at=datetime.now(config.TIMEZONE)
    )
    if not updated:  # 행이 없거나 이미 다른 상태
        logger.warning("guide not generating, skipped: guide_id=%s", guide_id)
        return
    logger.info("guide generation not implemented yet, marked failed: guide_id=%s", guide_id)
