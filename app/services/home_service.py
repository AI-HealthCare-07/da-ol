"""홈 (명세 5장 GET /home?date=). 담당: 설아

하루치 값은 민정님 get_daily_intakes()(4장)를 그대로 쓰고, 홈에만 필요한 값을 더합니다:
slot_label·slot_status, next_dose, week, has_active_prescription, generating_guides.
"""

from datetime import date, datetime, time, timedelta

from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.expressions import Q
from tortoise.functions import Count

from app.core import config
from app.dtos.home import GeneratingGuide, HomeFlower, HomeResponse, HomeSlot, NextDose, SlotStatus, WeekDay
from app.dtos.intake import IntakeItem, IntakeSlot
from app.models.enums import DoseConditionType, GuideStatus, IntakeStatus, MealType
from app.models.garden import DailyFlower
from app.models.guides import Guide
from app.models.intake import IntakeLog
from app.models.prescriptions import PrescriptionItem
from app.services import point_service
from app.services.daily_routine import Routines, dose_datetime, routine_day
from app.services.daily_routine_service import load_routines
from app.services.guide_service import IN_PROGRESS_STATUSES, is_guide_timed_out
from app.services.intake_service import get_daily_intakes
from app.services.prescription_query import earliest_ongoing_start

BEDTIME = "bedtime"
SLOT_LABELS: dict[str, str] = {
    MealType.BREAKFAST.value: "아침",
    MealType.LUNCH.value: "점심",
    MealType.DINNER.value: "저녁",
    BEDTIME: "취침 전",
}
MEAL_TIMINGS = {DoseConditionType.BEFORE_MEAL.value, DoseConditionType.AFTER_MEAL.value}
TIMING_LABELS: dict[str, str] = {
    DoseConditionType.BEFORE_MEAL.value: "식전",
    DoseConditionType.AFTER_MEAL.value: "식후",
}
MINUTES_PER_DAY = 24 * 60
GROUP_MINUTES = 30  # 같은 끼니·식전/식후 회차를 한 칸으로 묶는 간격 (REQ-MED-009 묶음 규칙)


async def get_home(
    conn: BaseDBAsyncClient, user_id: int, log_date: date | None, *, now: datetime | None = None
) -> HomeResponse:
    """홈 화면 값을 한 번에 만듭니다.

    - 조회 범위 밖이면 get_daily_intakes()의 IntakeDateOutOfRangeError가 그대로 올라갑니다(API가 422로).
    - get_daily_intakes()가 지난 날짜 pending → missed를 바꾸므로 커밋은 부른 API가 합니다.
    - now를 넣으면 그 시각(KST) 기준으로 오늘·지금을 정합니다(테스트용).
    - 오늘은 회원 일과의 날짜 경계로 정합니다(routine_today(), 명세 4-10). log_date가 None이면 오늘.
    """
    now = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
    routines = await load_routines(conn, user_id)
    today = routine_day(routines, now)
    log_date = log_date or today
    daily = await get_daily_intakes(conn, user_id, log_date, now=now)  # 먼저 불러야 week의 missed도 맞음

    is_today = log_date == today
    kinds = await _slot_kinds(conn, user_id, log_date)
    slots = [
        _home_slot(group, routines, log_date, is_today=is_today, now=now) for group in group_slots(daily.slots, kinds)
    ]

    return HomeResponse(
        date=log_date,
        is_today=is_today,
        is_editable=daily.is_editable,
        uses_default_routine=daily.uses_default_routine,
        has_active_prescription=await _has_active_prescription(conn, user_id, today),
        week=await _week(conn, user_id, today),
        day_summary=daily.day_summary,
        flower=HomeFlower(
            bloomed=daily.flower.bloomed,
            flower_code=await _flower_code(conn, user_id, log_date) if daily.flower.bloomed else None,
        ),
        point_balance=await point_service.get_point_balance(conn, user_id),
        next_dose=_next_dose(slots) if is_today else None,
        slots=slots,
        as_needed_items=daily.as_needed_items,
        schedule_check_items=daily.schedule_check_items,
        generating_guides=await _generating_guides(conn, user_id, now),
    )


# ---- 칸 이름·상태 -----------------------------------------------------------------
def slot_label(kinds: list[str | None]) -> str | None:
    """칸 안 회차가 모두 같은 끼니·식전/식후면 '아침 식후'처럼, 모두 취침 전이면 '취침 전', 섞이거나 모르면 None."""
    if not kinds or None in kinds or len(set(kinds)) != 1:
        return None
    kind = kinds[0]
    if kind == BEDTIME:
        return SLOT_LABELS[BEDTIME]
    meal, timing = kind.split(":")  # type: ignore[union-attr]
    return f"{SLOT_LABELS[meal]} {TIMING_LABELS[timing]}"


