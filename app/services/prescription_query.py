"""확정 처방 조회 공용 함수 (명세 5장). 담당: 설아

- get_confirmed_prescription(): 가이드 생성·조회(유정)·검증(채민)이 같이 쓰는 처방 조회
- format_condition_label/summary(): 복용 조건 표시 문구. 4장 홈·복용 기록(민정)과 같이 씀 (규칙은 명세 5-0)
- get_prescription_item_detail(): 약 상세(C-2). 허가정보 약의 부작용 칸은 split_side_effects()(복약 가이드와 같은 문단 규칙)로 채움
- 졸음·어지러움 주의 배지(drowsiness_label·drowsiness_lines)는 drowsiness_caution.py 규칙으로 만듦 (이슈 #77)
"""

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from typing import Any, Literal, NamedTuple

from tortoise.functions import Count

from app.core import config
from app.dtos.prescription import (
    ConfirmedDose,
    ConfirmedDrug,
    ConfirmedPrescription,
    DoseDetail,
    DoseScheduleRow,
    DrugInfo,
    GuideStatusPair,
    PrescriptionBrief,
    PrescriptionDetailResponse,
    PrescriptionItemDetail,
    PrescriptionItemDetailResponse,
    PrescriptionListItem,
    PrescriptionListResponse,
    PrescriptionSummary,
)
from app.models.enums import (
    DayType,
    DoseConditionType,
    DrugDataSource,
    GuideStatus,
    GuideType,
    IntakeStatus,
    MealType,
    ScheduleStatus,
)
from app.models.guides import Guide
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, Prescription, PrescriptionItem
from app.services.daily_routine import DEFAULT_DAY, RoutineDay, routine_day, routine_of_day
from app.services.daily_routine_service import load_routines, uses_default_routine
from app.services.drowsiness_caution import drowsiness_label, find_drowsiness_lines
from app.services.guide_service import is_guide_timed_out
from app.services.medication_guide import split_side_effects
from app.services.text_rules import parse_dose_text

NEEDS_CHECK_LABEL = "복용 조건 확인 필요"
MEAL_UNKNOWN_SUFFIX = " · 끼니 확인 필요"

MEAL_KO: dict[MealType, str] = {
    MealType.BREAKFAST: "아침",
    MealType.LUNCH: "점심",
    MealType.DINNER: "저녁",
}

TIMING_KO: dict[DoseConditionType, str] = {
    DoseConditionType.AFTER_MEAL: "식후",
    DoseConditionType.BEFORE_MEAL: "식전",
    DoseConditionType.BEDTIME: "취침 전",
    DoseConditionType.AS_NEEDED: "필요시",
    DoseConditionType.BETWEEN_MEALS: "식간",
    DoseConditionType.EMPTY_STOMACH: "공복",
}

# 끼니(아침·점심·저녁)가 있어야 완성되는 조건
MEAL_CONDITIONS = {DoseConditionType.BEFORE_MEAL, DoseConditionType.AFTER_MEAL}


class ConditionParts(NamedTuple):
    """회차 하나의 복용 조건 (dose_conditions 한 행에서 문구에 필요한 값만)."""

    condition_type: DoseConditionType | None
    meal: MealType | None
    offset_minutes: int | None
    interval_hours: int | None = None


def _timing_text(
    condition_type: DoseConditionType | None, offset_minutes: int | None, interval_hours: int | None
) -> str | None:
    """끼니를 뺀 조건 문구. 예: '식후 30분', '취침 전', '8시간마다'. 알 수 없으면 None."""
    if condition_type is None:
        return None
    if condition_type == DoseConditionType.INTERVAL_HOURS:
        return f"{interval_hours}시간마다" if interval_hours is not None else None
    if condition_type not in MEAL_CONDITIONS:
        return TIMING_KO[condition_type]

    # 여기부터는 식전·식후만 남음
    parts = [TIMING_KO[condition_type]]
    if offset_minutes:  # None·0이면 분을 붙이지 않음('아침 식후 0분' → '아침 식후')
        parts.append(f"{offset_minutes}분")
    return " ".join(parts)


