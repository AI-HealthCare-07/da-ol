"""데모 계정으로 둘러보기 (REQ-USER-014, 명세 4장 `POST /auth/demo`, ARCHITECTURE D12). 담당: 설아

원본 회원(`app/jobs/demo_template.py`)과 데모 회원이 같이 쓰는 체험용 값과, 원본 회원의 샘플 처방을 데모 회원에게
복사하는 함수를 둡니다.
"""

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from redis.exceptions import RedisError
from starlette import status
from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config, queue
from app.core.exceptions import AppError, ErrorCode
from app.models.enums import (
    DayType,
    Gender,
    GuideStatus,
    GuideType,
    IntakeStatus,
    PrescriptionSource,
    PrescriptionStatus,
    SignupType,
)
from app.models.guides import Guide
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, Prescription, PrescriptionItem
from app.models.users import User
from app.services.demo_limits import DEMO_TEMPLATE_KAKAO_ID
from app.services.intake_service import judge_flower
from app.services.prescription_service import build_intake_logs

logger = logging.getLogger(__name__)

# 샘플 처방 시작일을 오늘−6일로 옮겨 홈 요일 미니 약통·화단에 지난 기록이 보이게 합니다(명세 4장 '복사 규칙').
DEMO_PAST_DAYS = 6
# 지난 6일 중 일부만 먹은 날(며칠 전). 그날 가장 늦은 회차를 안 먹은 것으로 둬서 빈 흙이 됩니다. 나머지 날은 다 먹어 꽃이 핍니다.
DEMO_PARTIAL_DAYS_AGO = frozenset({5, 2})

# 체험용 추가 정보. 샘플 처방의 하루날디정(전립선 약) 때문에 남성으로 둡니다.
DEMO_PROFILE: dict[str, Any] = {"name": "김다올", "birth_date": date(1962, 5, 15), "gender": Gender.MALE}
# 생활습관 가이드에 회원 상황 카드(음주)가 나오도록 일주일 2번 마심. 기저질환은 넣지 않습니다.
# 데모 회원은 원본 회원의 가이드를 복사하므로 두 회원의 건강 프로필이 같아야 합니다.
DEMO_HEALTH_PROFILE: dict[str, Any] = {
    "height_cm": 170,
    "weight_kg": 70,
    "is_smoker": False,
    "drinks_per_week": 2,
    "exercise_per_week": 2,
}


# 데모 회원은 만든 지 24시간이 지나면 정리 작업이 지웁니다(명세 4장 '24시간 정리', REQ-USER-014)
DEMO_USER_TTL = timedelta(hours=24)


async def purge_expired_demo_users(now: datetime) -> int:
    """만든 지 24시간 지난 데모 회원을 지우고 지운 수를 돌려줍니다. 원본 회원은 지우지 않습니다.

    처방·기록·꽃·가이드·가이드 시도·피드백·리프레시 토큰은 CASCADE로 같이 지워지고, `llm_call_logs`는 `user_id`만
    비고 `is_demo`가 남습니다. 데모 회원은 사진을 올릴 수 없어 지울 파일이 없습니다. 한 명이 실패해도 나머지는 계속 지웁니다.
    """
    expired = await User.filter(signup_type=SignupType.DEMO, created_at__lte=now - DEMO_USER_TTL).exclude(
        kakao_id=DEMO_TEMPLATE_KAKAO_ID
    )
    deleted = 0
    for user in expired:
        try:
            await user.delete()
            deleted += 1
        except Exception as e:
            logger.warning("demo user purge failed: user_id=%d error=%s", user.id, type(e).__name__)
    return deleted


# 같은 IP에서 하루(KST 0시 기준) 만들 수 있는 데모 회원 수(제안값, 명세 4장 'IP 한도')
DEMO_LOGINS_PER_IP_PER_DAY = 5


async def count_demo_login(ip: str, now: datetime) -> int:
    """오늘 이 IP에서 데모 회원을 만든 횟수를 Redis에서 1 올리고 돌려줍니다. 키는 다음 KST 0시에 사라집니다.

    IP는 DB에 저장하지 않습니다. Redis 연결 오류는 그대로 올립니다.
    """
    today = now.astimezone(config.TIMEZONE).date()
    key = f"demo:ip:{today:%Y%m%d}:{ip}"
    redis = await queue.get_queue()
    count = await redis.incr(key)
    await redis.expireat(key, datetime.combine(today + timedelta(days=1), time(0), tzinfo=config.TIMEZONE))
    return count


