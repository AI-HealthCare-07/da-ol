"""데모 계정으로 둘러보기 (REQ-USER-014, 명세 4장 `POST /auth/demo`, ARCHITECTURE D12). 담당: 설아

원본 회원(`app/jobs/demo_template.py`)과 데모 회원이 같이 쓰는 체험용 값과, 원본 회원의 샘플 처방을 데모 회원에게
복사하는 함수를 둡니다.
"""

from datetime import date, datetime, time, timedelta
from typing import Any

from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.models.enums import DayType, Gender, PrescriptionSource, PrescriptionStatus
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, Prescription, PrescriptionItem
from app.models.users import User
from app.services.prescription_service import build_intake_logs

DEMO_TEMPLATE_KAKAO_ID = "demo_template"
# 샘플 처방 시작일을 오늘−6일로 옮겨 홈 요일 미니 약통·화단에 지난 기록이 보이게 합니다(명세 4장 '복사 규칙').
DEMO_PAST_DAYS = 6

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


async def copy_demo_prescriptions(conn: BaseDBAsyncClient, user_id: int, today: date) -> dict[int, int]:
    """원본 회원의 처방·약·복용 조건·시간표를 데모 회원에게 복사합니다. 부른 쪽 트랜잭션에서 돌고 커밋하지 않습니다.

    - 시작일·처방일은 오늘−6일. `source = ocr`, `document = None`이라 직접 입력 하루 3회에 세지 않습니다.
    - 복용 기록은 오늘 0시부터 처방이 끝나는 날까지 `pending`으로 만듭니다(`create_prescription()`과 같은 함수).
    - 반환: {원본 처방 약 id: 복사한 처방 약 id}. 가이드의 `prescription_item_id`를 바꿀 때 씁니다.
    - 원본 회원이 없으면 아무것도 복사하지 않고 빈 dict입니다.
    """
    template = await User.get_or_none(kakao_id=DEMO_TEMPLATE_KAKAO_ID).using_db(conn)
    if template is None:
        return {}

    start = today - timedelta(days=DEMO_PAST_DAYS)
    from_today = datetime.combine(today, time.min, tzinfo=config.TIMEZONE)
    logs: list[IntakeLog] = []
    item_ids: dict[int, int] = {}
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
                now_kst=from_today,
            )
    if logs:
        await IntakeLog.bulk_create(logs, using_db=conn)
    return item_ids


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
