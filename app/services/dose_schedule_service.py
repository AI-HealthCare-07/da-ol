"""복용 시각 직접 조정 (명세 4-10 PATCH /dose-schedules/{schedule_id}, REQ-MED-010). 명세·구현: 민정

계산된 시각(회차 하나 × 일과 종류 하나)을 회원이 바꿉니다. 처방 조건을 벗어나면 경고를 남기지만 저장은 합니다.
지금 이후 `pending` 기록만 새 시각으로 다시 만들고, 커밋은 이 함수가 합니다.
`recalculate_schedule()`은 부르지 않습니다(조건·일과가 바뀌지 않아 시간표 계산과 routine_conflict 질문은 그대로 둠).
"""

from datetime import date, datetime, time

from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.transactions import in_transaction

from app.core import config
from app.dtos.dose_schedule import DoseScheduleAdjusted
from app.models.enums import DayType, DoseConditionType, IntakeStatus, QuestionReason, ScheduleStatus
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, PrescriptionItem
from app.models.users import User
from app.services.daily_routine import (
    DEFAULT_ROUTINE,
    Routine,
    RoutineDay,
    Routines,
    adjust_warning,
    is_weekend,
    routine_day,
)
from app.services.daily_routine_service import load_routines
from app.services.intake_service import judge_flower
from app.services.prescription_query import display_drug_name, dose_reason, item_end_date, schedule_for
from app.services.prescription_service import rebuild_future_logs
from app.services.visit_question_service import add_auto_question, resolve_questions_for_item

SAME_TIME_MESSAGE = "다른 회차와 같은 시각이에요"
NEEDS_CHECK_MESSAGE = "복용 조건을 먼저 골라 주세요"
ENDED_MESSAGE = "복용이 끝난 약이에요"


class DoseScheduleNotFoundError(Exception):
    """없는 시간표·다른 회원의 시간표(둘 다 404)."""


class DoseScheduleValidationError(Exception):
    """칸별 사유(422 fields)."""

    def __init__(self, fields: dict[str, str]) -> None:
        super().__init__("dose schedule validation failed")
        self.fields = fields


async def adjust_dose_schedule(
    user_id: int, schedule_id: int, adjusted: time | None, *, now: datetime | None = None
) -> DoseScheduleAdjusted:
    now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
    async with in_transaction() as conn:
        return await _adjust(conn, user_id, schedule_id, adjusted, now_kst)


async def _adjust(
    conn: BaseDBAsyncClient, user_id: int, schedule_id: int, adjusted: time | None, now_kst: datetime
) -> DoseScheduleAdjusted:
    found = (
        await DoseSchedule.filter(id=schedule_id, dose_condition__prescription_item__prescription__user_id=user_id)
        .using_db(conn)
        .values_list("dose_condition__prescription_item_id", flat=True)
    )
    if not found:
        raise DoseScheduleNotFoundError
    # recalculate_schedule()·PATCH /intakes와 같은 순서(회원 → 약 → 기록)로 잠가야 교착이 안 남
    await User.filter(id=user_id).using_db(conn).select_for_update().get()
    item = await PrescriptionItem.filter(id=found[0]).using_db(conn).select_for_update().get()
    await item.fetch_related("drug", using_db=conn)
    routines = await load_routines(conn, user_id)
    if item_end_date(item) < routine_day(routines, now_kst):
        raise DoseScheduleValidationError({"adjusted_time": ENDED_MESSAGE})

    timed = await _timed_conditions(conn, item.id)
    row = next(s for c in timed for s in c.schedules if s.id == schedule_id)
    condition = next(c for c in timed if c.id == row.dose_condition_id)  # type: ignore[attr-defined]
    if row.status == ScheduleStatus.NEEDS_CHECK or row.calculated_time is None:
        raise DoseScheduleValidationError({"adjusted_time": NEEDS_CHECK_MESSAGE})

    # 같은 약·같은 일과 종류의 다른 회차 '쓰는 시각'(slot_no 순). 같은 시각이면 복용 기록이 겹쳐 422
    others = [(c.slot_no, _use_time(schedule_for(c, row.day_type))) for c in timed if c.id != condition.id]
    new_time = adjusted or row.calculated_time
    if new_time in {at for _, at in others}:
        raise DoseScheduleValidationError({"adjusted_time": SAME_TIME_MESSAGE})
    warning = None
    if adjusted is not None:
        before = [at for slot, at in others if slot < condition.slot_no and at is not None]
        after = [at for slot, at in others if slot > condition.slot_no and at is not None]
        warning = adjust_warning(
            _routine_of(routines, row.day_type), condition.condition_type,
            condition.meal.value if condition.meal else None, adjusted,
            prev_at=before[-1] if before else None, next_at=after[0] if after else None,
        )  # fmt: skip

    applies_to = _applies_to(routines, row.day_type)
    await DoseSchedule.filter(id=row.id).using_db(conn).update(adjusted_time=adjusted, adjust_warning=warning)

    timed = await _timed_conditions(conn, item.id)  # 바꾼 값으로 다시 읽음
    use_times, skipped = _use_times(timed, routines)
    await rebuild_future_logs(conn, user_id, item, use_times, routines, now_kst, skipped)
    # 미리 예측하지 않고 다시 만든 기록에서 읽음(오늘 칸을 못 옮긴 경우·마지막 날·시작 전도 기록과 같게, #310 설아 리뷰 2)
    applies_from = await _applies_from(conn, condition.id, applies_to, new_time, routines, now_kst)
    today = routine_day(routines, now_kst)  # 오늘 = 회원 일과 기준(4-10)
    await judge_flower(conn, user_id, today, today=today)
    await _sync_time_adjusted(conn, user_id, item, warning, adjusted, timed)

    return DoseScheduleAdjusted(
        schedule_id=row.id,
        prescription_item_id=item.id,
        dose_no=condition.slot_no,
        day_type=row.day_type.value,  # type: ignore[arg-type]
        applies_to=[d.value for d in applies_to],  # type: ignore[misc]
        adjusted_time=_hh_mm(adjusted),
        dose_time=new_time.strftime("%H:%M"),
        warning=warning,  # type: ignore[arg-type]
        applies_from=applies_from,
        visit_question_added=warning is not None,
    )


