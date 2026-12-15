"""한국 시간(KST) 날짜 계산 공용 함수. 처방 인식(하루 20회)·챗봇(하루 50회) 사용량 집계에서 함께 씁니다."""

from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))  # 한국은 서머타임이 없어 고정 +9시간(Windows에서 tzdata 없이도 동작)


def kst_day_start(now: datetime) -> datetime:
    """하루 사용량을 셀 '오늘'의 시작(한국 시간 자정)."""
    if now.tzinfo is None:  # Tortoise use_tz=False면 이미 Asia/Seoul 기준의 시간대 없는 시각
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    return now.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
