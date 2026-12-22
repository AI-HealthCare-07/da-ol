"""홈 응답 모양 (명세 5장 GET /home?date=). 담당: 설아

`as_needed_items`·`schedule_check_items`·`day_summary`·`flower`·`is_editable`·`uses_default_routine`은
4장 `GET /intakes`(민정님 app/dtos/intake.py)와 칸 이름·값이 같고, 홈에만 필요한 값을 더합니다.
`slots`는 칸 모양은 같지만, 같은 끼니·식전/식후이고 30분 이내인 회차를 한 칸으로 다시 묶습니다(REQ-MED-009 묶음 규칙).
"""

import datetime as dt
from typing import Literal

from pydantic import BaseModel

from app.dtos.intake import AsNeededItem, DaySummary, Flower, IntakeSlot, ScheduleCheckItem

SlotStatus = Literal["done", "due", "late"]


class HomeSlot(IntakeSlot):
    """약통 칸 하나 = 4장 IntakeSlot을 같은 끼니·식전/식후, 30분 이내로 다시 묶은 것 + 칸 이름·상태(home_service.group_slots)."""

    slot_label: str | None  # 아침 식전 / 아침 식후 / … / 취침 전, 모르면 null(화면은 시각만)
    slot_status: SlotStatus  # done 모두 먹음 / due 먹을 차례 / late 시간 지남


class WeekDay(BaseModel):
    """요일 미니 약통 하루. 개수는 day_summary와 같은 기준(필요시 약 제외)."""

    date: dt.date
    done_count: int
    total_count: int  # 0이면 빈 동그라미
    bloomed: bool  # daily_flowers 행이 있는지


class NextDose(BaseModel):
    scheduled_time: str  # "19:00"
    slot_label: str | None


class GeneratingGuide(BaseModel):
    prescription_id: int
    hospital_name: str | None


class HomeFlower(Flower):
    """홈의 그날 꽃. 4장 Flower에 꽃 종류를 더함 (명세 5장 2차, MED-023)."""

    flower_code: str | None  # 핀 꽃의 flower_types.code. 안 피었거나 기본 꽃이면 None


class HomeResponse(BaseModel):
    date: dt.date
    is_today: bool
    is_editable: bool
    uses_default_routine: bool
    has_active_prescription: bool  # false면 빈 상태("처방전을 찍어 약을 등록해 보세요")
    week: list[WeekDay]  # 선택한 날짜와 상관없이 오늘이 든 주의 일요일 ~ 토요일
    day_summary: DaySummary
    flower: HomeFlower
    point_balance: int  # 지금 포인트 (홈 헤더, 명세 7-H). 음수일 수 있음
    next_dose: NextDose | None  # 오늘만. 지금 이후이고 done이 아닌 첫 칸
    slots: list[HomeSlot]
    as_needed_items: list[AsNeededItem]
    schedule_check_items: list[ScheduleCheckItem]  # 오늘만
    generating_guides: list[GeneratingGuide]  # 가이드 만드는 중인 처방(5분 넘게 멈춘 것은 뺌)
