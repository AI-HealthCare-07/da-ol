"""하루치 복용 기록 (명세 4장 GET /intakes?date=). 담당: 민정

- get_daily_intakes(): GET /intakes와 GET /home?date=(5장, 설아)가 같이 부름
- get_day_summary(): 그날 먹은 수 / 전체 수(필요시 약 제외). PATCH /intakes, GET /home의 week도 같은 기준
"""

from datetime import date, datetime, timedelta
from itertools import groupby
from typing import Literal, cast

from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.dtos.intake import (
    AsNeededItem,
    CheckCondition,
    DailyIntakes,
    DaySummary,
    Flower,
    FlowerJudged,
    IntakeItem,
    IntakeSlot,
    ScheduleCheckItem,
)
from app.models.enums import DoseConditionType, IntakeStatus, ScheduleStatus
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, PrescriptionItem
from app.services.prescription_query import (
    ConditionParts,
    display_drug_name,
    dose_reason,
    dose_schedule_status,
    drug_reason,
    format_condition_label,
    format_condition_summary,
    item_end_date,
)

VIEW_DAYS = 7  # 조회: 오늘−6일 ~ 오늘 (요일 미니 약통 7일)
EDIT_DAYS = 4  # 수정: 오늘−3일 ~ 오늘

CheckReason = Literal["meal_unknown", "timing_unknown"]


class IntakeDateOutOfRangeError(Exception):
    """조회 범위(오늘−6일 ~ 오늘) 밖 날짜. API가 VALIDATION_ERROR(422)로 바꿉니다."""

    def __init__(self, log_date: date) -> None:
        super().__init__(f"log_date {log_date} out of range")
        self.log_date = log_date


async def get_daily_intakes(
    conn: BaseDBAsyncClient,
    user_id: int,
    log_date: date,
    *,
    now: datetime | None = None,
) -> DailyIntakes:
    """그날 복용 기록을 복용 시각 순으로 묶어 돌려줍니다.

    1. 조회 범위 밖이면 IntakeDateOutOfRangeError
    2. 오늘 이전 날짜의 pending → missed (스케줄러가 없어서 조회 때 갱신. 2차에 자정 작업으로)
    3. slots: scheduled_time이 같은 기록끼리 묶음, 필요시 약 기록은 빼기
    4. as_needed_items: 그날 복용 중인 필요시 약
    5. schedule_check_items: 오늘만, 복용 중이면서 dose_schedules.status = needs_check인 약
    6. day_summary(get_day_summary()), flower(그날 daily_flowers 행이 있는지)

    커밋하지 않습니다. 2번 때문에 조회 API지만 부른 API가 커밋합니다.
    now를 넣으면 그 시각(KST) 기준으로 오늘을 정합니다(테스트용).
    """
    today = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE).date()
    if not today - timedelta(days=VIEW_DAYS - 1) <= log_date <= today:
        raise IntakeDateOutOfRangeError(log_date)

    # 2. 스케줄러가 없어서 조회 때 오늘 이전 pending을 한 번에 missed로 (요일 미니 약통 개수도 맞게)
    await (
        IntakeLog.filter(user_id=user_id, log_date__lt=today, status=IntakeStatus.PENDING)
        .using_db(conn)
        .update(status=IntakeStatus.MISSED)
    )

    logs = await (
        IntakeLog.filter(user_id=user_id, log_date=log_date, is_as_needed=False)
        .using_db(conn)
        .prefetch_related("prescription_item__drug", "dose_condition")
    )
    logs.sort(key=lambda log: (log.scheduled_time, log.prescription_item_id, log.id))  # type: ignore[attr-defined]
    slots = [
        IntakeSlot(scheduled_time=at.strftime("%H:%M"), items=[_intake_item(log) for log in group])
        for at, group in groupby(logs, key=lambda log: log.scheduled_time)
    ]

    return DailyIntakes(
        log_date=log_date,
        is_editable=log_date >= today - timedelta(days=EDIT_DAYS - 1),
        slots=slots,
        as_needed_items=await _as_needed_items(conn, user_id, log_date),
        schedule_check_items=await _schedule_check_items(conn, user_id, today) if log_date == today else [],
        day_summary=await get_day_summary(conn, user_id, log_date),
        flower=Flower(bloomed=await DailyFlower.filter(user_id=user_id, log_date=log_date).using_db(conn).exists()),
    )


def _intake_item(log: IntakeLog) -> IntakeItem:
    item: PrescriptionItem = log.prescription_item
    condition: DoseCondition | None = log.dose_condition
    label = (
        format_condition_label(
            condition.condition_type, condition.meal, condition.offset_minutes, condition.interval_hours
        )
        if condition
        else format_condition_label(None, None, None)
    )
    return IntakeItem(
        intake_id=log.id,
        prescription_id=item.prescription_id,  # type: ignore[attr-defined]
        prescription_item_id=item.id,
        drug_name=display_drug_name(item),
        dose_text=log.dose_text,
        condition_label=label,
        status=log.status.value,
        taken_at=log.taken_at.astimezone(config.TIMEZONE) if log.taken_at else None,
    )


