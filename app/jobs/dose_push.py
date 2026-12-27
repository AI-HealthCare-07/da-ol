"""복용 시각 웹 푸시 발송 작업 (명세 7-G [내부] send_dose_pushes(), REQ-NOTI-002). 담당: 설아"""

import asyncio
import json
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from pywebpush import WebPushException, webpush

from app.core import config
from app.core.validators.push_endpoint import is_allowed_push_endpoint
from app.models.enums import IntakeStatus, NotificationChannel, NotificationType, UserStatus
from app.models.intake import IntakeLog
from app.models.notifications import Notification, PushSubscription
from app.services.daily_routine import Routines, dose_datetime, routine_day, routine_of_day
from app.services.daily_routine_service import load_routines

logger = logging.getLogger(__name__)

SEND_WINDOW = timedelta(minutes=10)  # 복용 시각부터 이 안에 있는 회차만 보냄. 워커가 더 오래 멈췄던 회차는 보내지 않음


@dataclass(frozen=True)
class DueDose:
    """푸시를 보낼 회차 하나(회원·날짜·시각). pending_count = 아직 체크하지 않은 약 수"""

    user_id: int
    log_date: date
    scheduled_time: time
    pending_count: int


async def find_due_doses(now: datetime) -> list[DueDose]:
    """지금(KST)부터 10분 전 사이에 복용 시각이 있고, 그 회원의 지금 하루(`routine_today()`)이며, 아직 체크 안 한 약이 있는 회차.

    필요시 약(`scheduled_time`이 NULL)과 구독이 없는 회원은 빠지고, 그날 취침 시각 뒤 회차도 뺍니다(취침 전 약은 취침 시각 그대로라 보냄).
     날짜·자정 넘김은 `dose_datetime()`으로 실제 일시를 구해 견줍니다.
    """
    day = now.date()
    # 탈퇴(30일 유예) 회원은 구독과 처방이 남아 있어도 보내지 않습니다
    subscribed = (
        await PushSubscription.filter(user__status=UserStatus.ACTIVE).distinct().values_list("user_id", flat=True)
    )
    logs = await IntakeLog.filter(
        user_id__in=subscribed,
        status=IntakeStatus.PENDING,
        scheduled_time__not_isnull=True,
        log_date__gte=day - timedelta(days=1),
        log_date__lte=day + timedelta(days=1),  # 경계가 자정 전인 일과는 log_date가 내일일 수 있음
    ).values_list("user_id", "log_date", "scheduled_time")

    counts: Counter[tuple[int, date, time]] = Counter()
    for user_id, log_date, scheduled_time in logs:
        counts[(user_id, log_date, scheduled_time)] += 1

    due: list[DueDose] = []
    routines_by_user: dict[int, tuple[date, Routines]] = {}
    for (user_id, log_date, scheduled_time), pending in sorted(counts.items()):
        if user_id not in routines_by_user:
            routines = await load_routines(None, user_id)
            routines_by_user[user_id] = (routine_day(routines, now), routines)
        today, routines = routines_by_user[user_id]
        if log_date != today:
            continue
        at = dose_datetime(routines, log_date, scheduled_time)
        bedtime = dose_datetime(routines, log_date, routine_of_day(routines, log_date).routine.bedtime)
        if now - SEND_WINDOW <= at <= now and at <= bedtime:
            due.append(DueDose(user_id, log_date, scheduled_time, pending))
    return due


@dataclass(frozen=True)
class PushTarget:
    """푸시를 받을 기기 하나(브라우저 `PushSubscription`)"""

    endpoint: str
    p256dh: str
    auth: str


class PushGoneError(Exception):
    """푸시 서버가 404·410을 줌 = 더 이상 쓸 수 없는 구독"""


# 보내기 함수: 성공하면 아무것도 안 돌려주고, 구독이 사라졌으면 PushGoneError, 그 밖의 실패는 다른 예외를 냅니다.
PushSender = Callable[[PushTarget, str], Awaitable[None]]


PUSH_TITLE = "다올"
PUSH_TTL_SEC = 600  # 푸시 서버가 기기에 못 전하면 버리는 시간. 복용 시각 10분 뒤에는 보내지 않는 것과 같게
PUSH_TIMEOUT_SEC = 10
GONE_STATUS_CODES = (404, 410)
FAIL_API_ERROR = "api_error"  # 하나도 보내지 못함(notifications.fail_reason)


def push_body(scheduled_time: time, pending_count: int) -> str:
    """잠금 화면에 보이므로 약 이름은 넣지 않습니다(12/19 결정)."""
    return f"{scheduled_time:%H:%M} 약 드실 시간이에요 ({pending_count}개)"


