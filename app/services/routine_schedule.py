"""생활 일과가 바뀔 때의 시간표 계산 (명세 4장 POST /users/me/daily-routines/preview, REQ-MED-011).

daily_routine_service(일과 읽기·쓰기)와 prescription_service(시간표 계산)를 같이 쓰므로 모듈을 나눴습니다
(두 모듈이 서로를 가져오면 순환 import).
"""

from dataclasses import dataclass
from datetime import date, datetime, time

from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.dtos.daily_routine import (
    DailyRoutinesPreviewResponse,
    DailyRoutinesPutRequest,
    DailyRoutinesSaved,
    RoutineChange,
    RoutinesIn,
)
from app.models.enums import DayType, DoseConditionType, ScheduleStatus
from app.models.prescriptions import DoseCondition, DoseSchedule, PrescriptionItem
from app.models.users import User
from app.services import daily_routine_service
from app.services.daily_routine import DEFAULT_ROUTINE, Routines
from app.services.daily_routine_service import DailyRoutineValidationError, routine_today, validated_routines
from app.services.intake_service import judge_flower
from app.services.prescription_query import display_drug_name, earliest_ongoing_start, item_end_date
from app.services.prescription_service import (
    SlotSchedule,
    calculate_schedule,
    condition_doses,
    rebuild_future_logs,
    sync_routine_conflict,
)


@dataclass(frozen=True)
class PlannedRow:
    """새 일과로 계산한 회차 하나의 시간표 행(일과 종류별)."""

    item: PrescriptionItem
    condition: DoseCondition
    day_type: DayType
    row: DoseSchedule | None  # 그 일과 종류의 지금 행. 없으면 새로 만들 행
    current: DoseSchedule | None  # 지금 그날 쓰는 행(row, 없으면 weekday 행)
    slot: SlotSchedule  # 새 계산
    adjusted_time: time | None  # 저장 뒤에도 남을 직접 조정 시각
    adjust_warning: str | None = None
    removed: bool = False  # 주말 일과를 지워서 없어질 weekend 행

    @property
    def after_use_time(self) -> time | None:
        """저장 뒤 '쓰는 시각' = adjusted_time ?? 새 계산. 확인 필요면 None."""
        if self.slot.calculated_time is None:
            return None
        return self.adjusted_time or self.slot.calculated_time

    @property
    def new_status(self) -> ScheduleStatus:
        return ScheduleStatus.NEEDS_CHECK if self.slot.reason else ScheduleStatus.OK

    @property
    def changed(self) -> bool:
        """계산된 시각이나 상태가 바뀌는지(명세: 조정값이 아니라 계산값을 비교)."""
        if self.current is None:
            return True
        return self.current.calculated_time != self.slot.calculated_time or self.current.status != self.new_status


async def active_items(conn: BaseDBAsyncClient | None, user_id: int, today: date) -> list[PrescriptionItem]:
    """오늘 복용 중(종료일 ≥ 오늘, 5-0)인 약. 시작 전인 약도 포함, 처방 → 약 id 순."""
    items = await (
        PrescriptionItem.filter(prescription__user_id=user_id, start_date__gte=earliest_ongoing_start(today))
        .using_db(conn)
        .prefetch_related("drug", "conditions__schedules")
    )
    return sorted(
        (i for i in items if item_end_date(i) >= today),
        key=lambda i: (i.prescription_id, i.id),  # type: ignore[attr-defined]
    )