def format_condition_label(
    condition_type: DoseConditionType | None,
    meal: MealType | None,
    offset_minutes: int | None,
    interval_hours: int | None = None,
) -> str:
    """회차 하나의 복용 조건 문구. 예: '아침 식후 30분', '취침 전', '복용 조건 확인 필요'"""
    text = _timing_text(condition_type, offset_minutes, interval_hours)
    if text is None:
        return NEEDS_CHECK_LABEL
    if condition_type not in MEAL_CONDITIONS:
        return text
    if meal is None:
        return text + MEAL_UNKNOWN_SUFFIX
    return f"{MEAL_KO[meal]} {text}"


def format_condition_summary(times_per_day: int | None, conditions: list[ConditionParts]) -> str:
    """약 한 줄 문구. 예: '1일 3회 식후 30분', '1일 2회 · 아침 식후 30분, 취침 전', '필요시 (하루 최대 3회)'

    - 회차 조건이 모두 같으면(끼니는 빼고 비교) 묶고, 다르면 회차 문구를 쉼표로 잇습니다.
    - 식전·식후를 묶을 때 세 끼니(아침·점심·저녁)를 다 먹는 게 아니면 끼니를 붙입니다. 예: '1일 2회 아침·저녁 식후 30분'
    - conditions는 회차(slot_no) 순서대로 넘겨 주세요.
    """
    if not conditions or any(
        _timing_text(c.condition_type, c.offset_minutes, c.interval_hours) is None for c in conditions
    ):
        return NEEDS_CHECK_LABEL

    if any(c.condition_type == DoseConditionType.AS_NEEDED for c in conditions):
        return f"필요시 (하루 최대 {times_per_day}회)" if times_per_day else "필요시"

    # 회차 수는 실제로 저장된 회차 기준 (times_per_day와 같아야 정상)
    n = len(conditions)
    keys = {(c.condition_type, c.offset_minutes, c.interval_hours) for c in conditions}
    if len(keys) == 1:
        first = conditions[0]
        timing = _timing_text(first.condition_type, first.offset_minutes, first.interval_hours)
        if first.condition_type not in MEAL_CONDITIONS:
            return f"1일 {n}회 {timing}"
        if any(c.meal is None for c in conditions):
            return f"1일 {n}회 {timing}{MEAL_UNKNOWN_SUFFIX}"
        meals = [c.meal for c in conditions if c.meal is not None]
        if set(meals) == set(MealType):  # 세 끼니 모두면 끼니를 빼도 알 수 있음
            return f"1일 {n}회 {timing}"
        return f"1일 {n}회 {'·'.join(MEAL_KO[m] for m in meals)} {timing}"

    labels = ", ".join(format_condition_label(*c) for c in conditions)
    return f"1일 {n}회 · {labels}"


# ---------------------------------------------------------------------------
# get_confirmed_prescription() — 확정 처방 조회 (명세 5장 [내부])
# ---------------------------------------------------------------------------
class PrescriptionNotFoundError(Exception):
    """처방이 없거나 다른 회원의 처방. API는 NOT_FOUND(404)로, 가이드 생성(7-7)은 failed로 바꿉니다."""

    def __init__(self, prescription_id: int) -> None:
        super().__init__(f"prescription {prescription_id} not found")
        self.prescription_id = prescription_id


async def load_prescription(prescription_id: int) -> Prescription | None:
    """처방 + 약 + 공공데이터 약 + 회차 조건 + 시간표를 함께 읽습니다(N+1 방지).

    처방 상세 API(GET /prescriptions/{id})도 이 함수로 읽고 반환 모양만 다르게 만듭니다.
    """
    return await Prescription.get_or_none(id=prescription_id).prefetch_related(
        "items__drug", "items__conditions__schedules"
    )


def dose_reason(condition: DoseCondition, today: RoutineDay = DEFAULT_DAY) -> str | None:
    """회차 reason (명세 5-0·4-10). 처방 조회(5장)와 하루치 복용 기록(4장)이 같이 씁니다. condition.schedules를 미리 읽어 두세요.

    - 복용법(condition_type)을 모르면 timing_unknown, 식전·식후인데 끼니를 모르면 meal_unknown
    - 식전·식후이고 끼니를 아는데 그날 일과 종류의 시간표 행이 needs_check면 meal_skipped(2차, 그 끼니를 먹지 않음)
    - 그 밖에 시간표가 needs_check이거나 시간표 행이 없으면 timing_unknown(시각을 정하지 못함)
    - 필요시 회차는 시간표가 없어서 None
    - 지금 일과가 아니라 저장된 행으로 정합니다. 끝난 약은 일과를 바꿔도 시간표를 다시 계산하지 않아서,
      지금 일과로 정하면 시각과 사유가 어긋남(#304 설아 리뷰 5). `today`는 읽을 행의 일과 종류만 씀
    """
    if condition.condition_type is None:
        return "timing_unknown"
    if condition.condition_type == DoseConditionType.AS_NEEDED:
        return None
    if condition.condition_type in MEAL_CONDITIONS and condition.meal is None:
        return "meal_unknown"
    row = schedule_for(condition, today.day_type)
    if row is None:
        return "timing_unknown"
    if row.status == ScheduleStatus.NEEDS_CHECK:
        return "meal_skipped" if condition.condition_type in MEAL_CONDITIONS else "timing_unknown"
    return None