async def _timed_conditions(conn: BaseDBAsyncClient, item_id: int) -> list[DoseCondition]:
    """한 약의 시간표가 있는 회차(필요시 제외, slot_no 순)와 그 시간표 행."""
    conditions = await (
        DoseCondition.filter(prescription_item_id=item_id)
        .using_db(conn)
        .order_by("slot_no")
        .prefetch_related("schedules")
    )
    return [c for c in conditions if c.condition_type != DoseConditionType.AS_NEEDED]


def _use_time(row: DoseSchedule | None) -> time | None:
    """'쓰는 시각' = adjusted_time ?? calculated_time. 확인 필요 행·행 없음은 None(명세 4-10)."""
    if row is None or row.status != ScheduleStatus.OK or row.calculated_time is None:
        return None
    return row.adjusted_time or row.calculated_time


def _routine_of(routines: Routines, day_type: DayType) -> Routine:
    if day_type == DayType.WEEKEND and routines.weekend is not None:
        return routines.weekend
    return routines.weekday or DEFAULT_ROUTINE


def _applies_to(routines: Routines, day_type: DayType) -> list[DayType]:
    """이 행이 쓰이는 일과 종류. 주말 일과가 없으면 weekday 행이 주말에도 쓰임(4-10 '시간표 행')."""
    if day_type == DayType.WEEKDAY and routines.weekend is None:
        return [DayType.WEEKDAY, DayType.WEEKEND]
    return [day_type]


async def _applies_from(
    conn: BaseDBAsyncClient,
    condition_id: int,
    applies_to: list[DayType],
    new_time: time,
    routines: Routines,
    now_kst: datetime,
) -> date | None:
    """새 시각으로 다시 만든 기록 중 가장 이른 log_date(이 행이 쓰이는 날만). 남은 기록이 없으면 None.

    오늘 칸을 옮겼으면 오늘, 옛 시각이 지났거나 오늘 남은 다른 칸과 겹쳐 못 옮겼으면 내일, 시작 전 처방이면 첫 기록 날.
    마지막 날 옛 시각이 지난 뒤면 새 시각이 쓰이는 날이 없어 None입니다.
    """
    days: list[date] = await (  # type: ignore[assignment]  # values_list(flat=True)는 날짜 목록
        IntakeLog.filter(
            dose_condition_id=condition_id,
            log_date__gte=routine_day(routines, now_kst),
            scheduled_time=new_time,
            status=IntakeStatus.PENDING,
        )
        .using_db(conn)
        .order_by("log_date")
        .values_list("log_date", flat=True)
    )
    return next(
        (d for d in days if (DayType.WEEKEND if is_weekend(d) else DayType.WEEKDAY) in applies_to),
        None,
    )


def _use_times(
    timed: list[DoseCondition], routines: Routines
) -> tuple[dict[DayType, dict[int, time | None]], frozenset[tuple[DayType, int]]]:
    """rebuild_future_logs() 입력: 일과 종류별 '쓰는 시각'과 끼니를 먹지 않는 회차(meal_skipped, 그 회차만 기록 없음)."""
    day_types = [DayType.WEEKDAY] + ([DayType.WEEKEND] if routines.weekend is not None else [])
    use_times: dict[DayType, dict[int, time | None]] = {}
    skipped: set[tuple[DayType, int]] = set()
    for day_type in day_types:
        today = RoutineDay(day_type, _routine_of(routines, day_type))
        use_times[day_type] = {c.id: _use_time(schedule_for(c, day_type)) for c in timed}
        skipped |= {(day_type, c.id) for c in timed if dose_reason(c, today) == "meal_skipped"}
    return use_times, frozenset(skipped)


async def _sync_time_adjusted(
    conn: BaseDBAsyncClient,
    user_id: int,
    item: PrescriptionItem,
    warning: str | None,
    adjusted: time | None,
    timed: list[DoseCondition],
) -> None:
    """경고가 있으면 time_adjusted 질문(약국), 그 약 모든 회차에 경고가 없으면 '해결됨'(명세 4-10, 질문 함수는 7-E 재경)."""
    if warning is not None:
        await add_auto_question(
            conn, user_id=user_id, reason=QuestionReason.TIME_ADJUSTED,
            prescription_id=item.prescription_id,  # type: ignore[attr-defined]
            prescription_item_id=item.id, drug_name=display_drug_name(item), context_detail=_hh_mm(adjusted),
        )  # fmt: skip
    elif not any(s.adjust_warning for c in timed for s in c.schedules):
        await resolve_questions_for_item(
            conn, user_id=user_id, prescription_item_id=item.id, reasons=[QuestionReason.TIME_ADJUSTED]
        )


def _hh_mm(at: time | None) -> str | None:
    return at.strftime("%H:%M") if at else None
