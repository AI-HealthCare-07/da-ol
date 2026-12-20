"""테스트에서 쓰는 '오늘'. 서버는 회원 일과의 날짜 경계로 오늘을 정하므로(routine_today(), 명세 4-10) 같은 기준을 씁니다."""

import time
from datetime import date, datetime, timedelta

from app.core import config
from app.services.daily_routine import Routines, routine_day

_DEFAULT = Routines(weekday=None, weekend=None)
# 테스트 한 건이 이 안에 끝난다고 보고, 경계가 이만큼 남았으면 경계를 지난 뒤 오늘을 정합니다
_BOUNDARY_GUARD = timedelta(seconds=2)


def default_routine_today() -> date:
    """일과를 저장하지 않은 회원의 오늘. 00:00~03:00에는 어제입니다(kst_today()는 그때 하루 앞섭니다).

    서버는 요청 때 시각을 따로 재므로, 경계 바로 앞이면 테스트 도중 서버의 오늘이 바뀝니다. 그때는 경계를 지날 때까지 기다립니다.
    """
    now = datetime.now(tz=config.TIMEZONE)
    if routine_day(_DEFAULT, now) != routine_day(_DEFAULT, now + _BOUNDARY_GUARD):
        time.sleep(_BOUNDARY_GUARD.total_seconds())
        now = datetime.now(tz=config.TIMEZONE)
    return routine_day(_DEFAULT, now)