def schedule_for(condition: DoseCondition, day_type: DayType = DayType.WEEKDAY) -> DoseSchedule | None:
    """그 일과 종류의 시간표 행. 없으면 weekday 행(주말 일과가 없으면 주말에도 weekday 행, 명세 4-10 '시간표 행')."""
    rows = {s.day_type: s for s in condition.schedules}
    return rows.get(day_type) or rows.get(DayType.WEEKDAY)


def dose_schedule_status(condition: DoseCondition, day_type: DayType = DayType.WEEKDAY) -> ScheduleStatus:
    """회차의 시간표 상태(schedule_for() 행). 시간표 행이 없으면 시각을 알 수 없으니 needs_check."""
    schedule = schedule_for(condition, day_type)
    return schedule.status if schedule is not None else ScheduleStatus.NEEDS_CHECK


def _build_dose(condition: DoseCondition, today: RoutineDay = DEFAULT_DAY) -> ConfirmedDose:
    schedule = schedule_for(condition, today.day_type)
    reason = dose_reason(condition, today)
    status = dose_schedule_status(condition, today.day_type)
    # 쓰는 시각 = adjusted_time ?? calculated_time (명세 4-10, 홈 intake_logs.scheduled_time과 같은 값)
    dose_time = (
        (schedule.adjusted_time or schedule.calculated_time) if schedule and status == ScheduleStatus.OK else None
    )
    return {
        "condition_id": condition.id,
        "dose_no": condition.slot_no,
        "timing": condition.condition_type.value if condition.condition_type else None,
        "meal": condition.meal.value if condition.meal else None,
        "offset_min": condition.offset_minutes,
        "dose_time": dose_time.strftime("%H:%M") if dose_time else None,
        "schedule_status": status.value,
        "reason": reason,
    }


def item_end_date(item: PrescriptionItem) -> date:
    """약 한 줄의 종료일 = 시작일 + 총 일수 − 1 (명세 5-0, ERD에 칸 없음)."""
    return item.start_date + timedelta(days=item.total_days - 1)


MAX_TOTAL_DAYS = 365  # 복용 일수 상한(명세 4장). create_prescription 검사와 earliest_ongoing_start가 같이 씁니다


def earliest_ongoing_start(day: date) -> date:
    """그날까지 복용 중일 수 있는 가장 이른 시작일.

    일수가 최대 365일이라 이보다 먼저 시작한 약은 이미 끝났습니다. 쿼리에서 `start_date__gte`로 끝난 약을 먼저 거르고,
    정확한 종료일 비교(item_end_date)는 그대로 파이썬에서 합니다. 시작 전인 약은 빠지지 않습니다(5-0 '복용 중').
    """
    return day - timedelta(days=MAX_TOTAL_DAYS - 1)


def display_drug_name(item: PrescriptionItem) -> str:
    """5-0 표시 이름: drug_id가 있으면 drugs.item_name, 없으면 처방전 이름(drug_name_raw). item.drug를 미리 읽어 두세요."""
    return item.drug.item_name if item.drug else item.drug_name_raw