def plan_rows(
    items: list[PrescriptionItem], routines: Routines, use_calculated: frozenset[int] = frozenset()
) -> list[PlannedRow]:
    """약마다 새 일과로 일과 종류별 시간표 행을 계산합니다. DB를 바꾸지 않습니다.

    - weekday 행은 늘, weekend 행은 주말 일과가 있을 때만. 새 weekend 행은 평일 행의 조정값을 이어받음(#294)
    - `use_calculated`에 있는 행은 조정값·경고를 지움. 새 weekend 행은 그 평일 행이 있으면 복사 안 함(#294)
    - 주말 일과를 지우면 weekend 행이 없어지고 주말에도 평일 시각을 씀 → 그 weekend 행을 평일 계산과 비교(removed)
    - 필요시 회차는 시간표가 없어서 뺌
    """

    def kept(row: DoseSchedule | None) -> tuple[time | None, str | None]:
        if row is None or row.id in use_calculated:
            return None, None
        return row.adjusted_time, row.adjust_warning

    planned: list[PlannedRow] = []
    for item in items:
        conditions = sorted(item.conditions, key=lambda c: c.slot_no)
        timed = [c for c in conditions if c.condition_type != DoseConditionType.AS_NEEDED]
        if not timed:
            continue
        doses = condition_doses(timed)
        weekday_slots = {s.dose_no: s for s in calculate_schedule(doses, routines.weekday or DEFAULT_ROUTINE)}
        weekend_slots = (
            {s.dose_no: s for s in calculate_schedule(doses, routines.weekend)} if routines.weekend else None
        )
        for day_type in (DayType.WEEKDAY, DayType.WEEKEND):
            for condition in timed:
                rows = {s.day_type: s for s in condition.schedules}
                weekday_row = rows.get(DayType.WEEKDAY)
                row = rows.get(day_type)
                if day_type == DayType.WEEKDAY:
                    slot = weekday_slots[condition.slot_no]
                    planned.append(PlannedRow(item, condition, day_type, row, row, slot, *kept(row)))
                elif weekend_slots is not None:
                    slot = weekend_slots[condition.slot_no]
                    source = row if row is not None else weekday_row  # 새 행이면 평일 행의 조정값
                    planned.append(PlannedRow(item, condition, day_type, row, row or weekday_row, slot, *kept(source)))
                elif row is not None:
                    slot = weekday_slots[condition.slot_no]
                    planned.append(
                        PlannedRow(item, condition, day_type, row, row, slot, *kept(weekday_row), removed=True)
                    )
    return planned


_MEAL_FIELDS = {"breakfast": "breakfast_time", "lunch": "lunch_time", "dinner": "dinner_time"}


def find_conflicts(planned: list[PlannedRow]) -> dict[str, str]:
    """새 일과로 한 약의 두 회차가 같은 '쓰는 시각'이 되면(복용 기록이 겹침) 칸별 사유. 일과 종류마다 따로 봅니다.

    칸은 뒤 회차가 기대는 일과 칸(끼니면 그 끼니, 취침 전이면 취침, 그 밖에는 그 일과 전체)입니다.
    """
    errors: dict[str, str] = {}
    seen: dict[tuple[int, DayType, time], PlannedRow] = {}
    for p in planned:
        at = p.after_use_time
        if p.removed or at is None:
            continue
        key = (p.item.id, p.day_type, at)
        if key not in seen:
            seen[key] = p
            continue
        condition = p.condition
        if condition.meal is not None:
            field = f"routines.{p.day_type.value}.{_MEAL_FIELDS[condition.meal.value]}"
        elif condition.condition_type == DoseConditionType.BEDTIME:
            field = f"routines.{p.day_type.value}.sleep_time"
        else:
            field = f"routines.{p.day_type.value}"
        errors.setdefault(field, f"이 시각이면 {display_drug_name(p.item)} 복용 시각이 겹쳐요")
    return errors


def _hh_mm(at: time | None) -> str | None:
    return at.strftime("%H:%M") if at else None


def _use_time(row: DoseSchedule | None) -> time | None:
    """그 행의 '쓰는 시각' = adjusted_time ?? calculated_time. 확인 필요면 None(명세 4-10)."""
    if row is None or row.status != ScheduleStatus.OK:
        return None
    return row.adjusted_time or row.calculated_time


def _to_change(planned: PlannedRow) -> RoutineChange:
    condition = planned.condition
    return RoutineChange(
        schedule_id=planned.row.id if planned.row else None,
        prescription_item_id=planned.item.id,
        drug_name=display_drug_name(planned.item),
        dose_no=condition.slot_no,
        day_type=planned.day_type.value,  # type: ignore[arg-type]
        timing=condition.condition_type.value if condition.condition_type else None,
        meal=condition.meal.value if condition.meal else None,
        offset_min=condition.offset_minutes,
        before_time=_hh_mm(_use_time(planned.current)),
        after_time=_hh_mm(planned.slot.calculated_time),
        after_status=planned.new_status.value,  # type: ignore[arg-type]
        reason=planned.slot.reason,
        adjusted_time=_hh_mm(planned.adjusted_time),
    )


