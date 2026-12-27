"""하루치 복용 기록 (명세 4장 GET /intakes?date=). 담당: 민정

- get_daily_intakes(): GET /intakes와 GET /home?date=(5장, 설아)가 같이 부름
- get_day_summary(): 그날 먹은 수 / 전체 수(필요시 약 제외). PATCH /intakes, GET /home의 week도 같은 기준
- update_intake(): PATCH /intakes/{intake_id} 체크·취소 + 꽃 판정(judge_flower(), 재경님)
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
    IntakeUpdated,
    ScheduleCheckItem,
)
from app.models.enums import DayType, DoseConditionType, IntakeStatus, ScheduleStatus
from app.models.garden import DailyFlower
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, PrescriptionItem
from app.models.users import User
from app.services import garden_service, point_service
from app.services.daily_routine import RoutineDay, dose_datetime, routine_day, routine_of_day
from app.services.daily_routine_service import load_routines, routine_today
from app.services.prescription_query import (
    ConditionParts,
    display_drug_name,
    dose_reason,
    dose_schedule_status,
    drug_reason,
    earliest_ongoing_start,
    format_condition_label,
    format_condition_summary,
    item_end_date,
    schedule_for,
)

VIEW_DAYS = 7  # 조회: 오늘−6일 ~ 오늘 (이번 주 일~토 요일 미니 약통의 지난 날짜가 모두 들어감)
EDIT_DAYS = 4  # 수정: 오늘−3일 ~ 오늘

CheckReason = Literal["meal_unknown", "timing_unknown", "meal_skipped"]


class IntakeNotFoundError(Exception):
    """없는 기록·다른 회원의 기록. API가 NOT_FOUND(404)로 바꿉니다."""


class IntakeEditExpiredError(Exception):
    """수정 기간(오늘−3일 ~ 오늘)보다 이전 기록. API가 INTAKE_EDIT_EXPIRED(422)로 바꿉니다."""


class IntakeFutureDateError(Exception):
    """내일 이후 기록. API가 INTAKE_FUTURE_DATE(422)로 바꿉니다."""


class IntakeDateOutOfRangeError(Exception):
    """조회 범위(오늘−6일 ~ 오늘) 밖 날짜. API가 VALIDATION_ERROR(422)로 바꿉니다."""

    def __init__(self, log_date: date) -> None:
        super().__init__(f"log_date {log_date} out of range")
        self.log_date = log_date


async def get_daily_intakes(
    conn: BaseDBAsyncClient,
    user_id: int,
    log_date: date | None,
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
    오늘은 회원 일과의 날짜 경계로 정합니다(routine_today(), 명세 4-10). log_date가 None이면 오늘.
    now를 넣으면 그 시각(KST) 기준으로 오늘을 정합니다(테스트용).
    """
    routines = await load_routines(conn, user_id)
    today = routine_day(routines, now or datetime.now(tz=config.TIMEZONE))
    log_date = log_date or today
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
        .prefetch_related("prescription_item__drug", "dose_condition__schedules")
    )
    day_type = routine_of_day(routines, log_date).day_type  # 시각 수정 칸이 가리킬 시간표 행 종류(4-10)
    # 실제 복용 일시 순: 같은 하루의 00:10 회차는 그날 마지막 칸(명세 4-10)
    logs.sort(key=lambda log: (dose_datetime(routines, log_date, log.scheduled_time), log.prescription_item_id, log.id))  # type: ignore[attr-defined]
    slots = [
        IntakeSlot(scheduled_time=at.strftime("%H:%M"), items=[_intake_item(log, day_type) for log in group])
        for at, group in groupby(logs, key=lambda log: log.scheduled_time)
    ]

    return DailyIntakes(
        log_date=log_date,
        is_editable=log_date >= today - timedelta(days=EDIT_DAYS - 1),
        uses_default_routine=routines.uses_default,
        slots=slots,
        as_needed_items=await _as_needed_items(conn, user_id, log_date),
        schedule_check_items=await _schedule_check_items(conn, user_id, today) if log_date == today else [],
        day_summary=await get_day_summary(conn, user_id, log_date),
        flower=Flower(bloomed=await DailyFlower.filter(user_id=user_id, log_date=log_date).using_db(conn).exists()),
    )