def _build_drug(item: PrescriptionItem, today: RoutineDay = DEFAULT_DAY) -> ConfirmedDrug:
    conditions = sorted(item.conditions, key=lambda c: c.slot_no)
    is_as_needed = any(c.condition_type == DoseConditionType.AS_NEEDED for c in conditions)
    doses = [] if is_as_needed else [_build_dose(c, today) for c in conditions]

    if is_as_needed:
        schedule_status = None
    elif not doses or any(d["schedule_status"] == ScheduleStatus.NEEDS_CHECK for d in doses):
        schedule_status = ScheduleStatus.NEEDS_CHECK.value
    else:
        schedule_status = ScheduleStatus.OK.value

    drug = item.drug
    end_date = item_end_date(item)
    parts = [ConditionParts(c.condition_type, c.meal, c.offset_minutes, c.interval_hours) for c in conditions]
    return {
        "prescription_item_id": item.id,
        "drug_id": drug.id if drug else None,
        "drug_name": display_drug_name(item),
        "drug_name_raw": item.drug_name_raw,
        "ingredient_name": drug.ingredient_name if drug else None,
        "has_public_data": drug is not None,
        "is_oral": drug.is_oral if drug else None,
        "dose_per_time": parse_dose_text(item.dose_text),
        "times_per_day": item.times_per_day,
        "total_days": item.total_days,
        "start_date": item.start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "is_as_needed": is_as_needed,
        "schedule_status": schedule_status,
        "condition_summary": format_condition_summary(item.times_per_day, parts),
        "doses": doses,
    }


async def get_confirmed_prescription(
    prescription_id: int, *, user_id: int | None = None, now: datetime | None = None
) -> ConfirmedPrescription:
    """확정된 처방 하나를 회차별 복용 조건·복용 시각까지 담아 돌려줍니다(명세 5장).

    - user_id를 넘기면 소유를 확인합니다. 백그라운드 작업(가이드 생성)은 None.
    - 처방이 없거나 다른 회원의 처방이면 PrescriptionNotFoundError.
    - DB를 바꾸지 않습니다. 값은 JSON으로 바로 넣을 수 있게 날짜·시각은 문자열입니다.
    - 회차 시각·reason은 회원의 오늘 일과 기준(주말 일과가 있으면 주말엔 weekend 행, 12/16 회의 안건 2-4). now는 테스트용.
    """
    prescription = await load_prescription(prescription_id)
    if prescription is None or (user_id is not None and prescription.user_id != user_id):  # type: ignore[attr-defined]
        raise PrescriptionNotFoundError(prescription_id)

    items = sorted(prescription.items, key=lambda i: i.id)
    routines = await load_routines(None, prescription.user_id)  # type: ignore[attr-defined]
    today = routine_of_day(routines, routine_day(routines, now or datetime.now(tz=config.TIMEZONE)))
    return {
        "prescription_id": prescription.id,
        "user_id": prescription.user_id,  # type: ignore[attr-defined]
        "hospital_name": prescription.hospital_name,
        "prescribed_date": prescription.prescribed_date.isoformat() if prescription.prescribed_date else None,
        "drugs": [_build_drug(i, today) for i in items],
    }


def remaining_days(start_date: date, end_date: date, total_days: int, today: date) -> int:
    """남은 일수 (명세 5-0)"""
    if today < start_date:
        return total_days
    if today > end_date:
        return 0
    return (end_date - today).days + 1


def drug_reason(reasons: Iterable[str | None]) -> str | None:
    """약 단위 reason (명세 5-0·4-10): 회차 reason 중 timing_unknown → meal_unknown → meal_skipped 순, 없으면 None.

    회차 reason은 dose_reason()으로 만듭니다. 처방 조회(5장)와 하루치 복용 기록(4장)이 같이 씁니다.
    """
    reasons = set(reasons)
    if "timing_unknown" in reasons:
        return "timing_unknown"
    if "meal_unknown" in reasons:
        return "meal_unknown"
    if "meal_skipped" in reasons:
        return "meal_skipped"
    return None