class SlotGroup:
    """홈 약통 칸 하나로 묶인 회차들. 복용 기록 시각은 그대로 두고 보여 주는 칸만 묶습니다."""

    def __init__(self, kind: str | None, first: str) -> None:
        self.kind = kind
        self.first = first  # 칸 시각(가장 이른 회차)
        self.last = first  # '시간 지남' 기준(가장 늦은 회차)
        self.items: list[IntakeItem] = []


def _minutes(hm: str) -> int:
    h, m = hm.split(":")
    return int(h) * 60 + int(m)


def group_slots(slots: list[IntakeSlot], kinds: dict[int, str | None]) -> list[SlotGroup]:
    """같은 끼니·식전/식후(취침 전은 하나)이고 칸의 첫 회차와 30분 이내인 회차를 한 칸으로 묶습니다.

    - 고령 회원이 아침에 7:30·8:00·8:30을 따로 챙기지 않게, 같이 먹을 수 있는 약을 한 칸에 모읍니다(REQ-MED-009 묶음 규칙).
    - 식전 약과 식후 약은 30분 이내여도 묶지 않습니다(식전 약은 효과 때문에 식전으로 처방됨). 30분을 넘으면 따로 칸.
    - 끼니나 조건을 모르는 회차(kind None)는 묶지 않고 원래 시각 칸에 둡니다.
    - 병용 주의(REQ-MED-007)는 2차라 아직 보지 않습니다.
    - 칸 순서는 get_daily_intakes()가 준 복용 일시 순 그대로입니다. 자정 넘은 01:00은 그날 마지막 칸이라 시각 글자로
      다시 정렬하지 않고, 30분 차이도 자정을 넘겨 셉니다(#304 설아 리뷰 4).
    """
    groups: list[SlotGroup] = []
    for slot in slots:
        for item in slot.items:
            kind = kinds.get(item.intake_id)
            target = next(
                (
                    g
                    for g in groups
                    if g.kind == kind
                    and (
                        g.first == slot.scheduled_time
                        if kind is None
                        else (_minutes(slot.scheduled_time) - _minutes(g.first)) % MINUTES_PER_DAY <= GROUP_MINUTES
                    )
                ),
                None,
            )
            if target is None:
                target = SlotGroup(kind, slot.scheduled_time)
                groups.append(target)
            target.last = slot.scheduled_time
            target.items.append(item)
    return groups


def slot_status(statuses: list[str], dose_at: datetime, *, is_today: bool, now: datetime) -> SlotStatus:
    """done 모두 taken / due 오늘이고 복용 일시 전 / late 오늘 시각이 지났거나 지난 날짜.

    dose_at은 dose_datetime()으로 구한 복용 일시입니다(자정 넘은 회차는 다음 날짜, #304 설아 리뷰 4).
    """
    if statuses and all(s == IntakeStatus.TAKEN.value for s in statuses):
        return "done"
    if is_today and dose_at > now:
        return "due"
    return "late"


async def _slot_kinds(conn: BaseDBAsyncClient, user_id: int, log_date: date) -> dict[int, str | None]:
    """{intake_id: 'breakfast:after_meal' 같은 '끼니:식전/식후' / 'bedtime' / None}. 칸을 묶고 이름을 정하려고 회차 조건을 읽습니다."""
    rows = await (
        IntakeLog.filter(user_id=user_id, log_date=log_date, is_as_needed=False)
        .using_db(conn)
        .values("id", "dose_condition__condition_type", "dose_condition__meal")
    )
    kinds: dict[int, str | None] = {}
    for row in rows:
        timing = _value(row["dose_condition__condition_type"])
        meal = _value(row["dose_condition__meal"])
        if timing == DoseConditionType.BEDTIME.value:
            kinds[row["id"]] = BEDTIME
        elif timing in MEAL_TIMINGS and meal in SLOT_LABELS:
            kinds[row["id"]] = f"{meal}:{timing}"
        else:
            kinds[row["id"]] = None
    return kinds


def _value(v: object) -> str | None:
    """values()가 enum이나 글자로 돌려줘도 같은 글자로."""
    if v is None:
        return None
    return str(getattr(v, "value", v))