async def check_demo_ip_limit(ip: str, now: datetime) -> None:
    """IP 한도를 넘으면 429 `RATE_LIMITED`, Redis에 닿지 못하면 503 `DEMO_UNAVAILABLE`입니다.

    데모데이 스위치(`DEMO_LIMITS_OFF`)가 켜져 있으면 세지도 막지도 않습니다(행사장 와이파이는 IP 하나를 함께 씀).
    """
    if config.DEMO_LIMITS_OFF:
        return
    try:
        count = await count_demo_login(ip, now)
    except (RedisError, OSError) as e:
        logger.warning("demo ip count failed: error=%s", type(e).__name__)
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE, ErrorCode.DEMO_UNAVAILABLE, "지금은 둘러보기를 쓸 수 없어요"
        ) from e
    if count > DEMO_LOGINS_PER_IP_PER_DAY:
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            ErrorCode.RATE_LIMITED,
            "오늘은 더 둘러볼 수 없어요. 카카오로 시작해 보세요",
        )


# 7-2-1 '다 만든 상태'와 같음. 일부 문장을 원문으로 바꾼 가이드도 회원 화면에 정상으로 보입니다.
TEMPLATE_READY_STATUSES = frozenset({GuideStatus.COMPLETED, GuideStatus.COMPLETED_WITH_REPLACEMENTS})


async def is_demo_template_ready() -> bool:
    """원본 회원이 있고, 처방마다 복약·생활습관 가이드가 다 만든 상태인지 봅니다. 아니면 둘러보기는 503입니다."""
    template = await User.get_or_none(kakao_id=DEMO_TEMPLATE_KAKAO_ID)
    if template is None:
        return False
    prescription_ids = await Prescription.filter(user_id=template.id, status=PrescriptionStatus.ACTIVE).values_list(
        "id", flat=True
    )
    if not prescription_ids:
        return False
    guides = await Guide.filter(prescription_id__in=list(prescription_ids)).values_list(
        "prescription_id", "guide_type", "status"
    )
    ready = {(pid, guide_type) for pid, guide_type, status in guides if status in TEMPLATE_READY_STATUSES}
    return all((pid, guide_type) in ready for pid in prescription_ids for guide_type in GuideType)


async def ensure_demo_template_ready() -> None:
    """원본 회원이 준비되지 않았으면 503 `DEMO_UNAVAILABLE`입니다."""
    if not await is_demo_template_ready():
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE, ErrorCode.DEMO_UNAVAILABLE, "지금은 둘러보기를 쓸 수 없어요"
        )


async def copy_demo_prescriptions(conn: BaseDBAsyncClient, user_id: int, now: datetime) -> dict[int, int]:
    """원본 회원의 처방·약·복용 조건·시간표를 데모 회원에게 복사합니다. 부른 쪽 트랜잭션에서 돌고 커밋하지 않습니다.

    - 시작일·처방일은 오늘−6일. `source = ocr`, `document = None`이라 직접 입력 하루 3회에 세지 않습니다.
    - 복용 기록은 시작일(오늘−6일)부터 처방이 끝나는 날까지 만듭니다(`create_prescription()`과 같은 함수).
      지난 6일은 먹은 것(5·2일 전은 그날 가장 늦은 회차만 안 먹음), 오늘은 지금보다 이른 회차를 먹은 것으로 두고,
      날짜마다 `judge_flower()`로 꽃을 판정합니다. 부르는 쪽이 새 회원 행을 만든 트랜잭션이라 잠금 순서를 지킵니다.
    - 가이드는 내용·상태·검증 결과(`check`)·`input_hash`를 그대로 복사하고, 내용 안의 `prescription_item_id`만 새 값으로
      바꿉니다. LLM을 부르지 않습니다.
    - 반환: {원본 처방 약 id: 복사한 처방 약 id}. 가이드의 `prescription_item_id`를 바꿀 때 씁니다.
    - 원본 회원이 없으면 아무것도 복사하지 않고 빈 dict입니다.
    """
    template = await User.get_or_none(kakao_id=DEMO_TEMPLATE_KAKAO_ID).using_db(conn)
    if template is None:
        return {}

    now_kst = now.astimezone(config.TIMEZONE)
    today = now_kst.date()
    start = today - timedelta(days=DEMO_PAST_DAYS)
    from_start = datetime.combine(start, time.min, tzinfo=config.TIMEZONE)
    logs: list[IntakeLog] = []
    item_ids: dict[int, int] = {}
    prescription_ids: dict[int, int] = {}
    prescriptions = (
        await Prescription.filter(user_id=template.id, status=PrescriptionStatus.ACTIVE).order_by("id").using_db(conn)
    )
    for prescription in prescriptions:
        copied = await Prescription.create(
            user_id=user_id,
            document_id=None,
            source=PrescriptionSource.OCR,
            hospital_name=prescription.hospital_name,
            prescribed_date=start,
            status=PrescriptionStatus.ACTIVE,
            using_db=conn,
        )
        prescription_ids[prescription.id] = copied.id
        items = (
            await PrescriptionItem.filter(prescription_id=prescription.id)
            .order_by("id")
            .using_db(conn)
            .prefetch_related("conditions__schedules")
        )
        for item in items:
            copied_item = await PrescriptionItem.create(
                prescription_id=copied.id,
                drug_id=item.drug_id,  # type: ignore[attr-defined]
                drug_name_raw=item.drug_name_raw,
                source_text=item.source_text,
                dose_text=item.dose_text,
                dose_amount=item.dose_amount,
                dose_unit=item.dose_unit,
                cycle_type=item.cycle_type,
                cycle_weekdays=item.cycle_weekdays,
                cycle_interval_weeks=item.cycle_interval_weeks,
                times_per_day=item.times_per_day,
                start_date=start,
                total_days=item.total_days,
                notify_enabled=item.notify_enabled,
                using_db=conn,
            )
            item_ids[item.id] = copied_item.id
            slots = [await _copy_condition(conn, condition, copied_item.id) for condition in item.conditions]
            logs += build_intake_logs(
                user_id=user_id,
                prescription_item_id=copied_item.id,
                dose_text=item.dose_text,
                start_date=start,
                total_days=item.total_days,
                slots=[slot for slot in slots if slot is not None],
                now_kst=from_start,
            )
    if logs:
        _mark_past_doses(logs, now_kst)
        await IntakeLog.bulk_create(logs, using_db=conn)
        await User.filter(id=user_id).using_db(conn).select_for_update().get()  # judge_flower는 회원 행을 잠근 뒤(4장)
        for days_ago in range(DEMO_PAST_DAYS, -1, -1):
            await judge_flower(conn, user_id, today - timedelta(days=days_ago), today=today)
    await _copy_guides(conn, user_id, prescription_ids, item_ids)
    return item_ids