def build_item_detail(item: PrescriptionItem, today: date, routine: RoutineDay = DEFAULT_DAY) -> PrescriptionItemDetail:
    """약 한 줄의 화면용 값 (명세 5장 처방 상세·약 상세 공용).

    get_confirmed_prescription()과 같은 _build_drug() 값에 remaining_days·약 reason·회차 condition_label을 더합니다.
    `routine`은 오늘 일과·시간표 행 종류(4-10). 회차 시각·meal_skipped 사유가 이 날 기준입니다.
    """
    drug = _build_drug(item, routine)
    conditions = sorted(item.conditions, key=lambda c: c.slot_no)
    # _build_drug()의 doses는 같은 slot_no 순서라 회차 조건과 한 줄씩 맞습니다(필요시 약은 doses가 비어 있음)
    doses = [
        DoseDetail(
            **dose,
            condition_label=format_condition_label(c.condition_type, c.meal, c.offset_minutes, c.interval_hours),
            **_schedule_fields(c, routine.day_type),
        )
        for c, dose in zip(conditions, drug["doses"], strict=False)
    ]
    start_date = date.fromisoformat(drug["start_date"])
    end_date = date.fromisoformat(drug["end_date"])
    return PrescriptionItemDetail(
        prescription_item_id=drug["prescription_item_id"],
        drug_id=drug["drug_id"],
        drug_name=drug["drug_name"],
        drug_name_raw=drug["drug_name_raw"],
        ingredient_name=drug["ingredient_name"],
        has_public_data=drug["has_public_data"],
        dose_per_time=drug["dose_per_time"],
        times_per_day=drug["times_per_day"],
        total_days=drug["total_days"],
        start_date=start_date,
        end_date=end_date,
        remaining_days=remaining_days(start_date, end_date, drug["total_days"], today),
        is_as_needed=drug["is_as_needed"],
        condition_summary=drug["condition_summary"],
        schedule_status=drug["schedule_status"],
        reason=drug_reason(d["reason"] for d in drug["doses"]),
        drowsiness_label=drowsiness_label(find_drowsiness_lines(item.drug.precautions if item.drug else None)),
        doses=doses,
    )


def _schedule_fields(condition: DoseCondition, day_type: DayType) -> dict[str, Any]:
    """시각 수정에 쓰는 회차 칸 (명세 5장, REQ-MED-010). condition.schedules를 미리 읽어 두세요.

    schedule_id·is_adjusted는 dose_time과 같은 schedule_for() 행(오늘 쓰는 행)이고,
    schedules는 평일·주말 행 전부라 C-2가 오늘과 다른 쪽 시각도 고칠 수 있습니다(#341 리뷰 질문 1).
    """
    schedule = schedule_for(condition, day_type)
    rows = sorted(condition.schedules, key=lambda s: list(DayType).index(s.day_type))
    return {
        "schedule_id": schedule.id if schedule else None,
        "is_adjusted": bool(schedule and schedule.adjusted_time),
        "schedules": [
            DoseScheduleRow(
                schedule_id=s.id,
                day_type=s.day_type.value,
                dose_time=_hhmm(s.adjusted_time or s.calculated_time) if s.status == ScheduleStatus.OK else None,
                is_adjusted=s.adjusted_time is not None,
            )
            for s in rows
        ],
    }


def _hhmm(t: time | None) -> str | None:
    return t.strftime("%H:%M") if t else None


async def count_missed_doses(items: Iterable[PrescriptionItemDetail], today: date) -> dict[int, int]:
    """끝난 약(종료일 < 오늘)마다 체크하지 않은 복용 기록(pending·missed) 수 (명세 5장 missed_doses, 12/7 결정).

    안 끝난 약·필요시 약은 세지 않습니다(결과에 없음 = 0). 여러 약을 한 번의 집계 쿼리로 셉니다.
    지난 pending은 GET /intakes를 불러야 missed로 바뀌어서 둘 다 셉니다.
    """
    ended = [i.prescription_item_id for i in items if i.end_date < today and not i.is_as_needed]
    if not ended:
        return {}
    rows = (
        await IntakeLog.filter(
            prescription_item_id__in=ended,
            is_as_needed=False,
            status__in=[IntakeStatus.PENDING, IntakeStatus.MISSED],
        )
        .group_by("prescription_item_id")
        .annotate(n=Count("id"))
        .values("prescription_item_id", "n")
    )
    return {r["prescription_item_id"]: r["n"] for r in rows}


async def _today_routine(user_id: int, today: date | None) -> tuple[date, RoutineDay]:
    """화면 조회(5장)의 오늘과 그날 일과. 오늘은 회원 일과의 날짜 경계 기준(routine_today(), 4-10). 테스트는 today를 넘김."""
    routines = await load_routines(None, user_id)
    today = today or routine_day(routines, datetime.now(tz=config.TIMEZONE))
    return today, routine_of_day(routines, today)


def prescription_period(items: list[PrescriptionItemDetail], fallback: date) -> tuple[date, date]:
    """처방 안 약들 중 가장 빠른 시작일·가장 늦은 종료일.

    처방에는 약이 1개 이상 있지만(create_prescription 검사), 없을 때도 터지지 않게 fallback(등록일)을 씁니다.
    """
    return (
        min((i.start_date for i in items), default=fallback),
        max((i.end_date for i in items), default=fallback),
    )


