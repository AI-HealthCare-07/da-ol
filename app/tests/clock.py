"""테스트에서 쓰는 '오늘'. 서버는 회원 일과의 날짜 경계로 오늘을 정하므로(routine_today(), 명세 4-10) 같은 기준을 씁니다."""

from datetime import date, datetime

from app.core import config
from app.services.daily_routine import Routines, routine_day


def default_routine_today() -> date:
    """일과를 저장하지 않은 회원의 오늘. 00:00~03:00에는 어제입니다(kst_today()는 그때 하루 앞섭니다)."""
    return routine_day(Routines(weekday=None, weekend=None), datetime.now(tz=config.TIMEZONE))
