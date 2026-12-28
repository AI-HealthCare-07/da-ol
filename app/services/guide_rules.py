"""가이드 생성 제한과 조회 시 시간 초과 판정 (명세 7-1)."""

from datetime import datetime, timedelta

from app.core import config
from app.models.enums import GuideStatus

# 7-1 비고 5분 규칙. '만드는 중'인데 updated_at에서 이만큼 지나면 실패로 봅니다(7-1 조회·홈이 같이 씀)
# 회원을 기다리게 하는 기준이 아니라 워커가 멈춘 것을 알아내는 안전장치라 길게 둠. LLM 오류는 기다리지 않고 바로 failed (5주차 멘토링)
GUIDE_TIMEOUT = timedelta(minutes=5)
IN_PROGRESS_STATUSES = (GuideStatus.GENERATING, GuideStatus.VERIFYING)


def is_guide_timed_out(status: GuideStatus, updated_at: datetime, now: datetime | None = None) -> bool:
    """만드는 중(generating·verifying)인데 updated_at에서 5분이 넘게 지났으면 True. 판단만 하고 상태는 failed로 변경되지 않습니다."""
    now = now or datetime.now(config.TIMEZONE)
    return status in IN_PROGRESS_STATUSES and now - updated_at > GUIDE_TIMEOUT
