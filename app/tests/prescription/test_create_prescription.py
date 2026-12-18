"""create_prescription() DB 테스트 (명세 4장). conftest의 테스트 DB를 씁니다(docker compose의 db가 켜져 있어야 함)."""

from datetime import date, datetime, time, timedelta
from typing import Any

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.exceptions import AppError, ErrorCode
from app.models.documents import MedicalDocument
from app.models.drugs import Drug
from app.models.enums import (
    DayType,
    DocumentStatus,
    DocumentType,
    DoseConditionType,
    DrugDataSource,
    GuideStatus,
    GuideType,
    QuestionReason,
    ScheduleStatus,
    TimeBasis,
)
from app.models.garden import DailyFlower
from app.models.guides import Guide
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, Prescription, PrescriptionItem
from app.models.users import DailyRoutine, User
from app.models.visit_questions import VisitQuestion
from app.services.prescription_service import PrescriptionValidationError, create_prescription

KST = config.TIMEZONE
NOW = datetime(2026, 11, 20, 18, 0, tzinfo=KST)  # 명세 예시: 11/20 18:00 등록


def drug_line(**kw: Any) -> dict[str, Any]:
    line: dict[str, Any] = {
        "drug_id": None,
        "drug_name": "다올정 10mg",
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": 3,
        "total_days": 3,
        "dosage": {
            "parsed_by": "user",
            "as_needed": False,
            "doses": [
                {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
                {"dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30},
                {"dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
            ],
            "cycle": {"type": "daily", "start_date": "2026-11-20"},
        },
    }
    line.update(kw)
    return line


def ocr_line(**kw: Any) -> dict[str, Any]:
    line = drug_line(**kw)
    line["dosage"]["parsed_by"] = "rule"
    return line


class CreatePrescriptionTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-rx", nickname="처방테스터")
        self.drug = await self.make_drug("200000001", "다올정 10밀리그램", is_oral=True)

    async def make_drug(self, item_seq: str, name: str, *, is_oral: bool | None) -> Drug:
        return await Drug.create(
            item_seq=item_seq, item_name=name, item_name_norm=name.replace(" ", ""), is_oral=is_oral,
            data_fetched_at=date(2026, 11, 1), data_source=DrugDataSource.EASY_DRUG,
        )  # fmt: skip

    async def create(
        self,
        drugs: list[dict[str, Any]],
        *,
        source: str = "manual",
        now: datetime = NOW,
        document_id: int | None = None,
        **body: Any,
    ):
        self.tasks = BackgroundTasks()
        async with in_transaction() as conn:
            return await create_prescription(
                conn, self.user.id, {"drugs": drugs, **body},
                source=source, background_tasks=self.tasks, now=now,  # type: ignore[arg-type]
                medical_document_id=document_id,
            )  # fmt: skip

    # ---- 명세 예시 -------------------------------------------------------------------
    async def test_spec_example_three_times_three_days(self):
        result = await self.create([drug_line(drug_id=self.drug.id)])

        # 18:00 등록 → 11/20 19:00 1개 + 11/21 3개 + 11/22 3개 = 7개
        assert result.intake_count == 7
        assert result.first_intake_at == datetime(2026, 11, 20, 19, 0, tzinfo=KST)
        assert result.conditions_to_confirm == []
        item = result.items[0]
        assert [s.dose_time for s in item.schedules] == ["08:30", "13:00", "19:00"]
        assert item.schedule_status == "ok" and item.end_date == date(2026, 11, 22)
        assert item.drug_name == "다올정 10밀리그램"  # 직접 입력은 검색 결과 이름으로 저장

        rx = await Prescription.get(id=result.prescription_id)
        assert rx.user_id == self.user.id and rx.source == "manual" and rx.status == "active"
        saved = await PrescriptionItem.get(id=item.prescription_item_id)
        assert saved.drug_id == self.drug.id and saved.drug_name_raw == "다올정 10밀리그램"
        assert saved.dose_text == "1정" and saved.dose_amount == 1 and saved.dose_unit == "정"
        assert saved.times_per_day == 3 and saved.total_days == 3 and saved.start_date == date(2026, 11, 20)

        conditions = await DoseCondition.filter(prescription_item_id=saved.id).order_by("slot_no")
        assert [(c.condition_type, c.meal, c.offset_minutes) for c in conditions] == [
            (DoseConditionType.AFTER_MEAL, "breakfast", 30),
            (DoseConditionType.AFTER_MEAL, "lunch", 30),
            (DoseConditionType.AFTER_MEAL, "dinner", 30),
        ]
        assert all(c.user_confirmed and c.time_basis == TimeBasis.PRESCRIPTION for c in conditions)
        schedules = await DoseSchedule.filter(dose_condition__prescription_item_id=saved.id).order_by("calculated_time")
        assert [(s.day_type, s.calculated_time, s.status) for s in schedules] == [
            ("weekday", time(8, 30), ScheduleStatus.OK),
            ("weekday", time(13, 0), ScheduleStatus.OK),
            ("weekday", time(19, 0), ScheduleStatus.OK),
        ]

        logs = await IntakeLog.filter(prescription_item_id=saved.id).order_by("log_date", "scheduled_time")
        assert [(log.log_date.day, log.scheduled_time) for log in logs] == [
            (20, time(19, 0)),
            (21, time(8, 30)), (21, time(13, 0)), (21, time(19, 0)),
            (22, time(8, 30)), (22, time(13, 0)), (22, time(19, 0)),
        ]  # fmt: skip
        assert all(log.status == "pending" and log.dose_text == "1정" and log.user_id == self.user.id for log in logs)

    async def test_past_start_date_skips_past_slots(self):
        # 시작일이 이틀 전이어도 지난 회차는 만들지 않고 종료일은 그대로(6장 합의)
        line = drug_line(total_days=3)
        line["dosage"]["cycle"]["start_date"] = "2026-11-18"
        result = await self.create([line])
        assert result.items[0].end_date == date(2026, 11, 20)
        assert result.intake_count == 1  # 11/20 19:00 하나

    async def test_registered_at_slot_time_includes_that_slot(self):
        result = await self.create([drug_line(total_days=1)], now=datetime(2026, 11, 20, 19, 0, tzinfo=KST))
        assert result.intake_count == 1

    async def test_bedtime_and_as_needed(self):
        bedtime = drug_line(times_per_day=1, drug_name="새싹캡슐")
        bedtime["dosage"]["doses"] = [{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}]
        syrup = drug_line(
            times_per_day=3,
            drug_name="햇살시럽",
            dose_per_time={"text": "", "min": 5, "max": 5, "unit": "mL", "parsed": True},
        )
        syrup["dosage"].update(as_needed=True, doses=[])

        result = await self.create([bedtime, syrup])

        b, s = result.items
        assert [x.dose_time for x in b.schedules] == ["23:00"] and b.schedule_status == "ok"
        assert s.is_as_needed and s.schedule_status is None and s.schedules == []
        assert s.dose_text == "5mL"  # 비운 text는 min + unit으로 채움
        cond = await DoseCondition.get(prescription_item_id=s.prescription_item_id)
        assert cond.slot_no == 1 and cond.condition_type == DoseConditionType.AS_NEEDED
        assert not await DoseSchedule.filter(dose_condition_id=cond.id).exists()
        assert not await IntakeLog.filter(prescription_item_id=s.prescription_item_id).exists()
        assert result.intake_count == 3  # 취침 전 11/20·21·22

    async def test_manual_memo_and_hospital(self):
        result = await self.create([drug_line()], hospital_name=" 다올내과 ", memo="아침에 먹기")
        rx = await Prescription.get(id=result.prescription_id)
        assert rx.hospital_name == "다올내과" and rx.memo == "아침에 먹기" and rx.document_id is None

    # ---- OCR 확정 경로 ------------------------------------------------------------------
    async def make_document(
        self, *, user_id: int | None = None, status: DocumentStatus = DocumentStatus.OCR_DONE, **kw: Any
    ) -> MedicalDocument:
        return await MedicalDocument.create(
            user_id=user_id or self.user.id, doc_type=DocumentType.PRESCRIPTION, status=status,
            image_delete_due_at=NOW + timedelta(hours=3), parsed_result="{}", masked_lines="[]", **kw,
        )  # fmt: skip

    async def test_ocr_confirm_marks_document_and_fills_meals(self):
        doc = await self.make_document()
        line = ocr_line(raw_text="다올정 1정 3회 3일", instruction_text="식후30분")
        for d in line["dosage"]["doses"]:
            d["meal"] = None  # 1일 3회 식후는 아침·점심·저녁으로 채움(확인 필요 아님)

        result = await self.create([line], source="ocr", document_id=doc.id, hospital_name="다올내과")

        assert result.conditions_to_confirm == [] and result.intake_count == 7
        rx = await Prescription.get(id=result.prescription_id)
        assert rx.source == "ocr" and rx.document_id == doc.id and rx.memo is None
        item = await PrescriptionItem.get(id=result.items[0].prescription_item_id)
        assert item.source_text == "다올정 1정 3회 3일" and item.drug_name_raw == "다올정 10mg"
        conditions = await DoseCondition.filter(prescription_item_id=item.id).order_by("slot_no")
        assert [c.meal for c in conditions] == ["breakfast", "lunch", "dinner"]
        assert all(c.source_phrase == "식후30분" and c.parsed_by == "rule" for c in conditions)

        doc = await MedicalDocument.get(id=doc.id)
        assert doc.status == DocumentStatus.CONFIRMED and doc.confirmed_at == NOW
        assert doc.parsed_result is None and doc.masked_lines is None

    async def test_ocr_unknown_conditions_need_check_and_no_logs(self):
        line = ocr_line(times_per_day=2)
        line["dosage"]["doses"] = [
            {"dose_no": 1, "meal": None, "timing": "after_meal", "offset_min": 30},  # 1일 2회 끼니 모름
            {"dose_no": 2, "meal": None, "timing": None, "offset_min": None},  # 조건 모름
        ]
        result = await self.create([line], source="ocr")

        item = result.items[0]
        assert item.schedule_status == "needs_check" and [s.dose_time for s in item.schedules] == [None, None]
        assert [(c.dose_no, c.reason) for c in result.conditions_to_confirm] == [
            (1, "meal_unknown"),
            (2, "timing_unknown"),
        ]
        assert result.intake_count == 0 and result.first_intake_at is None
        conditions = await DoseCondition.filter(prescription_item_id=item.prescription_item_id).order_by("slot_no")
        assert [(c.time_basis, c.user_confirmed) for c in conditions] == [
            (TimeBasis.NEEDS_CHECK, True),
            (TimeBasis.NEEDS_CHECK, False),
        ]
        schedules = await DoseSchedule.filter(dose_condition__prescription_item_id=item.prescription_item_id)
        assert {s.status for s in schedules} == {ScheduleStatus.NEEDS_CHECK}
        assert all(s.calculated_time is None for s in schedules)

    # ---- 회원 일과로 계산 (명세 4-10, 4장 create_prescription) ----
    async def routine(
        self, day_type: DayType, *, wake_time: time = time(6, 0), breakfast_time: time | None = time(7, 0)
    ) -> None:
        """점심 12:00 · 저녁 18:00 · 취침 23:00 고정, 기상·아침만 바꿈."""
        await DailyRoutine.create(
            user=self.user, day_type=day_type, wake_time=wake_time, breakfast_time=breakfast_time,
            lunch_time=time(12, 0), dinner_time=time(18, 0), sleep_time=time(23, 0),
        )  # fmt: skip

    async def logs_of(self, result) -> list[tuple[int, time]]:  # type: ignore[no-untyped-def]
        item_id = result.items[0].prescription_item_id
        logs = await IntakeLog.filter(prescription_item_id=item_id).order_by("log_date", "scheduled_time")
        return [(log.log_date.day, log.scheduled_time) for log in logs]

    async def test_member_weekday_routine_is_used(self):
        await self.routine(DayType.WEEKDAY)  # 아침 07:00 · 점심 12:00 · 저녁 18:00

        result = await self.create([drug_line()], now=datetime(2026, 11, 20, 6, 0, tzinfo=KST))

        assert [s.dose_time for s in result.items[0].schedules] == ["07:30", "12:30", "18:30"]
        assert (await self.logs_of(result))[:3] == [(20, time(7, 30)), (20, time(12, 30)), (20, time(18, 30))]

    async def test_weekend_routine_adds_weekend_rows_and_logs(self):
        await self.routine(DayType.WEEKDAY)
        await self.routine(DayType.WEEKEND, wake_time=time(9, 0), breakfast_time=time(10, 0))

        result = await self.create([drug_line()])  # 11/20(금) 18:00 ~ 11/22(일)

        item_id = result.items[0].prescription_item_id
        weekend = await DoseSchedule.filter(
            dose_condition__prescription_item_id=item_id, day_type=DayType.WEEKEND
        ).order_by("calculated_time")
        assert [s.calculated_time for s in weekend] == [time(10, 30), time(12, 30), time(18, 30)]
        logs = await self.logs_of(result)
        assert logs[0] == (20, time(18, 30))  # 금요일은 평일 일과
        assert (21, time(10, 30)) in logs and (21, time(7, 30)) not in logs  # 토요일은 주말 일과

    async def test_skipped_meal_dose_only_has_no_logs_and_is_not_to_confirm(self):
        """설아 디코 답 [2]: meal_skipped는 conditions_to_confirm에 넣지 않음(홈 schedule_check_items에만)."""
        await self.routine(DayType.WEEKDAY, breakfast_time=None)

        result = await self.create([drug_line()])

        item = result.items[0]
        assert result.conditions_to_confirm == []
        assert item.schedule_status == "needs_check"
        assert [s.dose_time for s in item.schedules] == [None, "12:30", "18:30"]
        logs = await self.logs_of(result)
        assert logs and all(at != time(7, 30) for _, at in logs) and (21, time(12, 30)) in logs
        conditions = await DoseCondition.filter(prescription_item_id=item.prescription_item_id)
        assert all(c.time_basis == TimeBasis.PRESCRIPTION for c in conditions)  # 조건은 처방대로, 일과 때문
        assert await VisitQuestion.filter(
            user_id=self.user.id, reason=QuestionReason.ROUTINE_CONFLICT,
            prescription_item_id=item.prescription_item_id, resolved_at__isnull=True,
        ).exists()  # fmt: skip

    async def test_meal_unknown_with_skipped_meal_keeps_first_phase_rule(self):
        await self.routine(DayType.WEEKDAY, breakfast_time=None)
        line = ocr_line(times_per_day=2)
        line["dosage"]["doses"] = [
            {"dose_no": 1, "meal": None, "timing": "after_meal", "offset_min": 30},  # 끼니 모름
            {"dose_no": 2, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},  # 아침 안 먹음
        ]

        result = await self.create([line], source="ocr")

        assert [(c.dose_no, c.reason) for c in result.conditions_to_confirm] == [(1, "meal_unknown")]
        assert result.intake_count == 0

    async def test_same_time_by_member_routine_is_422_and_nothing_saved(self):
        """12/17 민정 결정: 회원 일과로 같은 약 두 회차가 같은 시각이면 등록을 막음(intake_logs unique, PUT과 같은 생각)."""
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(10, 0), breakfast_time=time(11, 0),
            lunch_time=time(12, 0), dinner_time=time(18, 0), sleep_time=time(23, 0),
        )  # fmt: skip
        line = drug_line(times_per_day=2)
        line["dosage"]["doses"] = [
            {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},  # 11:30
            {"dose_no": 2, "meal": "lunch", "timing": "before_meal", "offset_min": 30},  # 11:30
        ]

        with self.assertRaises(PrescriptionValidationError) as caught:
            await self.create([drug_line(), line])

        assert caught.exception.fields == {
            "drugs[1].dosage.doses[1].meal": "생활 일과로 계산하면 다른 회차와 복용 시각이 겹쳐요"
        }
        assert not await Prescription.filter(user_id=self.user.id).exists()

    async def test_ocr_ended_prescription_is_saved_without_logs(self):
        line = ocr_line(total_days=1)
        line["dosage"]["cycle"]["start_date"] = "2026-11-01"
        result = await self.create([line], source="ocr")
        assert result.intake_count == 0

    # ---- 가이드 (처리 순서 8, 7-7) ---------------------------------------------------------
    async def test_starts_two_guides_in_same_transaction(self):
        result = await self.create([drug_line(drug_id=self.drug.id)])

        assert set(result.guide_ids) == {"medication", "lifestyle"}
        guides = await Guide.filter(prescription_id=result.prescription_id).order_by("id")
        assert [(g.id, g.guide_type, g.status, g.user_id) for g in guides] == [
            (result.guide_ids["medication"], GuideType.MEDICATION, GuideStatus.GENERATING, self.user.id),
            (result.guide_ids["lifestyle"], GuideType.LIFESTYLE, GuideStatus.GENERATING, self.user.id),
        ]
        assert len(self.tasks.tasks) == 2  # 응답 뒤 실행될 생성 작업

    async def test_ocr_also_starts_guides(self):
        result = await self.create([ocr_line(drug_id=self.drug.id)], source="ocr")
        assert set(result.guide_ids) == {"medication", "lifestyle"}

    # ---- 에러 ----------------------------------------------------------------------------
    async def assert_nothing_saved(self):
        assert not await Prescription.filter(user_id=self.user.id).exists()
        assert not await Guide.filter(user_id=self.user.id).exists()  # 가이드 행도 안 남음
        assert self.tasks.tasks == []  # 가이드 생성 작업도 등록 안 됨

    async def test_validation_error_collects_all_drugs(self):
        with self.assertRaises(PrescriptionValidationError) as e:
            await self.create([drug_line(total_days=0), drug_line(drug_name="")])
        assert e.exception.fields == {
            "drugs[0].total_days": "복용 일수는 1~365일로 입력해 주세요",
            "drugs[1].drug_name": "약 이름을 입력해 주세요",
        }
        await self.assert_nothing_saved()

    async def test_empty_drugs(self):
        with self.assertRaises(PrescriptionValidationError) as e:
            await self.create([])
        assert e.exception.fields == {"drugs": "약을 1개 이상 입력해 주세요"}

    async def test_bad_dict_shape_becomes_validation_error(self):
        with self.assertRaises(PrescriptionValidationError) as e:
            await self.create([drug_line(total_days="abc")])
        assert "drugs[0].total_days" in e.exception.fields

    async def test_drug_not_found(self):
        with self.assertRaises(AppError) as e:
            await self.create([drug_line(drug_id=999_999)])
        assert e.exception.code == ErrorCode.DRUG_NOT_FOUND and e.exception.status_code == 422
        await self.assert_nothing_saved()

    async def test_not_oral_drug_rejected(self):
        patch = await self.make_drug("200000002", "다올패치", is_oral=False)
        unknown = await self.make_drug("200000003", "다올액", is_oral=None)  # 모르면 막지 않음
        with self.assertRaises(PrescriptionValidationError) as e:
            await self.create(
                [drug_line(drug_id=self.drug.id), drug_line(drug_id=patch.id), drug_line(drug_id=unknown.id)]
            )
        assert e.exception.fields == {"drugs[1].drug_id": "먹는 약만 등록할 수 있어요"}

    async def test_other_users_document_is_not_confirmed(self):
        other = await User.create(kakao_id="kakao-rx-other", nickname="다른회원")
        doc = await self.make_document(user_id=other.id)

        with self.assertRaises(AppError) as e:
            await self.create([ocr_line()], source="ocr", document_id=doc.id)

        assert e.exception.code == ErrorCode.DOCUMENT_NOT_READY and e.exception.status_code == 409
        await self.assert_nothing_saved()
        doc = await MedicalDocument.get(id=doc.id)
        assert doc.status == DocumentStatus.OCR_DONE and doc.confirmed_at is None

    async def test_already_confirmed_document_is_not_confirmed_again(self):
        first = NOW - timedelta(hours=1)
        doc = await self.make_document(status=DocumentStatus.CONFIRMED, confirmed_at=first)

        with self.assertRaises(AppError) as e:
            await self.create([ocr_line()], source="ocr", document_id=doc.id)

        assert e.exception.code == ErrorCode.DOCUMENT_NOT_READY
        await self.assert_nothing_saved()
        doc = await MedicalDocument.get(id=doc.id)
        assert doc.confirmed_at == first  # 확정 시각을 다시 쓰지 않음

    async def test_manual_already_ended(self):
        line = drug_line(total_days=3)
        line["dosage"]["cycle"]["start_date"] = "2026-11-17"  # 종료일 11/19 < 오늘 11/20
        with self.assertRaises(AppError) as e:
            await self.create([line])
        assert e.exception.code == ErrorCode.PRESCRIPTION_ALREADY_ENDED
        await self.assert_nothing_saved()


BEDTIME_ONLY = [{"dose_no": 1, "meal": None, "timing": "bedtime", "offset_min": None}]


class CreatePrescriptionRoutineDayTest(TestCase):
    """create_prescription()의 '오늘'은 회원 일과의 날짜 경계 기준(routine_today(), #304 설아 리뷰 3)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-rx-day", nickname="경계테스터")

    async def sleep_at(self, sleep: time) -> None:
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 0), breakfast_time=time(8, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=sleep,
        )  # fmt: skip

    async def create(self, line: dict[str, Any], *, now: datetime):
        async with in_transaction() as conn:
            return await create_prescription(
                conn, self.user.id, {"drugs": [line]}, source="manual", background_tasks=BackgroundTasks(), now=now
            )

    def bedtime_line(self, start: str, total_days: int = 3) -> dict[str, Any]:
        line = drug_line(times_per_day=1, total_days=total_days)
        line["dosage"]["doses"] = BEDTIME_ONLY
        line["dosage"]["cycle"]["start_date"] = start
        return line

    async def test_before_boundary_yesterday_drug_is_not_ended(self):
        """기본 일과 03:00 경계 전(11/21 01:00)이면 아직 11/20이라, 11/20에 끝나는 약도 등록됨."""
        await self.create(self.bedtime_line("2026-11-20", total_days=1), now=datetime(2026, 11, 21, 1, 0, tzinfo=KST))

        assert await Prescription.filter(user=self.user).count() == 1

    async def test_first_intake_at_uses_dose_datetime(self):
        """취침 00:30 회원이 11/20 20:00에 등록하면 첫 복용은 11/21 00:30(11/20의 하루)."""
        await self.sleep_at(time(0, 30))

        result = await self.create(self.bedtime_line("2026-11-20"), now=datetime(2026, 11, 20, 20, 0, tzinfo=KST))

        assert result.first_intake_at == datetime(2026, 11, 21, 0, 30, tzinfo=KST)

    async def test_flower_of_routine_today_is_judged(self):
        """11/21 01:00(아직 11/20의 하루)에 11/20 칸이 새로 생기면 11/20 꽃을 다시 판정해 지움."""
        await self.sleep_at(time(1, 30))  # 취침 01:30 → 11/20 칸은 11/21 01:30
        await DailyFlower.create(user=self.user, log_date=date(2026, 11, 20))

        await self.create(self.bedtime_line("2026-11-20"), now=datetime(2026, 11, 21, 1, 0, tzinfo=KST))

        assert not await DailyFlower.filter(user=self.user, log_date=date(2026, 11, 20)).exists()
