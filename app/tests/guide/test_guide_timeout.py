"""가이드 30초 판단 is_guide_timed_out() (app/services/guide_service.py). DB에 저장된 가이드를 사용하지 않고 상태와 시각 값만 입력해 확인합니다."""

from datetime import datetime, timedelta

from app.core import config
from app.models.enums import GuideStatus
from app.services.guide_service import GUIDE_TIMEOUT, is_guide_timed_out

NOW = datetime(2026, 12, 1, 15, 0, 0, tzinfo=config.TIMEZONE)


def test_timeout_is_30_seconds():
    assert GUIDE_TIMEOUT == timedelta(seconds=30)


def test_generating_over_30_seconds_is_timed_out():
    assert is_guide_timed_out(GuideStatus.GENERATING, NOW - timedelta(seconds=31), NOW)
    assert is_guide_timed_out(GuideStatus.VERIFYING, NOW - timedelta(seconds=31), NOW)


def test_exactly_30_seconds_is_not_yet():
    # 30초를 초과해야 실패로 판단하므로 30초는 아직 실패에 포함되지 않습니다.
    assert not is_guide_timed_out(GuideStatus.GENERATING, NOW - timedelta(seconds=30), NOW)


def test_finished_guides_are_never_timed_out():
    long_ago = NOW - timedelta(days=1)
    for status in (GuideStatus.COMPLETED, GuideStatus.COMPLETED_WITH_REPLACEMENTS, GuideStatus.FAILED):
        assert not is_guide_timed_out(status, long_ago, NOW)


def test_now_defaults_to_current_time():
    assert is_guide_timed_out(GuideStatus.GENERATING, datetime(2026, 1, 1, tzinfo=config.TIMEZONE))
