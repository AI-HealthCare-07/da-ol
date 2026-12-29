"""생활 일과가 바뀔 때의 시간표 계산 (명세 4장 POST /users/me/daily-routines/preview, REQ-MED-011).

daily_routine_service(일과 읽기·쓰기)와 prescription_service(시간표 계산)를 같이 쓰므로 모듈을 나눴습니다
(두 모듈이 서로를 가져오면 순환 import).
"""

from dataclasses import dataclass, replace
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
from app.models.enums import DayType, DoseConditionType, QuestionReason, ScheduleStatus
from app.models.prescriptions import DoseCondition, DoseSchedule, PrescriptionItem
from app.models.users import User
from app.services import daily_routine_service
from app.services.daily_routine import DEFAULT_ROUTINE, Routine, Routines, adjust_warning, routine_day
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
from app.services.visit_question_service import add_auto_question, resolve_questions_for_item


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
    def before_warning(self) -> str | None:
        """바꾸기 전 그날 쓰던 행의 경고(새 weekend 행이면 복사해 온 평일 행의 경고)."""
        return self.current.adjust_warning if self.current else None

    @property
    def newly_skipped(self) -> bool:
        """새 일과로 끼니를 먹지 않게 된 회차(전에는 시각이 있었음). 끼니가 정해진 회차의 needs_check는 meal_skipped뿐."""
        was_skipped = self.current is not None and self.current.status == ScheduleStatus.NEEDS_CHECK
        return self.slot.reason == "meal_skipped" and not was_skipped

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
    - 남긴 조정값은 그 일과 종류의 새 끼니 시각·앞뒤 회차로 경고를 다시 판정(명세 4장 처리 순서 4)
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
    return _judge_warnings(planned, routines)


def _judge_warnings(planned: list[PlannedRow], routines: Routines) -> list[PlannedRow]:
    """남긴 조정값마다 `adjust_warning()`으로 경고를 다시 정합니다. 조정이 없거나 확인 필요 회차면 경고 없음."""
    day_routines: dict[DayType, Routine] = {DayType.WEEKDAY: routines.weekday or DEFAULT_ROUTINE}
    if routines.weekend:
        day_routines[DayType.WEEKEND] = routines.weekend
    judged: list[PlannedRow] = []
    for p in planned:
        if p.removed:
            judged.append(p)
            continue
        warning = None
        if p.adjusted_time is not None and p.after_use_time is not None:
            same_day = [q for q in planned if q.item.id == p.item.id and q.day_type == p.day_type and not q.removed]
            before = [q.after_use_time for q in same_day if q.condition.slot_no < p.condition.slot_no]
            after = [q.after_use_time for q in same_day if q.condition.slot_no > p.condition.slot_no]
            warning = adjust_warning(
                day_routines[p.day_type], p.condition.condition_type,
                p.condition.meal.value if p.condition.meal else None, p.adjusted_time,
                prev_at=next((at for at in reversed(before) if at is not None), None),
                next_at=next((at for at in after if at is not None), None),
            )  # fmt: skip
        judged.append(replace(p, adjust_warning=warning))
    return judged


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
        use_calculated_id=_use_calculated_id(planned),
    )


def _use_calculated_id(planned: PlannedRow) -> int | None:
    """새 계산을 고를 때 use_calculated에 넣을 id(plan_rows()의 kept()가 보는 행).

    새 weekend 행과 지워질 weekend 행은 평일 행의 조정값을 따르므로 같은 회차 평일 행 id입니다.
    """
    if planned.day_type == DayType.WEEKEND and (planned.row is None or planned.removed):
        weekday = next((s for s in planned.condition.schedules if s.day_type == DayType.WEEKDAY), None)
        return weekday.id if weekday else None
    return planned.row.id if planned.row else None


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
    6. 끼니를 먹지 않는 회차가 있으면 routine_conflict, 조정 경고가 새로 생기면 time_adjusted 질문(풀리면 해결됨)

    '복용 중'과 오늘은 바꾸기 전 일과 기준입니다.
    """
    now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
    await User.filter(id=user_id).using_db(conn).select_for_update().get()
    routines = validated_routines(body.routines)
    before = await daily_routine_service.load_routines(conn, user_id)  # 바꾸기 전 일과: '오늘'·'지금 이후' 기준
    today = routine_day(before, now_kst)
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
            await rebuild_future_logs(conn, user_id, item, _use_times(mine), routines, now_kst, skipped, before)
        if mine:  # 필요시 약은 시간표가 없어 질문도 없음
            await sync_routine_conflict(
                conn, user_id, item, has_skipped=bool(skipped), newly_skipped=any(p.newly_skipped for p in mine)
            )
            await _sync_time_adjusted(conn, user_id, item, mine)
    if changed_items:
        await judge_flower(conn, user_id, today, today=today)  # 바꾸기 전 일과 기준 오늘(홈과 같은 날)

    saved = await daily_routine_service.get_daily_routines(conn, user_id)
    return DailyRoutinesSaved(**saved.model_dump(), changed_count=sum(p.changed for p in planned))


async def _sync_time_adjusted(
    conn: BaseDBAsyncClient, user_id: int, item: PrescriptionItem, mine: list[PlannedRow]
) -> None:
    """조정 경고가 새로 생긴 약은 time_adjusted 질문, 그 약 모든 회차에서 경고가 없어지면 '해결됨'(명세 4장 7).

    이미 경고가 있던 회차는 새로 생긴 경고가 아니라서 질문을 다시 만들지 않습니다. 질문 함수는 7-E(재경).
    """
    new = [p for p in mine if p.adjust_warning and p.before_warning is None]
    if new:
        await add_auto_question(
            conn, user_id=user_id, reason=QuestionReason.TIME_ADJUSTED,
            prescription_id=item.prescription_id,  # type: ignore[attr-defined]
            prescription_item_id=item.id, drug_name=display_drug_name(item),
            context_detail=_hh_mm(new[0].adjusted_time),
        )  # fmt: skip
    elif not any(p.adjust_warning for p in mine):
        await resolve_questions_for_item(
            conn, user_id=user_id, prescription_item_id=item.id, reasons=[QuestionReason.TIME_ADJUSTED]
        )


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