def is_active_prescription(items: list[PrescriptionItemDetail], today: date) -> bool:
    """5-0 '복용 중': 종료일이 오늘 이후인 약이 하나라도 있으면 복용 중."""
    return any(i.end_date >= today for i in items)


def shown_guide_status(status: GuideStatus, updated_at: datetime) -> str:
    """화면에 내려줄 가이드 상태 (7-1과 같은 값).

    만드는 중(generating·verifying)인데 5분이 넘게 안 바뀌었으면 failed로 내려줍니다(서버 재시작 등으로 멈춘 경우).
    DB 값을 failed로 바꾸는 건 7-1 조회가 하고, 여기서는 내려주는 값만 바꿉니다.
    """
    return GuideStatus.FAILED.value if is_guide_timed_out(status, updated_at) else status.value


async def guide_statuses(prescription_id: int) -> GuideStatusPair:
    """복약·생활습관 가이드 상태 (7-1 값). 행이 없으면 None."""
    statuses = {
        g.guide_type: shown_guide_status(g.status, g.updated_at)
        for g in await Guide.filter(prescription_id=prescription_id)
    }
    return GuideStatusPair(
        medication_status=statuses.get(GuideType.MEDICATION),
        lifestyle_status=statuses.get(GuideType.LIFESTYLE),
    )


async def get_prescription_detail(
    prescription_id: int, *, user_id: int, today: date | None = None
) -> PrescriptionDetailResponse:
    """처방 상세 (명세 5장 GET /prescriptions/{prescription_id}).

    get_confirmed_prescription()과 같은 load_prescription()·_build_drug()로 읽어 화면과 가이드가 같은 값을 씁니다.
    없거나 다른 회원의 처방이면 PrescriptionNotFoundError.
    """
    prescription = await load_prescription(prescription_id)
    if prescription is None or prescription.user_id != user_id:  # type: ignore[attr-defined]
        raise PrescriptionNotFoundError(prescription_id)

    today, routine = await _today_routine(user_id, today)
    items = [build_item_detail(i, today, routine) for i in sorted(prescription.items, key=lambda i: i.id)]
    missed = await count_missed_doses(items, today)
    for i in items:
        i.missed_doses = missed.get(i.prescription_item_id, 0)
    created_at = prescription.created_at.astimezone(config.TIMEZONE)
    start_date, end_date = prescription_period(items, created_at.date())

    return PrescriptionDetailResponse(
        prescription_id=prescription.id,
        source=prescription.source.value,
        hospital_name=prescription.hospital_name,
        prescribed_date=prescription.prescribed_date,
        memo=prescription.memo,
        created_at=created_at,
        start_date=start_date,
        end_date=end_date,
        is_active=is_active_prescription(items, today),
        uses_default_routine=await uses_default_routine(None, user_id),  # 명세 4-10
        guide=await guide_statuses(prescription.id),
        items=items,
    )


class PrescriptionItemNotFoundError(Exception):
    """약(prescription_items 행)이 없거나 다른 회원의 약. API는 NOT_FOUND(404)."""

    def __init__(self, prescription_item_id: int) -> None:
        super().__init__(f"prescription item {prescription_item_id} not found")
        self.prescription_item_id = prescription_item_id


# 약 상세 하단 출처 문구 (명세 5장, 11/23 유정·민정)
DRUG_SOURCE_NAMES: dict[DrugDataSource, str] = {
    DrugDataSource.EASY_DRUG: "식품의약품안전처 의약품개요정보(e약은요)",
    DrugDataSource.PERMIT: "식품의약품안전처 의약품 허가정보",
}


