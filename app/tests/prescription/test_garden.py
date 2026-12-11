"""내 화단 GET /gardens/me (명세 7-A, REQ-MED-006) 테스트.

날짜 칸: 꽃(flower) / 빈 흙(soil) / 빈 칸(empty). 순응도: 어제까지 7일·30일, 필요시 약 제외.
"""

from datetime import date

from app.dtos.garden import AdherenceWindow
from app.services.garden_service import adherence_window, day_state, month_days


# ---- 날짜 칸·순응도 계산 (DB 없음) ----
def test_month_days():
    assert len(month_days(date(2027, 2, 10))) == 28
    days = month_days(date(2026, 12, 11))
    assert (days[0], days[-1], len(days)) == (date(2026, 12, 1), date(2026, 12, 31), 31)


def test_day_state():
    today = date(2026, 12, 11)
    past = date(2026, 12, 10)
    assert day_state(past, today, bloomed=True, has_scheduled=True) == "flower"
    assert day_state(past, today, bloomed=False, has_scheduled=True) == "soil"
    assert day_state(past, today, bloomed=False, has_scheduled=False) == "empty"  # 기록 없음·필요시 약만
    assert day_state(today, today, bloomed=True, has_scheduled=True) == "flower"
    assert day_state(today, today, bloomed=False, has_scheduled=True) == "empty"  # 오늘은 아직 안 끝남
    assert day_state(date(2026, 12, 12), today, bloomed=False, has_scheduled=True) == "empty"


def test_adherence_window():
    assert adherence_window(12, 14) == AdherenceWindow(percent=86, taken_count=12, scheduled_count=14)
    assert adherence_window(1, 8).percent == 13  # 12.5 → 13 (0.5 올림)
    assert adherence_window(0, 3).percent == 0
    assert adherence_window(0, 0) == AdherenceWindow(percent=None, taken_count=0, scheduled_count=0)