def _home_slot(group: SlotGroup, routines: Routines, log_date: date, *, is_today: bool, now: datetime) -> HomeSlot:
    last_at = dose_datetime(routines, log_date, time.fromisoformat(group.last))
    return HomeSlot(
        scheduled_time=group.first,
        items=group.items,
        slot_label=slot_label([group.kind]),
        slot_status=slot_status([i.status for i in group.items], last_at, is_today=is_today, now=now),
    )


def _next_dose(slots: list[HomeSlot]) -> NextDose | None:
    for slot in slots:  # 이미 시각 순
        if slot.slot_status == "due":  # 오늘이고 칸의 마지막 회차 전, 다 먹지 않음
            return NextDose(scheduled_time=slot.scheduled_time, slot_label=slot.slot_label)
    return None


# ---- 요일 미니 약통 -----------------------------------------------------------------
WEEK_DAYS = 7  # 요일 미니 약통: 이번 주 일요일 ~ 토요일


async def _flower_code(conn: BaseDBAsyncClient, user_id: int, log_date: date) -> str | None:
    """그날 핀 꽃의 종류(flower_types.code). 기본 꽃이면 None. 꽃이 핀 날만 부름 (명세 5장 2차, MED-023)."""
    codes = (
        await DailyFlower.filter(user_id=user_id, log_date=log_date)
        .using_db(conn)
        .values_list("flower_type__code", flat=True)
    )
    return codes[0] if codes else None


async def _week(conn: BaseDBAsyncClient, user_id: int, today: date) -> list[WeekDay]:
    """이번 주 일요일 ~ 토요일. 날짜별 집계 한 번 + 꽃 조회 한 번(명세 5장 비고).

    오늘 이후 날짜는 미리 만든 기록 수만 세고, 체크가 막혀 있어 done 0·꽃 없음입니다.

    개수 기준은 get_day_summary()와 같습니다: 필요시 약 기록 제외, done = taken 수.
    """
    start = today - timedelta(days=(today.weekday() + 1) % 7)  # 이번 주 일요일 (weekday: 월 0 ~ 일 6)
    end = start + timedelta(days=WEEK_DAYS - 1)
    rows = await (
        IntakeLog.filter(user_id=user_id, log_date__gte=start, log_date__lte=end, is_as_needed=False)
        .using_db(conn)
        .annotate(total=Count("id"), done=Count("id", _filter=Q(status=IntakeStatus.TAKEN)))
        .group_by("log_date")
        .values("log_date", "total", "done")
    )
    counts = {row["log_date"]: (row["done"], row["total"]) for row in rows}
    bloomed = set(
        await DailyFlower.filter(user_id=user_id, log_date__gte=start, log_date__lte=end)
        .using_db(conn)
        .values_list("log_date", flat=True)
    )
    days = [start + timedelta(days=i) for i in range(WEEK_DAYS)]
    return [
        WeekDay(date=d, done_count=counts.get(d, (0, 0))[0], total_count=counts.get(d, (0, 0))[1], bloomed=d in bloomed)
        for d in days
    ]


# ---- 빈 상태·가이드 안내 -----------------------------------------------------------------
async def _has_active_prescription(conn: BaseDBAsyncClient, user_id: int, today: date) -> bool:
    """5-0 '복용 중': 종료일(시작일 + 일수 − 1)이 오늘 이후인 약이 하나라도 있으면 True."""
    rows = await (
        PrescriptionItem.filter(prescription__user_id=user_id, start_date__gte=earliest_ongoing_start(today))
        .using_db(conn)
        .values_list("start_date", "total_days")
    )
    return any(start + timedelta(days=days - 1) >= today for start, days in rows)


async def _generating_guides(conn: BaseDBAsyncClient, user_id: int, now: datetime) -> list[GeneratingGuide]:
    """복약·생활습관 가이드 중 하나라도 generating·verifying인 처방(7-1). 5분 넘게 멈춘 가이드는 뺍니다."""
    guides = await (
        Guide.filter(user_id=user_id, status__in=list(IN_PROGRESS_STATUSES))
        .using_db(conn)
        .select_related("prescription")
        .order_by("prescription_id", "id")
    )
    result: list[GeneratingGuide] = []
    seen: set[int] = set()
    for guide in guides:
        prescription = guide.prescription
        if prescription.id in seen or is_guide_timed_out(GuideStatus(guide.status), guide.updated_at, now):
            continue
        seen.add(prescription.id)
        result.append(GeneratingGuide(prescription_id=prescription.id, hospital_name=prescription.hospital_name))
    return result