async def get_prescription_item_detail(
    prescription_item_id: int, *, user_id: int, today: date | None = None
) -> PrescriptionItemDetailResponse:
    """약 상세 (명세 5장 GET /prescription-items/{prescription_item_id}).

    처방 상세와 같은 build_item_detail()로 약 한 줄을 만들고 처방 정보·공공데이터 칸을 더합니다.
    없거나 다른 회원의 약이면 PrescriptionItemNotFoundError.
    """
    item = (
        await PrescriptionItem.get_or_none(id=prescription_item_id)
        .select_related("prescription", "drug")
        .prefetch_related("conditions__schedules")
    )
    if item is None or item.prescription.user_id != user_id:  # type: ignore[attr-defined]
        raise PrescriptionItemNotFoundError(prescription_item_id)

    today, routine = await _today_routine(user_id, today)
    detail = build_item_detail(item, today, routine)
    detail.missed_doses = (await count_missed_doses([detail], today)).get(detail.prescription_item_id, 0)
    prescription = item.prescription
    drug = item.drug
    precautions, side_effects = (
        split_side_effects(drug.data_source, drug.precautions, drug.side_effects) if drug else ("", "")
    )
    return PrescriptionItemDetailResponse(
        **detail.model_dump(),
        prescription=PrescriptionBrief(
            prescription_id=prescription.id,
            hospital_name=prescription.hospital_name,
            prescribed_date=prescription.prescribed_date,
            created_at=prescription.created_at.astimezone(config.TIMEZONE),
        ),
        company=drug.company if drug else None,
        image_url=drug.image_url if drug else None,
        drowsiness_lines=find_drowsiness_lines(drug.precautions if drug else None),
        drug_info=DrugInfo(
            efficacy=drug.efficacy,
            usage_text=drug.usage_text,
            precautions=precautions or None,
            side_effects=side_effects or None,
            storage_method=drug.storage_method,
            source_name=DRUG_SOURCE_NAMES.get(drug.data_source, "식품의약품안전처"),
            data_fetched_at=drug.data_fetched_at,
        )
        if drug
        else None,
    )


async def list_prescriptions(
    user_id: int,
    *,
    tab: Literal["active", "ended"] = "active",
    page: int = 1,
    size: int = 20,
    today: date | None = None,
) -> PrescriptionListResponse:
    """내 약 목록 (명세 5장 GET /prescriptions?tab=).

    - 탭은 날짜로 계산합니다(5-0 '복용 중', prescriptions.status는 1차에 바뀌지 않음).
      그래서 내 처방을 모두 읽어 파이썬에서 거르고 정렬·자릅니다. 1차는 회원당 처방 수가 적어서 괜찮고,
      처방이 많아지면 종료일을 DB에서 계산해 거르는 쿼리로 바꿉니다.
    - 약 카드는 처방 상세와 같은 build_item_detail()로 만들어 값이 같습니다. active 탭에도 끝난 약이 remaining_days 0으로 보입니다.
    - 정렬: 처방일(없으면 등록일) 최근 순.
    """
    today, routine = await _today_routine(user_id, today)
    prescriptions = await Prescription.filter(user_id=user_id).prefetch_related(
        "items__drug", "items__conditions__schedules"
    )
    guides = await Guide.filter(user_id=user_id, guide_type=GuideType.MEDICATION)
    medication_status = {g.prescription_id: shown_guide_status(g.status, g.updated_at) for g in guides}  # type: ignore[attr-defined]

    shown: list[tuple[Prescription, list[PrescriptionItemDetail]]] = []
    for prescription in prescriptions:
        items = [build_item_detail(i, today, routine) for i in sorted(prescription.items, key=lambda i: i.id)]
        if is_active_prescription(items, today) == (tab == "active"):
            shown.append((prescription, items))
    missed = await count_missed_doses((i for _, items in shown for i in items), today)

    summaries: list[PrescriptionSummary] = []
    for prescription, items in shown:
        for i in items:
            i.missed_doses = missed.get(i.prescription_item_id, 0)
        created_at = prescription.created_at.astimezone(config.TIMEZONE)
        start_date, end_date = prescription_period(items, created_at.date())
        summaries.append(
            PrescriptionSummary(
                prescription_id=prescription.id,
                source=prescription.source.value,
                hospital_name=prescription.hospital_name,
                prescribed_date=prescription.prescribed_date,
                created_at=created_at,
                start_date=start_date,
                end_date=end_date,
                drug_count=len(items),
                needs_check_count=sum(1 for i in items if i.schedule_status == ScheduleStatus.NEEDS_CHECK.value),
                guide_status=medication_status.get(prescription.id),
                items=[PrescriptionListItem.model_validate(i.model_dump()) for i in items],
            )
        )

    # 같은 날이면 나중에 등록한 것이 먼저 (등록 시각까지 같으면 id로)
    summaries.sort(
        key=lambda p: (p.prescribed_date or p.created_at.date(), p.created_at, p.prescription_id), reverse=True
    )
    start = (page - 1) * size
    return PrescriptionListResponse(items=summaries[start : start + size], page=page, size=size, total=len(summaries))
