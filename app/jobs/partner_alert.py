"""파트너 미복용·체크 알림 발송 작업 (명세 7-G [내부] send_partner_alerts(), REQ-NOTI-006). 담당: 설아

회원 토큰으로 카카오 '친구에게 보내기'를 써서 파트너에게 보냅니다. VAPID와 상관없는 따로 된 cron입니다.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.core import config
from app.models.enums import ConsentType, IntakeStatus, NotificationChannel, NotificationType, PartnerStatus, UserStatus
from app.models.intake import IntakeLog
from app.models.notifications import Notification, PartnerLink
from app.models.users import User, UserConsent
from app.services.daily_routine import Routines, dose_datetime, routine_day, routine_of_day
from app.services.daily_routine_service import load_routines
from app.services.kakao_talk import (
    KakaoApiError,
    KakaoScopeMissingError,
    KakaoTalkClient,
    KakaoTokenInvalidError,
    get_kakao_talk_client,
)
from app.services.kakao_token_service import KakaoTokenUnavailableError, member_access_token

logger = logging.getLogger(__name__)

SEND_WINDOW = timedelta(minutes=10)  # 알림 시각부터 이 안에만 보냄. 워커가 더 오래 멈췄던 회차는 보내지 않음
TITLE = "다올"
LINK_PATH = "/partner"
FAIL_TOKEN_EXPIRED = "token_expired"
FAIL_CONSENT_WITHDRAWN = "consent_withdrawn"
FAIL_API_ERROR = "api_error"


@dataclass(frozen=True)
class PartnerDose:
    """알림을 보낼 회차 하나와 받을 연결"""

    link: PartnerLink
    log_date: date
    scheduled_time: time
    label: str = ""


def slot_label(routines: Routines, log_date: date, at: time) -> str:
    """복용 시각에 가장 가까운 그날 끼니·취침으로 시간대를 정합니다(아침·점심·저녁·자기 전)."""
    routine = routine_of_day(routines, log_date).routine
    anchors = [
        (routine.breakfast, "아침"),
        (routine.lunch, "점심"),
        (routine.dinner, "저녁"),
        (routine.bedtime, "자기 전"),
    ]
    dose_at = dose_datetime(routines, log_date, at)
    return min(
        ((abs(dose_datetime(routines, log_date, t) - dose_at), label) for t, label in anchors if t is not None),
        key=lambda pair: pair[0],
    )[1]


async def _live_links() -> list[PartnerLink]:
    """보낼 수 있는 연결: active, 회원·파트너 모두 활동 중, 회원 partner_share·파트너 partner_receive 동의."""
    links = await PartnerLink.filter(
        status=PartnerStatus.ACTIVE,
        user__status=UserStatus.ACTIVE,
        partner_user__status=UserStatus.ACTIVE,
        partner_kakao_uuid__not_isnull=True,
    ).prefetch_related("user")
    sharing = set(
        await UserConsent.filter(consent_type=ConsentType.PARTNER_SHARE, agreed=True).values_list("user_id", flat=True)
    )
    receiving = set(
        await UserConsent.filter(consent_type=ConsentType.PARTNER_RECEIVE, agreed=True).values_list(
            "user_id", flat=True
        )
    )
    return [link for link in links if link.user_id in sharing and link.partner_user_id in receiving]


async def find_missed_doses(now: datetime, links: list[PartnerLink]) -> list[PartnerDose]:
    """알림 시각(복용 + wait_minutes)이 지금부터 10분 전 사이이고, 회원의 오늘이며, pending이 남은 회차.

    필요시 약(`scheduled_time` NULL)은 빼고, 알림 시각이 그날 취침 시각 뒤면 보내지 않습니다.
    """
    due: list[PartnerDose] = []
    day = now.date()
    for link in links:
        slots = (
            await IntakeLog.filter(
                user_id=link.user_id,
                status=IntakeStatus.PENDING,
                scheduled_time__not_isnull=True,
                log_date__gte=day - timedelta(days=1),
                log_date__lte=day + timedelta(days=1),  # 경계가 자정 전인 일과는 log_date가 내일일 수 있음
            )
            .distinct()
            .values_list("log_date", "scheduled_time")
        )
        if not slots:
            continue
        routines = await load_routines(None, link.user_id)
        today = routine_day(routines, now)
        wait = timedelta(minutes=link.wait_minutes)
        for log_date, scheduled_time in sorted(set(slots)):
            if log_date != today:
                continue
            alert_at = dose_datetime(routines, log_date, scheduled_time) + wait
            bedtime = dose_datetime(routines, log_date, routine_of_day(routines, log_date).routine.bedtime)
            if now - SEND_WINDOW <= alert_at <= now and alert_at <= bedtime:
                label = slot_label(routines, log_date, scheduled_time)
                due.append(PartnerDose(link, log_date, scheduled_time, label))
    return due


async def find_checked_doses(now: datetime, links: list[PartnerLink]) -> list[PartnerDose]:
    """미복용 알림을 보낸 회차 중 약이 모두 taken이 된 회차(아직 회원의 같은 오늘일 때만).

    조회 때 지난 pending이 missed로 바뀌므로(4장) 'pending 없음'이 아니라 '모두 taken'으로 봅니다.
    """
    due: list[PartnerDose] = []
    for link in links:
        routines = await load_routines(None, link.user_id)
        today = routine_day(routines, now)
        sent = await Notification.filter(
            user_id=link.partner_user_id,
            subject_user_id=link.user_id,
            type=NotificationType.PARTNER_MISSED,
            channel=NotificationChannel.KAKAO,
            log_date=today,
            sent_at__not_isnull=True,
        ).values_list("scheduled_time", flat=True)
        for scheduled_time in sent:
            statuses = await IntakeLog.filter(
                user_id=link.user_id, log_date=today, scheduled_time=scheduled_time
            ).values_list("status", flat=True)
            if statuses and all(s == IntakeStatus.TAKEN for s in statuses):
                due.append(PartnerDose(link, today, scheduled_time))
    return due


async def _pause(link_id: int, reason: str) -> None:
    await PartnerLink.filter(id=link_id, status=PartnerStatus.ACTIVE).update(
        status=PartnerStatus.PAUSED, paused_reason=reason
    )


async def _send(
    dose: PartnerDose, type_: NotificationType, text: str, kakao: KakaoTalkClient, now: datetime, paused: set[int]
) -> None:
    """이력 행을 먼저 넣고(이미 있으면 건너뜀) 회원 토큰으로 파트너에게 보냅니다."""
    link = dose.link
    if link.id in paused:
        return  # 이번 실행에서 앞 회차가 연결을 잠시 껐음
    note, created = await Notification.get_or_create(
        user_id=link.partner_user_id,
        subject_user_id=link.user_id,
        type=type_,
        channel=NotificationChannel.KAKAO,
        log_date=dose.log_date,
        scheduled_time=dose.scheduled_time,
        defaults={"title": TITLE, "body": text, "link_path": LINK_PATH, "partner_link_id": link.id},
    )
    if not created:
        return
    fail_reason: str | None = None
    try:
        access_token = await member_access_token(link.user_id, kakao, now)
        await kakao.send_to_friend(
            access_token,
            link.partner_kakao_uuid,
            text=text,
            link_url=f"{config.FRONTEND_BASE_URL.rstrip('/')}{LINK_PATH}",
        )
    except (KakaoTokenUnavailableError, KakaoTokenInvalidError):
        fail_reason = FAIL_TOKEN_EXPIRED
    except KakaoScopeMissingError:
        fail_reason = FAIL_CONSENT_WITHDRAWN
    except KakaoApiError:
        fail_reason = FAIL_API_ERROR  # 파트너가 '친구 목록에 나를 보여주기'를 끈 경우도 여기(연결 그대로)
    except Exception as e:
        # 토큰·uuid가 섞일 수 있어 종류 이름만 남깁니다(be-code-convention 5장)
        logger.warning("partner alert failed: link_id=%s error=%s", link.id, type(e).__name__)
        fail_reason = FAIL_API_ERROR

    if fail_reason is None:
        await Notification.filter(id=note.id).update(sent_at=now)
        return
    await Notification.filter(id=note.id).update(fail_reason=fail_reason)
    if fail_reason in (FAIL_TOKEN_EXPIRED, FAIL_CONSENT_WITHDRAWN):
        await _pause(link.id, fail_reason)
        paused.add(link.id)
    logger.info("partner alert not sent: link_id=%s reason=%s", link.id, fail_reason)


def missed_text(nickname: str, label: str) -> str:
    """잠금 화면에 보이므로 약 이름은 넣지 않습니다."""
    return f"{nickname}님이 아직 {label} 약을 체크하지 않았어요. 한번 챙겨 주세요."


def checked_text(nickname: str) -> str:
    return f"{nickname}님이 약을 체크했어요."


async def send_partner_alerts(now: datetime, kakao: KakaoTalkClient) -> None:
    """체크 알림을 먼저, 그다음 미복용 알림을 보냅니다(명세 7-G)."""
    links = await _live_links()
    if not links:
        return
    paused: set[int] = set()
    for dose in await find_checked_doses(now, links):
        member: User = dose.link.user
        await _send(dose, NotificationType.PARTNER_CHECKED, checked_text(member.nickname), kakao, now, paused)
    for dose in await find_missed_doses(now, links):
        member = dose.link.user
        text = missed_text(member.nickname, dose.label)
        await _send(dose, NotificationType.PARTNER_MISSED, text, kakao, now, paused)


async def run_partner_alerts() -> None:
    """워커가 1분마다 부르는 작업. 예상 못 한 에러도 밖으로 던지지 않고 종류 이름만 남깁니다(개인 정보 보호)."""
    try:
        await send_partner_alerts(datetime.now(config.TIMEZONE), get_kakao_talk_client())
    except Exception as e:
        logger.error("partner alert job failed: error=%s", type(e).__name__)
