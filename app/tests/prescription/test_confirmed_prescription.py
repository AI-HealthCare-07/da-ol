"""get_confirmed_prescription() DB 테스트. conftest의 테스트 DB를 씁니다(docker compose의 db가 켜져 있어야 함).

처방 데이터는 재경님 공용 테스트 처방(scripts/seed_data.json)의 Case 01·03·06을 그대로 넣어 확인합니다.
"""

import json
from datetime import date, time
from pathlib import Path

from tortoise.contrib.test import TestCase

from app.models.drugs import Drug
from app.models.enums import (
    CycleType,
    DayType,
    DoseConditionType,
    DrugDataSource,
    MealType,
    ParsedBy,
    PrescriptionSource,
    ScheduleStatus,
    TimeBasis,
)
from app.models.prescriptions import DoseCondition, DoseSchedule, Prescription, PrescriptionItem
from app.models.users import User
from app.services.prescription_query import PrescriptionNotFoundError, get_confirmed_prescription

SEED_PATH = Path(__file__).resolve().parents[3] / "scripts" / "seed_data.json"
SEED_CASES = {c["case_no"]: c for c in json.loads(SEED_PATH.read_text(encoding="utf-8"))["cases"]}


async def create_seed_prescription(user: User, case_no: int, drugs: dict[str, Drug] | None = None) -> Prescription:
    """seed_data.json의 확정 처방 1건을 넣습니다(scripts/seed.py와 같은 규칙, 복약 기록은 만들지 않음)."""
    case = SEED_CASES[case_no]
    prescribed = date.fromisoformat(case["prescribed_date"])
    prescription = await Prescription.create(
        user=user, source=PrescriptionSource.OCR, hospital_name=case["hospital_name"], prescribed_date=prescribed
    )
    for item in case["items"]:
        p_item = await PrescriptionItem.create(
            prescription=prescription,
            drug=(drugs or {}).get(item["item_seq"]),
            drug_name_raw=item["drug_name_raw"],
            dose_text=item["dose_text"],
            cycle_type=CycleType.DAILY,
            times_per_day=item.get("times_per_day"),
            start_date=prescribed,
            total_days=item["total_days"],
        )
        for cond in item["conditions"]:
            time_basis = TimeBasis(cond["time_basis"])
            condition = await DoseCondition.create(
                prescription_item=p_item,
                slot_no=cond["slot_no"],
                condition_type=DoseConditionType(cond["condition_type"]) if cond["condition_type"] else None,
                meal=MealType(cond["meal"]) if cond["meal"] else None,
                offset_minutes=cond.get("offset_minutes"),
                time_basis=time_basis,
                parsed_by=ParsedBy.RULE,
                user_confirmed=time_basis != TimeBasis.NEEDS_CHECK,
            )
            if cond["condition_type"] == "as_needed":
                continue  # 필요시 회차는 시간표 행을 만들지 않음(명세 4장)
            calc = cond.get("calculated_time")
            await DoseSchedule.create(
                dose_condition=condition,
                day_type=DayType.WEEKDAY,
                calculated_time=time.fromisoformat(calc) if calc else None,
                status=ScheduleStatus(cond["status"]),
            )
    return prescription


class GetConfirmedPrescriptionTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-confirmed-rx", nickname="처방조회테스터")
        self.other = await User.create(kakao_id="kakao-confirmed-rx-2", nickname="다른회원")
        self.amozaltan = await Drug.create(
            item_seq="TEST_1001",
            item_name="아모잘탄정5/50밀리그램",
            item_name_norm="아모잘탄정5/50mg",
            ingredient_name="암로디핀·로사르탄",
            data_fetched_at=date(2026, 11, 20),
            data_source=DrugDataSource.PERMIT,
            is_oral=True,
        )

    async def test_case01_normal(self):
        """Case 01: 매칭된 약은 공공데이터 이름, 안 된 약은 처방전 이름. 회차·시각·요약 문구."""
        rx = await create_seed_prescription(self.user, 1, {"SEED_1001": self.amozaltan})

        result = await get_confirmed_prescription(rx.id, user_id=self.user.id)

        assert result == {
            "prescription_id": rx.id,
            "user_id": self.user.id,
            "hospital_name": "다올내과의원",
            "prescribed_date": "2026-11-20",
            "drugs": [
                {
                    "prescription_item_id": result["drugs"][0]["prescription_item_id"],
                    "drug_id": self.amozaltan.id,
                    "drug_name": "아모잘탄정5/50밀리그램",
                    "drug_name_raw": "아모잘탄정 5/50mg",
                    "ingredient_name": "암로디핀·로사르탄",
                    "has_public_data": True,
                    "is_oral": True,
                    "dose_per_time": {"text": "1정", "min": 1.0, "max": 1.0, "unit": "정", "parsed": True},
                    "times_per_day": 1,
                    "total_days": 30,
                    "start_date": "2026-11-20",
                    "end_date": "2026-12-19",
                    "is_as_needed": False,
                    "schedule_status": "ok",
                    "condition_summary": "1일 1회 아침 식후 30분",
                    "doses": [
                        {
                            "condition_id": result["drugs"][0]["doses"][0]["condition_id"],
                            "dose_no": 1,
                            "timing": "after_meal",
                            "meal": "breakfast",
                            "offset_min": 30,
                            "dose_time": "08:30",
                            "schedule_status": "ok",
                            "reason": None,
                        }
                    ],
                },
                {
                    "prescription_item_id": result["drugs"][1]["prescription_item_id"],
                    "drug_id": None,
                    "drug_name": "리바로정 2mg",
                    "drug_name_raw": "리바로정 2mg",
                    "ingredient_name": None,
                    "has_public_data": False,
                    "is_oral": None,
                    "dose_per_time": {"text": "1정", "min": 1.0, "max": 1.0, "unit": "정", "parsed": True},
                    "times_per_day": 1,
                    "total_days": 30,
                    "start_date": "2026-11-20",
                    "end_date": "2026-12-19",
                    "is_as_needed": False,
                    "schedule_status": "ok",
                    "condition_summary": "1일 1회 저녁 식후 30분",
                    "doses": [
                        {
                            "condition_id": result["drugs"][1]["doses"][0]["condition_id"],
                            "dose_no": 1,
                            "timing": "after_meal",
                            "meal": "dinner",
                            "offset_min": 30,
                            "dose_time": "19:00",
                            "schedule_status": "ok",
                            "reason": None,
                        }
                    ],
                },
            ],
        }
        # 처방전 줄 순서(prescription_items.id 순)
        assert result["drugs"][0]["prescription_item_id"] < result["drugs"][1]["prescription_item_id"]

    async def test_case03_needs_check(self):
        """Case 03: 끼니가 안 적힌 1일 2회 → 회차 시각 없음, needs_check, timing_unknown."""
        rx = await create_seed_prescription(self.user, 3)

        nexium, mucosta = (await get_confirmed_prescription(rx.id))["drugs"]

        assert nexium["schedule_status"] == "needs_check"
        assert nexium["condition_summary"] == "복용 조건 확인 필요"
        assert [(d["dose_no"], d["dose_time"], d["schedule_status"], d["reason"]) for d in nexium["doses"]] == [
            (1, None, "needs_check", "timing_unknown"),
            (2, None, "needs_check", "timing_unknown"),
        ]
        assert mucosta["schedule_status"] == "ok"
        assert mucosta["condition_summary"] == "1일 3회 식후 30분"
        assert [d["dose_time"] for d in mucosta["doses"]] == ["08:30", "13:00", "19:00"]

    async def test_case06_as_needed(self):
        """Case 06: 필요시 약은 doses: [], schedule_status: None, 하루 최대 횟수가 없으면 '필요시'."""
        rx = await create_seed_prescription(self.user, 6)

        celebrex, tylenol = (await get_confirmed_prescription(rx.id))["drugs"]

        assert celebrex["condition_summary"] == "1일 2회 아침·저녁 식후 30분"
        assert celebrex["dose_per_time"]["unit"] == "캡슐"
        assert tylenol["is_as_needed"] is True
        assert tylenol["doses"] == []
        assert tylenol["schedule_status"] is None
        assert tylenol["times_per_day"] is None
        assert tylenol["condition_summary"] == "필요시"
        assert tylenol["end_date"] == "2026-11-26"  # 11/24 + 3일 - 1

    async def test_other_user_is_not_found(self):
        rx = await create_seed_prescription(self.user, 1)

        with self.assertRaises(PrescriptionNotFoundError):
            await get_confirmed_prescription(rx.id, user_id=self.other.id)

    async def test_missing_is_not_found(self):
        with self.assertRaises(PrescriptionNotFoundError):
            await get_confirmed_prescription(999_999)

    async def test_without_user_id_skips_owner_check(self):
        """백그라운드 작업(가이드 생성)은 user_id 없이 부릅니다."""
        rx = await create_seed_prescription(self.user, 1)

        result = await get_confirmed_prescription(rx.id)

        assert result["user_id"] == self.user.id

    async def test_result_is_json_ready(self):
        """가이드 프롬프트·검증 입력에 그대로 넣을 수 있어야 함(날짜·Decimal·enum 없음)."""
        rx = await create_seed_prescription(self.user, 3)

        json.dumps(await get_confirmed_prescription(rx.id), ensure_ascii=False)

    async def test_does_not_change_db(self):
        rx = await create_seed_prescription(self.user, 6)
        before = await Prescription.get(id=rx.id)

        await get_confirmed_prescription(rx.id)

        after = await Prescription.get(id=rx.id)
        assert after.updated_at == before.updated_at
