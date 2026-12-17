"""복용 조건 고르기 (명세 6장 PATCH /dose-conditions/{condition_id}). 담당: 채민

'복용 조건 확인 필요'로 남은 회차(또는 이미 확인된 회차)의 조건을 회원이 골라 저장하고,
4장 recalculate_schedule()로 그 약의 시간표와 앞으로의 복용 기록을 다시 만듭니다. 커밋은 이 함수가 합니다.
"""

from datetime import datetime, time

from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.transactions import in_transaction

from app.dtos.dose_condition import DoseConditionUpdated, DoseConditionUpdateRequest, DoseReason
from app.dtos.prescription import DoseIn
from app.models.enums import DoseConditionType, MealType, ParsedBy
from app.models.prescriptions import DoseCondition
from app.services.prescription_service import calculate_schedule, recalculate_schedule

BEDTIME = DoseConditionType.BEDTIME.value


class DoseConditionNotFoundError(Exception):
    """없는 조건·다른 회원의 조건(둘 다 404)."""


class DoseConditionValidationError(Exception):
    """칸별 사유(422 fields)."""

    def __init__(self, fields: dict[str, str]) -> None:
        super().__init__("dose condition validation failed")
        self.fields = fields


async def update_dose_condition(
    condition_id: int,
    user_id: int,
    req: DoseConditionUpdateRequest,
    *,
    now: datetime | None = None,
) -> DoseConditionUpdated:
    sent = req.model_fields_set
    if not sent:  # 빈 본문, 모르는 칸만 온 본문
        raise DoseConditionValidationError({"body": "고를 내용을 보내 주세요"})

    async with in_transaction() as conn:
        condition = await (
            DoseCondition.filter(id=condition_id, prescription_item__prescription__user_id=user_id)
            .using_db(conn)
            .first()
        )
        if condition is None:
            raise DoseConditionNotFoundError
        if condition.condition_type == DoseConditionType.AS_NEEDED:
            # '필요시'는 약 단위 조건이라 이 API로 바꾸지 않음(6장 비고)
            raise DoseConditionValidationError({"timing": "필요할 때 먹는 약은 복용 조건을 바꿀 수 없어요"})

        # 저장된 값 + 보낸 칸
        timing = req.timing if "timing" in sent else _value(condition.condition_type)
        meal = req.meal if "meal" in sent else _value(condition.meal)
        offset_min = req.offset_min if "offset_min" in sent else condition.offset_minutes
        if timing == BEDTIME:
            errors = {}
            if "meal" in sent and req.meal is not None:
                errors["meal"] = "취침 전에는 끼니를 고르지 않아요"
            if "offset_min" in sent and req.offset_min is not None:
                errors["offset_min"] = "취침 전에는 식전·식후 시간을 고르지 않아요"
            if errors:
                raise DoseConditionValidationError(errors)
            meal = offset_min = None  # 식후 → 취침 전으로 바꾸면 저장된 끼니·분은 지움

        # 시간표 계산과 같은 규칙으로 확인이 끝났는지 판단(식전·식후는 끼니, 취침 전은 그대로)
        [slot] = calculate_schedule(
            [DoseIn(dose_no=condition.slot_no, timing=timing, meal=meal, offset_min=offset_min)]
        )
        # 같은 약의 다른 회차와 시각이 같으면 복용 기록을 하나만 만들 수 있어 막음(#166 리뷰).
        # 아침↔저녁 바꾸기는 한 회차를 빈 끼니로 먼저 옮긴 뒤 바꿈
        if slot.calculated_time is not None and slot.calculated_time in await _other_dose_times(conn, condition):
            raise DoseConditionValidationError({"timing": "같은 복용 조건이 두 번 있어요"})
        before = DoseIn(
            dose_no=condition.slot_no,
            timing=_value(condition.condition_type),
            meal=_value(condition.meal),
            offset_min=condition.offset_minutes,
        )  # 바꾸기 전 조건. 이 회차가 새로 meal_skipped가 됐을 때만 진료 질문을 더함(#304 설아 리뷰 6)
        condition.condition_type = DoseConditionType(timing) if timing else None
        condition.meal = MealType(meal) if meal else None
        condition.offset_minutes = offset_min
        condition.parsed_by = ParsedBy.USER
        condition.user_confirmed = slot.reason is None
        await condition.save(
            using_db=conn, update_fields=["condition_type", "meal", "offset_minutes", "parsed_by", "user_confirmed"]
        )

        item_id: int = condition.prescription_item_id  # type: ignore[attr-defined]
        result = await recalculate_schedule(conn, item_id, now=now, changed=(condition.id, before))

    dose_time = result.dose_times.get(condition.id)
    return DoseConditionUpdated(
        condition_id=condition.id,
        prescription_item_id=item_id,
        dose_no=condition.slot_no,
        meal=meal,
        timing=timing,
        offset_min=offset_min,
        parsed_by=ParsedBy.USER.value,
        needs_confirm=slot.reason is not None,
        dose_time=dose_time,
        remaining_to_confirm=result.remaining_to_confirm,
        reason=_reason(slot.reason, dose_time),
    )


async def _other_dose_times(conn: BaseDBAsyncClient, condition: DoseCondition) -> set[time]:
    """같은 약의 다른 회차(필요시 제외)를 시간표 규칙으로 계산한 시각들. 시각을 정하지 못한 회차는 빠짐."""
    others = await (
        DoseCondition.filter(prescription_item_id=condition.prescription_item_id)  # type: ignore[attr-defined]
        .exclude(id=condition.id)
        .using_db(conn)
    )
    doses = [
        DoseIn(dose_no=c.slot_no, timing=_value(c.condition_type), meal=_value(c.meal), offset_min=c.offset_minutes)
        for c in others
        if c.condition_type != DoseConditionType.AS_NEEDED
    ]
    return {s.calculated_time for s in calculate_schedule(doses) if s.calculated_time is not None}


def _reason(condition_reason: str | None, dose_time: str | None) -> DoseReason | None:
    """응답 reason(설아 디코 답 [5]). 조건을 다 골랐는데 시각이 없으면 회원 일과(평일)에서 그 끼니를 안 먹는 것(meal_skipped).

    needs_confirm은 조건을 다 골랐는지만 봄: meal_skipped는 false(확인 화면에서 더 고를 게 없음).
    """
    if condition_reason in ("meal_unknown", "timing_unknown"):
        return condition_reason  # type: ignore[return-value]
    return "meal_skipped" if dose_time is None else None


def _value(enum_value: DoseConditionType | MealType | None) -> str | None:
    return enum_value.value if enum_value is not None else None