async def preview_daily_routines(
    conn: BaseDBAsyncClient | None, user_id: int, routines_in: RoutinesIn, *, now: datetime | None = None
) -> DailyRoutinesPreviewResponse:
    """POST /users/me/daily-routines/preview. 바뀌는 회차만 돌려주고 DB는 바꾸지 않습니다.

    순서가 틀리면 PUT과 같이 DailyRoutineValidationError. '복용 중'은 지금 일과 기준 오늘(routine_today())로 정합니다.
    """
    routines = validated_routines(routines_in)
    today = await routine_today(conn, user_id, now or datetime.now(tz=config.TIMEZONE))
    items = await active_items(conn, user_id, today)
    planned = plan_rows(items, routines)
    errors = find_conflicts(planned)
    if errors:
        raise DailyRoutineValidationError(errors)
    return DailyRoutinesPreviewResponse(changes=[_to_change(p) for p in planned if p.changed])


async def save_daily_routines(
    conn: BaseDBAsyncClient, user_id: int, body: DailyRoutinesPutRequest, *, now: datetime | None = None
) -> DailyRoutinesSaved:
    """PUT /users/me/daily-routines (명세 4장 처리 순서). 커밋은 부른 API가 합니다.

    1. 회원 → 복용 중인 약(id 순) 잠금(다른 시간표 함수와 같은 순서: 회원 → 약 → 기록)
    2. 순서 검사·같은 시각 검사. 틀리면 DailyRoutineValidationError, 아무것도 저장하지 않음
    3. daily_routines 저장, 약마다 일과 종류별 dose_schedules 다시 계산(use_calculated 반영, 주말 행 복사·삭제)
    4. '쓰는 시각'이 바뀐 약은 지금 이후 pending을 지우고 다시 만듦(rebuild_future_logs)
    5. 기록이 바뀌었으면 오늘 꽃 다시 판정

    '복용 중'과 오늘은 바꾸기 전 일과 기준입니다. 경고 다시 판정·진료 준비 질문은 아직 하지 않습니다.
    """
    now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
    await User.filter(id=user_id).using_db(conn).select_for_update().get()
    routines = validated_routines(body.routines)
    today = await routine_today(conn, user_id, now_kst)
    item_ids = [i.id for i in await active_items(conn, user_id, today)]
    if item_ids:
        await PrescriptionItem.filter(id__in=item_ids).using_db(conn).order_by("id").select_for_update()
    items = await active_items(conn, user_id, today)  # 잠근 뒤 다시 읽음

    planned = plan_rows(items, routines, frozenset(body.use_calculated))
    errors = find_conflicts(planned)
    if errors:
        raise DailyRoutineValidationError(errors)

    await daily_routine_service.save_routine_rows(conn, user_id, routines)
    changed_items: set[int] = set()
    for p in planned:
        if p.changed or _use_time(p.current) != p.after_use_time or p.removed:
            changed_items.add(p.item.id)
        await _apply(conn, p)

    for item in items:
        mine = [p for p in planned if p.item.id == item.id and not p.removed]
        skipped = frozenset((p.day_type, p.condition.id) for p in mine if p.slot.reason == "meal_skipped")
        if item.id in changed_items:
            await rebuild_future_logs(conn, user_id, item, _use_times(mine), routines, now_kst, skipped)
        if mine:  # 필요시 약은 시간표가 없어 질문도 없음
            await sync_routine_conflict(conn, user_id, item, has_skipped=bool(skipped))
    if changed_items:
        await judge_flower(conn, user_id, now_kst.date())

    saved = await daily_routine_service.get_daily_routines(conn, user_id)
    return DailyRoutinesSaved(**saved.model_dump(), changed_count=sum(p.changed for p in planned))


async def _apply(conn: BaseDBAsyncClient, p: PlannedRow) -> None:
    if p.removed:
        await DoseSchedule.filter(id=p.row.id).using_db(conn).delete()  # type: ignore[union-attr]
        return
    values = {
        "calculated_time": p.slot.calculated_time,
        "status": p.new_status,
        "adjusted_time": p.adjusted_time,
        "adjust_warning": p.adjust_warning,
    }
    if p.row is None:
        await DoseSchedule.create(dose_condition_id=p.condition.id, day_type=p.day_type, using_db=conn, **values)
    else:
        await DoseSchedule.filter(id=p.row.id).using_db(conn).update(**values)


def _use_times(mine: list[PlannedRow]) -> dict[DayType, dict[int, time | None]]:
    """한 약의 저장 뒤 일과 종류별 '쓰는 시각'(rebuild_future_logs 입력). 없어질 weekend 행은 빼고 넘기세요."""
    result: dict[DayType, dict[int, time | None]] = {DayType.WEEKDAY: {}}
    for p in mine:
        result.setdefault(p.day_type, {})[p.condition.id] = p.after_use_time
    return result
