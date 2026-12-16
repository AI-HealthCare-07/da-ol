"""생활 일과가 바뀔 때의 시간표 계산 (명세 4장 POST /users/me/daily-routines/preview, REQ-MED-011).

daily_routine_service(일과 읽기·쓰기)와 prescription_service(시간표 계산)를 같이 쓰므로 모듈을 나눴습니다
(두 모듈이 서로를 가져오면 순환 import).
"""

from dataclasses import dataclass
from datetime import date, datetime, time

from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.dtos.daily_routine import DailyRoutinesPreviewResponse, RoutineChange, RoutinesIn
from app.models.enums import DayType, DoseConditionType, ScheduleStatus
from app.models.prescriptions import DoseCondition, DoseSchedule, PrescriptionItem
from app.services.daily_routine import DEFAULT_ROUTINE, Routines
from app.services.daily_routine_service import routine_today, validated_routines
from app.services.prescription_query import display_drug_name, earliest_ongoing_start, item_end_date
from app.services.prescription_service import SlotSchedule, calculate_schedule, condition_doses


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


def plan_rows(items: list[PrescriptionItem], routines: Routines) -> list[PlannedRow]:
    """약마다 새 일과로 일과 종류별 시간표 행을 계산합니다. DB를 바꾸지 않습니다.

    - weekday 행은 늘, weekend 행은 주말 일과가 있을 때만. 새 weekend 행은 평일 행의 조정값을 이어받음(#294)
    - 주말 일과를 지우면 weekend 행이 없어지고 주말에도 평일 시각을 씀 → 그 weekend 행을 평일 계산과 비교
    - 필요시 회차는 시간표가 없어서 뺌
    """
    planned: list[PlannedRow] = []
    for item in items:
        timed = [
            c
            for c in sorted(item.conditions, key=lambda c: c.slot_no)
            if c.condition_type != DoseConditionType.AS_NEEDED
        ]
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
                    planned.append(PlannedRow(item, condition, day_type, row, row, weekday_slots[condition.slot_no],
                                              row.adjusted_time if row else None))  # fmt: skip
                elif weekend_slots is not None:
                    adjusted = row.adjusted_time if row else (weekday_row.adjusted_time if weekday_row else None)
                    planned.append(PlannedRow(item, condition, day_type, row, row or weekday_row,
                                              weekend_slots[condition.slot_no], adjusted))  # fmt: skip
                elif row is not None:  # 주말 일과를 지움: 주말에도 평일 행을 씀
                    planned.append(PlannedRow(item, condition, day_type, row, row, weekday_slots[condition.slot_no],
                                              weekday_row.adjusted_time if weekday_row else None))  # fmt: skip
    return planned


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
    return DailyRoutinesPreviewResponse(changes=[_to_change(p) for p in plan_rows(items, routines) if p.changed])