async def _copy_guides(
    conn: BaseDBAsyncClient, user_id: int, prescription_ids: dict[int, int], item_ids: dict[int, int]
) -> None:
    guides = await Guide.filter(prescription_id__in=list(prescription_ids)).order_by("id").using_db(conn)
    for guide in guides:
        await Guide.create(
            user_id=user_id,
            prescription_id=prescription_ids[guide.prescription_id],  # type: ignore[attr-defined]
            guide_type=guide.guide_type,
            status=guide.status,
            content=_with_new_item_ids(guide.content, item_ids),
            prompt_version_id=guide.prompt_version_id,  # type: ignore[attr-defined]
            input_hash=guide.input_hash,
            used_default_profile=guide.used_default_profile,
            using_db=conn,
        )


def _with_new_item_ids(value: Any, item_ids: dict[int, int]) -> Any:
    """가이드 내용 안의 `prescription_item_id`(복약 drugs[], 생활습관 items[])를 복사한 처방 약 id로 바꾼 새 값."""
    if isinstance(value, dict):
        return {
            key: item_ids[item]
            if key == "prescription_item_id" and item in item_ids
            else _with_new_item_ids(item, item_ids)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_with_new_item_ids(item, item_ids) for item in value]
    return value


def _mark_past_doses(logs: list[IntakeLog], now_kst: datetime) -> None:
    """지난 날은 먹은 것(일부만 먹은 날은 가장 늦은 회차를 안 먹음), 오늘은 지금보다 이른 회차를 먹은 것으로 바꿉니다."""
    today = now_kst.date()
    latest: dict[date, time] = {}
    for log in logs:
        latest[log.log_date] = max(latest.get(log.log_date, log.scheduled_time), log.scheduled_time)
    for log in logs:
        at = datetime.combine(log.log_date, log.scheduled_time, tzinfo=config.TIMEZONE)
        if at >= now_kst:
            continue
        days_ago = (today - log.log_date).days
        if days_ago in DEMO_PARTIAL_DAYS_AGO and log.scheduled_time == latest[log.log_date]:
            log.status = IntakeStatus.MISSED
        else:
            log.status = IntakeStatus.TAKEN
            log.taken_at = at


async def _copy_condition(conn: BaseDBAsyncClient, condition: DoseCondition, item_id: int) -> tuple[int, time] | None:
    """복용 조건과 시간표를 복사하고, 복용 기록을 만들 (복사한 조건 id, 평일 시각)을 돌려줍니다. 시각이 없으면 None."""
    copied = await DoseCondition.create(
        prescription_item_id=item_id,
        slot_no=condition.slot_no,
        condition_type=condition.condition_type,
        meal=condition.meal,
        offset_minutes=condition.offset_minutes,
        interval_hours=condition.interval_hours,
        time_basis=condition.time_basis,
        source_phrase=condition.source_phrase,
        parsed_by=condition.parsed_by,
        user_confirmed=condition.user_confirmed,
        using_db=conn,
    )
    slot: tuple[int, time] | None = None
    for schedule in condition.schedules:
        if schedule.day_type == DayType.WEEKDAY and schedule.calculated_time is not None:
            slot = (copied.id, schedule.calculated_time)
        await DoseSchedule.create(
            dose_condition_id=copied.id,
            day_type=schedule.day_type,
            calculated_time=schedule.calculated_time,
            status=schedule.status,
            adjusted_time=schedule.adjusted_time,
            adjust_warning=schedule.adjust_warning,
            group_key=schedule.group_key,
            using_db=conn,
        )
    return slot
