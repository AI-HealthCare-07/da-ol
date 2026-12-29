"""하루치 복용 기록 응답 모양 (명세 4장 GET /intakes?date=). 담당: 민정

설아님 `GET /home?date=`(5장)가 같은 칸을 그대로 담고, `PATCH /intakes`(4장, 민정) 응답이
`DaySummary`·`Flower` 모양을 같이 씁니다. 칸을 바꾸면 명세 4장과 설아님께 알려 주세요.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class IntakeItem(BaseModel):
    """체크 칸 하나 = intake_logs 한 행."""

    intake_id: int
    prescription_id: int
    prescription_item_id: int
    drug_name: str  # drug_id가 있으면 drugs.item_name, 없으면 drug_name_raw (5-0)
    dose_text: str  # intake_logs.dose_text (그날 용량 스냅샷)
    condition_label: str  # format_condition_label(): "아침 식후 30분"
    status: Literal["pending", "taken", "missed"]
    taken_at: datetime | None
    schedule_id: int | None  # (2차) 그날 일과 종류의 시간표 행. 홈 [시각 수정]이 PATCH /dose-schedules에 씀
    is_adjusted: bool  # (2차) 그 행에 직접 바꾼 시각이 있으면 true


class IntakeSlot(BaseModel):
    """같은 복용 시각(intake_logs.scheduled_time)끼리 묶음. 30분 묶음은 2차(REQ-MED-009)."""

    scheduled_time: str  # "08:30"
    items: list[IntakeItem]


class AsNeededItem(BaseModel):
    """필요시 약. 1차는 목록만 보여 주고 체크하지 않음(4-9 6)."""

    prescription_item_id: int
    drug_name: str
    dose_text: str
    condition_summary: str  # format_condition_summary(): "필요시 (하루 최대 3회)"


class CheckCondition(BaseModel):
    """끼니를 골라야 하는 회차(meal_unknown) 또는 일과에서 그 끼니를 안 먹는 회차(meal_skipped, 4-10)."""

    condition_id: int
    dose_no: int
    reason: Literal["meal_unknown", "timing_unknown", "meal_skipped"]
    timing: str | None  # 지금 저장된 값
    offset_min: int | None


class ScheduleCheckItem(BaseModel):
    """복용 조건 확인이 필요한 약(dose_schedules.status = needs_check). 오늘만, 복용 중인 약만."""

    prescription_id: int
    prescription_item_id: int
    drug_name: str
    dose_text: str
    condition_summary: str
    schedule_status: Literal["needs_check"] = "needs_check"
    # 회차 사유 중 timing_unknown → meal_unknown → meal_skipped 순(drug_reason())
    reason: Literal["meal_unknown", "timing_unknown", "meal_skipped"]
    # meal_unknown·meal_skipped만. timing_unknown은 칸 자체를 내려주지 않음(명세 4장 예시)
    conditions: list[CheckCondition] | None = Field(default=None, exclude_if=lambda v: v is None)


class DaySummary(BaseModel):
    """그날 필요시 약을 뺀 복용 기록 수. PATCH /intakes 응답도 같은 모양."""

    log_date: date
    done_count: int  # taken 수
    total_count: int


class Flower(BaseModel):
    """그날 daily_flowers 행이 있는지. 피우기·지우기 판정은 judge_flower()(재경님)."""

    bloomed: bool


class DailyIntakes(BaseModel):
    log_date: date
    is_editable: bool  # 오늘−3일 ~ 오늘
    uses_default_routine: bool  # 저장한 일과가 없으면 true(명세 4-10)
    slots: list[IntakeSlot]
    as_needed_items: list[AsNeededItem]
    schedule_check_items: list[ScheduleCheckItem]  # 지난 날짜면 빈 배열
    day_summary: DaySummary
    flower: Flower


class FlowerJudged(BaseModel):
    """judge_flower() 반환 (명세 4장). PATCH /intakes 응답의 flower 칸 모양과 같습니다."""

    bloomed: bool
    just_bloomed: bool


# ---- PATCH /intakes/{intake_id} (명세 4장) ----
class IntakeUpdateRequest(BaseModel):
    """체크(taken) 또는 체크 취소(pending). missed는 서버만 씁니다."""

    status: Literal["taken", "pending"]


class IntakeUpdated(BaseModel):
    intake_id: int
    status: Literal["taken", "pending", "missed"]  # 지난 날짜를 취소하면 missed
    taken_at: datetime | None  # 서버 시각(KST). 취소하면 null
    day_summary: DaySummary
    flower: FlowerJudged