def _summary(item: PrescriptionItem, conditions: list[DoseCondition]) -> str:
    parts = [ConditionParts(c.condition_type, c.meal, c.offset_minutes, c.interval_hours) for c in conditions]
    return format_condition_summary(item.times_per_day, parts)


async def _as_needed_items(conn: BaseDBAsyncClient, user_id: int, log_date: date) -> list[AsNeededItem]:
    """그날이 복용 기간(시작일 ~ 종료일) 안인 필요시 약."""
    items = await (
        PrescriptionItem.filter(
            prescription__user_id=user_id,
            start_date__lte=log_date,
            conditions__condition_type=DoseConditionType.AS_NEEDED,
        )
        .distinct()
        .using_db(conn)
        .prefetch_related("drug", "conditions")
    )
    return [
        AsNeededItem(
            prescription_item_id=item.id,
            drug_name=display_drug_name(item),
            dose_text=item.dose_text,
            condition_summary=_summary(item, sorted(item.conditions, key=lambda c: c.slot_no)),
        )
        for item in sorted(items, key=lambda i: i.id)
        if item_end_date(item) >= log_date
    ]


def _check_reason(condition: DoseCondition) -> CheckReason:
    """회차 reason은 dose_reason()(5-0). 확인 필요 회차만 부르므로 값이 항상 있습니다."""
    return cast(CheckReason, dose_reason(condition))


def _needs_check(condition: DoseCondition) -> bool:
    """확인 필요 회차: 시간표가 needs_check이거나 시간표 행이 없음(5-0). 필요시 회차는 시간표가 없어서 뺍니다."""
    if condition.condition_type == DoseConditionType.AS_NEEDED:
        return False
    return dose_schedule_status(condition) == ScheduleStatus.NEEDS_CHECK


async def _schedule_check_items(conn: BaseDBAsyncClient, user_id: int, today: date) -> list[ScheduleCheckItem]:
    """오늘 복용 중(종료일 ≥ 오늘, 5-0)이면서 확인 필요 회차가 있는 약."""
    items = await (
        # 시간표 행이 없는 회차도 확인 필요라(5-0) 시간표 상태로 미리 거르지 않고 파이썬에서 거릅니다
        PrescriptionItem.filter(prescription__user_id=user_id)
        .using_db(conn)
        .prefetch_related("drug", "conditions__schedules")
    )
    result = []
    for item in sorted(items, key=lambda i: (i.prescription_id, i.id)):  # type: ignore[attr-defined]
        if item_end_date(item) < today:
            continue
        conditions = sorted(item.conditions, key=lambda c: c.slot_no)
        to_check = [c for c in conditions if _needs_check(c)]
        if not to_check:
            continue
        reasons = [_check_reason(c) for c in to_check]
        reason = cast(CheckReason, drug_reason(reasons))
        result.append(
            ScheduleCheckItem(
                prescription_id=item.prescription_id,  # type: ignore[attr-defined]
                prescription_item_id=item.id,
                drug_name=display_drug_name(item),
                dose_text=item.dose_text,
                condition_summary=_summary(item, conditions),
                reason=reason,
                conditions=[
                    CheckCondition(
                        condition_id=c.id,
                        dose_no=c.slot_no,
                        reason=r,
                        timing=c.condition_type.value if c.condition_type else None,
                        offset_min=c.offset_minutes,
                    )
                    for c, r in zip(to_check, reasons, strict=True)
                ]
                if reason == "meal_unknown"
                else None,
            )
        )
    return result


async def get_day_summary(conn: BaseDBAsyncClient, user_id: int, log_date: date) -> DaySummary:
    """그날 필요시 약을 뺀 복용 기록의 taken 수 / 전체 수. 꽃 판정과 GET /home week가 같은 기준을 씁니다."""
    logs = IntakeLog.filter(user_id=user_id, log_date=log_date, is_as_needed=False).using_db(conn)
    return DaySummary(
        log_date=log_date,
        done_count=await logs.filter(status=IntakeStatus.TAKEN).count(),
        total_count=await logs.count(),
    )


async def judge_flower(conn: BaseDBAsyncClient, user_id: int, log_date: date) -> FlowerJudged:
    """그날 복용 기록을 보고 daily_flowers를 피우거나 지웁니다(명세 4장, 담당: 재경).

    - 대상 기록(is_as_needed=False) 0건이거나 미복용이 있으면 행 삭제 후 bloomed=False.
    - 대상 기록이 1건 이상이고 모두 taken이면 행 생성(없을 때만) 후 bloomed=True.
    - 커밋하지 않습니다. 부른 API/서비스가 트랜잭션 안에서 함께 커밋합니다.
    """
    statuses = await (
        IntakeLog.filter(user_id=user_id, log_date=log_date, is_as_needed=False)
        .using_db(conn)
        .values_list("status", flat=True)
    )
    if not statuses or any(status != IntakeStatus.TAKEN for status in statuses):
        await DailyFlower.filter(user_id=user_id, log_date=log_date).using_db(conn).delete()
        return FlowerJudged(bloomed=False, just_bloomed=False)

    exists = await DailyFlower.filter(user_id=user_id, log_date=log_date).using_db(conn).exists()
    if not exists:
        await DailyFlower.create(user_id=user_id, log_date=log_date, using_db=conn)
    return FlowerJudged(bloomed=True, just_bloomed=not exists)