def _intake_item(log: IntakeLog, day_type: DayType) -> IntakeItem:
    item: PrescriptionItem = log.prescription_item
    condition: DoseCondition | None = log.dose_condition
    # 그날 일과 종류의 시간표 행 (명세 4-10 '기존 API에 더하는 칸', REQ-MED-010). 회차가 지워진 기록은 행이 없음
    schedule = schedule_for(condition, day_type) if condition else None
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
        schedule_id=schedule.id if schedule else None,
        is_adjusted=bool(schedule and schedule.adjusted_time),
    )


def _summary(item: PrescriptionItem, conditions: list[DoseCondition]) -> str:
    parts = [ConditionParts(c.condition_type, c.meal, c.offset_minutes, c.interval_hours) for c in conditions]
    return format_condition_summary(item.times_per_day, parts)


async def _as_needed_items(conn: BaseDBAsyncClient, user_id: int, log_date: date) -> list[AsNeededItem]:
    """그날이 복용 기간(시작일 ~ 종료일) 안인 필요시 약."""
    items = await (
        PrescriptionItem.filter(
            prescription__user_id=user_id,
            start_date__gte=earliest_ongoing_start(log_date),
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


def _check_reason(condition: DoseCondition, today: RoutineDay) -> CheckReason:
    """회차 reason은 dose_reason()(5-0). 확인 필요 회차만 부르므로 값이 항상 있습니다. 끼니를 안 먹는 날이면 meal_skipped(4-10)."""
    return cast(CheckReason, dose_reason(condition, today))


def _needs_check(condition: DoseCondition, today: RoutineDay) -> bool:
    """확인 필요 회차: 오늘 시간표 행이 needs_check이거나 시간표 행이 없음(5-0). 필요시 회차는 시간표가 없어서 뺍니다."""
    if condition.condition_type == DoseConditionType.AS_NEEDED:
        return False
    return dose_schedule_status(condition, today.day_type) == ScheduleStatus.NEEDS_CHECK


async def _schedule_check_items(conn: BaseDBAsyncClient, user_id: int, today: date) -> list[ScheduleCheckItem]:
    """오늘 복용 중(종료일 ≥ 오늘, 5-0)이면서 확인 필요 회차가 있는 약. 회원의 오늘 일과·시간표 행 기준(4-10)."""
    routine = routine_of_day(await load_routines(conn, user_id), today)
    items = await (
        # 시간표 행이 없는 회차도 확인 필요라(5-0) 시간표 상태로 미리 거르지 않고 파이썬에서 거릅니다
        PrescriptionItem.filter(prescription__user_id=user_id, start_date__gte=earliest_ongoing_start(today))
        .using_db(conn)
        .prefetch_related("drug", "conditions__schedules")
    )
    result = []
    for item in sorted(items, key=lambda i: (i.prescription_id, i.id)):  # type: ignore[attr-defined]
        if item_end_date(item) < today:
            continue
        conditions = sorted(item.conditions, key=lambda c: c.slot_no)
        to_check = [c for c in conditions if _needs_check(c, routine)]
        if not to_check:
            continue
        reasons = [_check_reason(c, routine) for c in to_check]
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
                if reason in ("meal_unknown", "meal_skipped")  # 회차마다 끼니 버튼·안내를 나눠 보여 줌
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


async def judge_flower(conn: BaseDBAsyncClient, user_id: int, log_date: date, *, today: date) -> FlowerJudged:
    """그날 복용 기록을 보고 daily_flowers를 피우거나 지웁니다(명세 4장, 담당: 재경).

    - 대상 기록(is_as_needed=False) 0건이거나 미복용이 있으면 행 삭제 후 bloomed=False.
    - 대상 기록이 1건 이상이고 모두 taken이면 행 생성(없을 때만) 후 bloomed=True.
    - 꽃 포인트(명세 7-H): 새로 필 때 '다음에 키울 꽃'을 적고 오늘(`today`) 꽃이면 5P, 질 때 받은 만큼 뺌.
      `today`는 부르는 쪽의 오늘(회원 일과 기준, 4-10)이고 함수 안에서 시계를 읽지 않습니다.
    - 최장 연속 기록(MED-018): 판정할 때마다 garden_profiles.longest_streak을 재계산합니다.
    - 커밋하지 않습니다. 부른 API/서비스가 트랜잭션 안에서 함께 커밋합니다.
    - 부르는 쪽이 회원 행을 잠근 뒤 부릅니다.
    """
    statuses = await (
        IntakeLog.filter(user_id=user_id, log_date=log_date, is_as_needed=False)
        .using_db(conn)
        .values_list("status", flat=True)
    )
    flower = await DailyFlower.filter(user_id=user_id, log_date=log_date).using_db(conn).first()
    if not statuses or any(status != IntakeStatus.TAKEN for status in statuses):
        if flower is not None:
            await point_service.flower_wilted(conn, user_id, flower)
            await flower.delete(using_db=conn)
        await garden_service.update_longest_streak(conn, user_id, today=today)
        return FlowerJudged(bloomed=False, just_bloomed=False)

    if flower is not None:
        await garden_service.update_longest_streak(conn, user_id, today=today)
        return FlowerJudged(bloomed=True, just_bloomed=False)
    flower = await DailyFlower.create(
        user_id=user_id,
        log_date=log_date,
        flower_type_id=await point_service.next_flower_type_id(conn, user_id),
        using_db=conn,
    )
    await point_service.flower_bloomed(conn, user_id, flower, today=today)
    await garden_service.update_longest_streak(conn, user_id, today=today)
    return FlowerJudged(bloomed=True, just_bloomed=True)


async def update_intake(
    conn: BaseDBAsyncClient,
    user_id: int,
    intake_id: int,
    new_status: Literal["taken", "pending"],
    *,
    now: datetime | None = None,
) -> IntakeUpdated:
    """복용 기록 하나를 체크(taken)하거나 취소하고, 그날 꽃을 다시 판정합니다(명세 4장 PATCH /intakes).

    1. 회원 행 잠금: 마지막 두 칸을 동시에 체크해도 꽃 판정이 서로의 taken을 보게 함(#172 리뷰)
    2. 내 기록인지(아니면 IntakeNotFoundError), 수정 가능한 날짜인지(오늘−3일 ~ 오늘) 확인
    3. taken이면 taken_at = 지금. 취소면 오늘은 pending, 지난 날짜는 하루가 끝났으므로 missed, taken_at = None.
       지금과 같은 상태면 바꾸지 않음(두 번 눌러도 안전)
    4. judge_flower()(재경님)로 꽃 판정, get_day_summary()로 그날 집계

    커밋하지 않습니다. 부른 API가 in_transaction()으로 커밋합니다.
    now를 넣으면 그 시각(KST) 기준으로 오늘을 정합니다(테스트용).
    """
    now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
    today = await routine_today(conn, user_id, now_kst)  # 회원 일과의 날짜 경계 기준(명세 4-10)

    # 1. 같은 회원의 체크를 한 줄로 세움. 잠그지 않으면 동시에 온 두 요청이 서로를 pending으로 보고 꽃을 안 피움
    await User.filter(id=user_id).using_db(conn).select_for_update().get()

    # 2. 다른 회원의 기록은 있는지조차 알리지 않으려고 404(AGENTS.md 5장)
    log = await IntakeLog.filter(id=intake_id, user_id=user_id).using_db(conn).first()
    if log is None:
        raise IntakeNotFoundError
    if log.log_date > today:
        raise IntakeFutureDateError
    if log.log_date < today - timedelta(days=EDIT_DAYS - 1):
        raise IntakeEditExpiredError

    # 3. 상태 바꾸기
    if new_status == "taken":
        target = IntakeStatus.TAKEN
    else:
        target = IntakeStatus.PENDING if log.log_date == today else IntakeStatus.MISSED
    if log.status != target:  # 같은 상태면 그대로(먹은 시각도 처음 체크한 시각 유지)
        log.status = target
        log.taken_at = now_kst if target == IntakeStatus.TAKEN else None
        await log.save(using_db=conn, update_fields=["status", "taken_at"])

    # 4. 꽃 판정·집계 (둘 다 필요시 약 제외)
    flower = await judge_flower(conn, user_id, log.log_date, today=today)
    return IntakeUpdated(
        intake_id=log.id,
        status=log.status.value,
        taken_at=log.taken_at.astimezone(config.TIMEZONE) if log.taken_at else None,
        day_summary=await get_day_summary(conn, user_id, log.log_date),
        flower=flower,
    )
