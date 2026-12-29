from datetime import UTC, datetime

from app.core.utils.kst import KST, kst_day_start


def test_kst_day_start():
    # UTC 11/26 15:30 = 한국 11/27 00:30 → 한국 기준 11/27 00:00
    start = kst_day_start(datetime(2026, 11, 26, 15, 30, tzinfo=UTC))
    assert start == datetime(2026, 11, 27, 0, 0, tzinfo=KST)
    # 시간대 없는 시각은 이미 한국 시간으로 봄
    assert kst_day_start(datetime(2026, 11, 27, 13, 5)) == datetime(2026, 11, 27, 0, 0)