def push_link_path(log_date: date, scheduled_time: time) -> str:
    """누르면 열릴 홈 주소. 회차를 펼치는 쿼리 모양은 프론트 구현(구역 4) 때 맞춥니다."""
    return f"/?date={log_date.isoformat()}&time={scheduled_time:%H:%M}"


async def send_dose_pushes(now: datetime, send: PushSender) -> None:
    """복용 시각이 된 회차마다 이력을 먼저 남기고, 그 회원의 모든 구독으로 보냅니다(명세 7-G)."""
    for dose in await find_due_doses(now):
        title, body = PUSH_TITLE, push_body(dose.scheduled_time, dose.pending_count)
        link_path = push_link_path(dose.log_date, dose.scheduled_time)
        # 이력 행을 먼저 만듭니다. unique에 걸리면(get_or_create가 기존 행을 돌려줌) 이미 보낸 회차라 건너뜁니다.
        note, created = await Notification.get_or_create(
            user_id=dose.user_id,
            subject_user_id=dose.user_id,
            type=NotificationType.DOSE,
            channel=NotificationChannel.WEB_PUSH,
            log_date=dose.log_date,
            scheduled_time=dose.scheduled_time,
            defaults={"title": title, "body": body, "link_path": link_path},
        )
        if not created:
            continue
        payload = json.dumps({"title": title, "body": body, "url": link_path}, ensure_ascii=False)
        any_sent = False
        for sub in await PushSubscription.filter(user_id=dose.user_id):
            if not is_allowed_push_endpoint(sub.endpoint):
                await sub.delete()  # 허용 목록 전에 저장된 푸시 서버가 아닌 주소. 요청을 보내지 않음(SSRF)
                continue
            try:
                await send(PushTarget(sub.endpoint, sub.p256dh, sub.auth), payload)
                any_sent = True
            except PushGoneError:
                await sub.delete()  # 404·410: 앱을 지웠거나 권한을 끈 기기. 다시 켜면 구독이 새로 저장됨
            except Exception as e:
                # 푸시 서버 응답에 주소 등이 섞일 수 있어 종류 이름만 남깁니다(be-code-convention 5장)
                logger.warning("dose push failed: user_id=%s error=%s", dose.user_id, type(e).__name__)
        if any_sent:
            await Notification.filter(id=note.id).update(sent_at=now)
        else:
            await Notification.filter(id=note.id).update(fail_reason=FAIL_API_ERROR)


async def web_push_send(target: PushTarget, payload: str) -> None:
    """pywebpush로 푸시 서버에 보냅니다. 404·410이면 PushGoneError, 그 밖의 실패는 WebPushException 그대로.

    pywebpush는 동기 함수라 스레드에서 돌립니다. vapid_claims는 호출 때마다 pywebpush가 값을 더하므로 새로 만들어 넘깁니다.
    """
    try:
        await asyncio.to_thread(
            webpush,
            subscription_info={"endpoint": target.endpoint, "keys": {"p256dh": target.p256dh, "auth": target.auth}},
            data=payload,
            vapid_private_key=config.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": config.VAPID_SUBJECT},
            ttl=PUSH_TTL_SEC,
            timeout=PUSH_TIMEOUT_SEC,
        )
    except WebPushException as e:
        if getattr(e.response, "status_code", None) in GONE_STATUS_CODES:
            raise PushGoneError from None
        raise


SUBJECT_PREFIXES = ("mailto:", "https://")


async def run_dose_pushes() -> None:
    """워커가 1분마다 부르는 작업. VAPID 키가 없으면 이력도 남기지 않고 건너뜁니다(키를 넣은 뒤 10분 안의 회차는 보낼 수 있게).

    예상 못 한 에러도 밖으로 던지지 않습니다. 던지면 arq가 메시지와 스택을 로그에 남기는데 개인 정보가 섞일 수 있어
    종류 이름만 남깁니다(be-code-convention 5장). 다음 분에 다시 돕니다.
    """
    if not config.VAPID_PRIVATE_KEY or not config.VAPID_SUBJECT:
        logger.warning("dose push skipped: VAPID keys are not set")
        return
    if not config.VAPID_SUBJECT.startswith(SUBJECT_PREFIXES) or config.VAPID_SUBJECT in SUBJECT_PREFIXES:
        # 값은 로그에 남기지 않습니다(이메일). 형식이 틀리면 서명 단계에서 VapidException이 나 모든 발송이 실패합니다.
        logger.warning("dose push skipped: VAPID_SUBJECT must start with mailto: or https://")
        return
    try:
        await send_dose_pushes(datetime.now(config.TIMEZONE), web_push_send)
    except Exception as e:
        logger.error("dose push job failed: error=%s", type(e).__name__)
