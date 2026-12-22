"""PATCH·DELETE /prescriptions/{prescription_id} (명세 4-11, REQ-MED-004): 처방 수정·삭제.

동작은 서비스 함수에 now를 넘겨 확인하고, API 테스트는 응답 모양·에러 코드만 봅니다.
처방은 create_prescription()으로 실제와 같이 만듭니다(docker compose의 db가 켜져 있어야 함).
기본 일과: 아침 08:00 · 점심 12:30 · 저녁 18:30 → 식후 30분 약은 08:30 · 13:00 · 19:00.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.dtos.prescription import PrescriptionUpdateRequest
from app.main import app
from app.models.enums import DayType, IntakeStatus, QuestionReason, QuestionSource, QuestionTarget, SignupType
from app.models.garden import DailyFlower
from app.models.guides import Guide
from app.models.intake import IntakeLog
from app.models.prescriptions import DoseCondition, DoseSchedule, Prescription, PrescriptionItem
from app.models.users import DailyRoutine, User
from app.models.visit_questions import VisitQuestion
from app.services.prescription_edit_service import delete_prescription, update_prescription
from app.services.prescription_query import PrescriptionItemNotFoundError, PrescriptionNotFoundError
from app.services.prescription_service import PrescriptionValidationError, create_prescription
from app.services.visit_question_service import _encrypt_sensitive_text, add_auto_question

KST = config.TIMEZONE
URL = "/api/v1/prescriptions"
START = date(2026, 11, 20)  # 금요일
REGISTERED = datetime(2026, 11, 20, 6, 0, tzinfo=KST)
MORNING = datetime(2026, 11, 20, 7, 0, tzinfo=KST)  # 아침 회차(08:30) 전
LATE_MORNING = datetime(2026, 11, 20, 10, 0, tzinfo=KST)  # 아침 회차가 지난 뒤

THREE_MEALS = [
    {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
    {"dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30},
    {"dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
]


def line(doses: list[dict[str, Any]], *, start: date = START, total_days: int = 5) -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": "수정약",
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": len(doses),
        "total_days": total_days,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": False,
            "doses": doses,
            "cycle": {"type": "daily", "start_date": start.isoformat()},
        },
    }


class PrescriptionEditTestBase(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="7201", nickname="처방수정", is_profile_completed=True)
        self.other = await User.create(kakao_id="7202", nickname="다른회원", is_profile_completed=True)

    async def create(
        self, lines: list[dict[str, Any]] | None = None, *, now: datetime = REGISTERED, user: User | None = None, **info
    ) -> int:
        """처방을 만들고 처방 id를 돌려줍니다. 병원명·처방일·메모(info)는 만든 뒤 바로 넣습니다(메모는 직접 입력만 받음)."""
        async with in_transaction() as conn:
            created = await create_prescription(
                conn, (user or self.user).id, {"drugs": lines or [line(THREE_MEALS)]},
                source="ocr", background_tasks=BackgroundTasks(), now=now,
            )  # fmt: skip
        if info:
            await Prescription.filter(id=created.prescription_id).update(**info)
        return created.prescription_id

    async def update(self, prescription_id: int, body: dict[str, Any], *, now: datetime = MORNING):
        req = PrescriptionUpdateRequest.model_validate(body)
        return await update_prescription(self.user.id, prescription_id, req, now=now)


class TestUpdatePrescriptionInfo(PrescriptionEditTestBase):
    async def test_updates_only_sent_fields(self):
        rx_id = await self.create(hospital_name="옛병원", prescribed_date=START, memo="옛메모")

        await self.update(rx_id, {"memo": "혈압약 용량 바뀜"})

        rx = await Prescription.get(id=rx_id)
        assert (rx.hospital_name, rx.prescribed_date, rx.memo) == ("옛병원", START, "혈압약 용량 바뀜")

    async def test_null_clears_and_start_date_stays(self):
        rx_id = await self.create(hospital_name="옛병원", prescribed_date=START, memo="옛메모")

        await self.update(rx_id, {"hospital_name": None, "prescribed_date": None, "memo": None})

        rx = await Prescription.get(id=rx_id).prefetch_related("items")
        assert (rx.hospital_name, rx.prescribed_date, rx.memo) == (None, None, None)
        assert rx.items[0].start_date == START  # 처방일을 바꿔도 약의 시작일은 그대로(기록이 밀리지 않게)

    async def test_trims_and_blank_becomes_null_like_post(self):
        # POST /prescriptions와 같이 앞뒤 공백을 지우고, 빈 글자면 null
        rx_id = await self.create(hospital_name="옛병원", memo="옛메모")

        await self.update(rx_id, {"hospital_name": "  다올내과의원 ", "memo": "   "})

        rx = await Prescription.get(id=rx_id)
        assert (rx.hospital_name, rx.memo) == ("다올내과의원", None)


class TestUpdatePrescriptionNotFound(PrescriptionEditTestBase):
    async def test_missing_prescription(self):
        with self.assertRaises(PrescriptionNotFoundError):
            await self.update(999999, {"memo": "메모"})

    async def test_other_users_prescription(self):
        rx_id = await self.create(user=self.other, memo="남의 메모")

        with self.assertRaises(PrescriptionNotFoundError):
            await self.update(rx_id, {"memo": "메모"})

        assert (await Prescription.get(id=rx_id)).memo == "남의 메모"

    async def test_item_of_another_prescription_changes_nothing(self):
        rx_id = await self.create(memo="옛메모")
        other_rx = await Prescription.get(id=await self.create()).prefetch_related("items")

        with self.assertRaises(PrescriptionItemNotFoundError):
            await self.update(
                rx_id, {"memo": "새메모", "items": [{"prescription_item_id": other_rx.items[0].id, "total_days": 7}]}
            )

        assert (await Prescription.get(id=rx_id)).memo == "옛메모"  # 한 트랜잭션이라 처방 정보도 안 바뀜


class TestUpdatePrescriptionValidation(PrescriptionEditTestBase):
    async def item_id(self, rx_id: int) -> int:
        return (await Prescription.get(id=rx_id).prefetch_related("items")).items[0].id

    async def assert_invalid(self, rx_id: int, body: dict[str, Any], fields: dict[str, str]) -> None:
        with self.assertRaises(PrescriptionValidationError) as ctx:
            await self.update(rx_id, body)
        assert ctx.exception.fields == fields

    async def test_empty_body_and_only_empty_items(self):
        rx_id = await self.create()

        await self.assert_invalid(rx_id, {}, {"body": "고칠 내용을 보내 주세요"})
        await self.assert_invalid(rx_id, {"items": []}, {"body": "고칠 내용을 보내 주세요"})
        await self.assert_invalid(rx_id, {"unknown": 1}, {"body": "고칠 내용을 보내 주세요"})
        item_id = await self.item_id(rx_id)  # 약 id만 보내면 그 약을 막음(#336 설아 리뷰 2번)
        await self.assert_invalid(
            rx_id, {"items": [{"prescription_item_id": item_id}]}, {"items[0]": "고칠 내용을 보내 주세요"}
        )

    async def test_lengths_and_ranges_collect_all_fields(self):
        rx_id = await self.create(memo="옛메모")
        item_id = await self.item_id(rx_id)

        await self.assert_invalid(
            rx_id,
            {
                "hospital_name": "가" * 101,
                "memo": "가" * 501,
                "items": [{"prescription_item_id": item_id, "dose_per_time": {"text": "가" * 51}, "total_days": 366}],
            },
            {
                "hospital_name": "병원 이름은 100자까지 입력할 수 있어요",
                "memo": "메모는 500자까지 입력할 수 있어요",
                "items[0].dose_per_time.text": "1회 용량은 50자까지 입력할 수 있어요",
                "items[0].total_days": "복용 일수는 1~365일로 입력해 주세요",
            },
        )
        assert (await Prescription.get(id=rx_id)).memo == "옛메모"

    async def test_blank_text_null_values_and_zero_days(self):
        rx_id = await self.create()
        item_id = await self.item_id(rx_id)

        await self.assert_invalid(
            rx_id,
            {"items": [{"prescription_item_id": item_id, "dose_per_time": {"text": "  "}, "total_days": 0}]},
            {
                "items[0].dose_per_time.text": "1회 용량을 입력해 주세요",
                "items[0].total_days": "복용 일수는 1~365일로 입력해 주세요",
            },
        )
        await self.assert_invalid(  # null은 지우는 값이 아니라 빈 값(1회 용량·복용 일수는 꼭 있어야 함)
            rx_id,
            {"items": [{"prescription_item_id": item_id, "dose_per_time": None, "total_days": None}]},
            {
                "items[0].dose_per_time.text": "1회 용량을 입력해 주세요",
                "items[0].total_days": "복용 일수는 1~365일로 입력해 주세요",
            },
        )

    async def test_same_item_twice(self):
        rx_id = await self.create()
        item_id = await self.item_id(rx_id)

        await self.assert_invalid(
            rx_id,
            {
                "items": [
                    {"prescription_item_id": item_id, "total_days": 7},
                    {"prescription_item_id": item_id, "total_days": 8},
                ]
            },
            {"items[1].prescription_item_id": "같은 약이 두 번 있어요"},
        )


class TestUpdateDoseText(PrescriptionEditTestBase):
    async def item(self, rx_id: int) -> PrescriptionItem:
        return (await Prescription.get(id=rx_id).prefetch_related("items")).items[0]

    async def logs(self, item_id: int) -> dict[tuple[date, time], tuple[int, str, IntakeStatus]]:
        rows = await IntakeLog.filter(prescription_item_id=item_id)
        return {(r.log_date, r.scheduled_time): (r.id, r.dose_text, r.status) for r in rows}

    async def test_changes_item_and_future_pending_logs_only(self):
        rx_id = await self.create()
        item = await self.item(rx_id)
        await IntakeLog.filter(prescription_item_id=item.id, log_date=START, scheduled_time=time(13, 0)).update(
            status=IntakeStatus.TAKEN
        )  # 점심을 미리 체크함
        before = await self.logs(item.id)

        await self.update(
            rx_id,
            {"items": [{"prescription_item_id": item.id, "dose_per_time": {"text": " 1/2정 "}}]},
            now=LATE_MORNING,
        )

        saved = await PrescriptionItem.get(id=item.id)
        assert (saved.dose_text, saved.dose_amount, saved.dose_unit) == ("1/2정", Decimal("0.5"), "정")
        after = await self.logs(item.id)
        assert {k: v[0] for k, v in after.items()} == {k: v[0] for k, v in before.items()}  # 기록을 새로 만들지 않음
        assert after[(START, time(8, 30))][1:] == ("1정", IntakeStatus.PENDING)  # 이미 지난 칸은 스냅샷 그대로
        assert after[(START, time(13, 0))][1:] == ("1정", IntakeStatus.TAKEN)  # 먹은 칸도 그대로
        assert after[(START, time(19, 0))][1] == "1/2정"  # 오늘 아직 안 지난 칸
        assert {v[1] for (d, _), v in after.items() if d > START} == {"1/2정"}  # 내일부터 모두

    async def test_unparsed_text_clears_amount_and_unit(self):
        rx_id = await self.create()
        item = await self.item(rx_id)

        await self.update(rx_id, {"items": [{"prescription_item_id": item.id, "dose_per_time": {"text": "적당량"}}]})

        saved = await PrescriptionItem.get(id=item.id)
        assert (saved.dose_text, saved.dose_amount, saved.dose_unit) == ("적당량", None, None)

    async def test_text_only_does_not_rejudge_flower(self):
        # 오늘 기록 상태가 바뀌지 않으니 꽃을 다시 판정하지 않음(4-11 처리 순서 5, 포인트도 그대로)
        rx_id = await self.create()
        item = await self.item(rx_id)
        await DailyFlower.create(user=self.user, log_date=START)

        await self.update(rx_id, {"items": [{"prescription_item_id": item.id, "dose_per_time": {"text": "2정"}}]})

        assert await DailyFlower.filter(user_id=self.user.id, log_date=START).exists()


class TotalDaysTestBase(PrescriptionEditTestBase):
    async def item(self, rx_id: int) -> PrescriptionItem:
        return (await Prescription.get(id=rx_id).prefetch_related("items")).items[0]

    async def logs(self, item_id: int) -> list[tuple[date, time, IntakeStatus]]:
        rows = await IntakeLog.filter(prescription_item_id=item_id).order_by("log_date", "scheduled_time")
        return [(r.log_date, r.scheduled_time, r.status) for r in rows]

    async def extend(self, rx_id: int, item_id: int, total_days: int, now: datetime = MORNING):
        await self.update(rx_id, {"items": [{"prescription_item_id": item_id, "total_days": total_days}]}, now=now)


class TestExtendTotalDays(TotalDaysTestBase):
    async def test_adds_logs_for_added_days_and_keeps_taken(self):
        rx_id = await self.create()  # 11/20~11/24, 하루 세 번
        item = await self.item(rx_id)
        await IntakeLog.filter(prescription_item_id=item.id, log_date=START, scheduled_time=time(8, 30)).update(
            status=IntakeStatus.TAKEN
        )

        await self.extend(rx_id, item.id, 7, now=LATE_MORNING)

        assert (await PrescriptionItem.get(id=item.id)).total_days == 7
        logs = await self.logs(item.id)
        assert sorted({d for d, _, _ in logs}) == [START + timedelta(days=n) for n in range(7)]  # 11/26까지
        assert len(logs) == 21
        assert (START, time(8, 30), IntakeStatus.TAKEN) in logs  # 먹은 기록은 그대로

    async def test_ended_drug_starts_again_from_now_without_backfill(self):
        rx_id = await self.create([line(THREE_MEALS, start=date(2026, 11, 10), total_days=5)])  # 11/14에 끝남
        item = await self.item(rx_id)
        before = await self.logs(item.id)

        await self.extend(rx_id, item.id, 15)  # 11/24까지 → 다시 복용 중

        added = [log for log in await self.logs(item.id) if log not in before]
        assert added[0] == (START, time(8, 30), IntakeStatus.PENDING)  # 지금(11/20 07:00)부터
        assert min(d for d, _, _ in added) == START  # 11/15~11/19는 채우지 않음
        assert max(d for d, _, _ in added) == date(2026, 11, 24)

    async def test_needs_check_drug_gets_no_logs_when_extended(self):
        """끼니를 모르는 회차가 있는 약은 기록이 없고, 늘려도 만들지 않음(회원이 고른 뒤 recalculate_schedule()이 만듦, 4-11)."""
        meal_unknown = {"dose_no": 1, "meal": None, "timing": "after_meal", "offset_min": 30}
        rx_id = await self.create([line([meal_unknown, THREE_MEALS[2] | {"dose_no": 2}])])
        item = await self.item(rx_id)
        assert await self.logs(item.id) == []

        await self.extend(rx_id, item.id, 7)

        assert (await PrescriptionItem.get(id=item.id)).total_days == 7
        assert await self.logs(item.id) == []

    async def test_rejudges_todays_flower(self):
        """오늘 약을 다 먹어 꽃이 핀 뒤 끝난 약을 늘려 오늘 기록이 생기면 꽃이 짐(4-11, 오늘 = routine_day)."""
        taking = await self.item(await self.create())  # 11/20~11/24
        await IntakeLog.filter(prescription_item_id=taking.id, log_date=START).update(status=IntakeStatus.TAKEN)
        await DailyFlower.create(user=self.user, log_date=START)
        ended_rx = await self.create([line(THREE_MEALS, start=date(2026, 11, 10), total_days=5)])  # 11/14에 끝남
        ended = await self.item(ended_rx)

        await self.extend(ended_rx, ended.id, 15)  # 11/24까지 → 오늘 08:30부터 기록이 생김

        assert not await DailyFlower.filter(user=self.user, log_date=START).exists()

    async def test_ended_drug_uses_current_routine(self):
        # 약이 끝난 뒤 일과를 바꾸면 그 약의 시간표는 다시 계산되지 않음(PUT은 복용 중인 약만) → 늘릴 때 다시 계산
        rx_id = await self.create([line(THREE_MEALS, start=date(2026, 11, 10), total_days=5)])
        item = await self.item(rx_id)
        await DailyRoutine.create(
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 30), breakfast_time=time(9, 0),
            lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip

        await self.extend(rx_id, item.id, 15)

        today = [at for d, at, _ in await self.logs(item.id) if d == START]
        assert today == [time(9, 30), time(13, 0), time(19, 0)]  # 아침 식후 30분이 지금 일과로 09:30

    async def test_ended_drug_same_time_by_current_routine_is_422(self):
        doses = [
            {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 60},
            {"dose_no": 2, "meal": "lunch", "timing": "before_meal", "offset_min": 60},
        ]
        rx_id = await self.create([line(doses, start=date(2026, 11, 10), total_days=5)])
        item = await self.item(rx_id)
        await DailyRoutine.create(  # 아침 09:00 + 60분 = 점심 11:00 − 60분 = 10:00
            user=self.user, day_type=DayType.WEEKDAY, wake_time=time(7, 30), breakfast_time=time(9, 0),
            lunch_time=time(11, 0), dinner_time=time(18, 30), sleep_time=time(23, 0),
        )  # fmt: skip

        with self.assertRaises(PrescriptionValidationError) as ctx:
            await self.extend(rx_id, item.id, 15)

        assert ctx.exception.fields == {"items[0].total_days": "생활 일과로 계산하면 다른 회차와 복용 시각이 겹쳐요"}
        assert (await PrescriptionItem.get(id=item.id)).total_days == 5  # 한 트랜잭션이라 그대로

    async def test_ended_drug_extended_but_still_ended_is_422(self):
        # 늘렸는데 새 종료일이 아직 오늘보다 앞이면 '줄일 수 없어요'가 아닌 문구(#336 설아 리뷰 1번)
        rx_id = await self.create()  # 11/20~11/24
        item = await self.item(rx_id)
        before = await self.logs(item.id)

        with self.assertRaises(PrescriptionValidationError) as ctx:
            await self.extend(rx_id, item.id, 7, now=datetime(2026, 12, 1, 10, 0, tzinfo=KST))  # 11/26까지 < 12/1

        assert ctx.exception.fields == {"items[0].total_days": "오늘 이전에 끝나게 바꿀 수 없어요"}
        assert (await PrescriptionItem.get(id=item.id)).total_days == 5
        assert await self.logs(item.id) == before


class TestShortenTotalDays(TotalDaysTestBase):
    async def test_removes_pending_after_new_end(self):
        rx_id = await self.create()  # 11/20~11/24
        item = await self.item(rx_id)

        await self.extend(rx_id, item.id, 3, now=LATE_MORNING)  # 11/22까지

        assert sorted({d for d, _, _ in await self.logs(item.id)}) == [START + timedelta(days=n) for n in range(3)]

    async def test_new_end_before_today_is_422_and_changes_nothing(self):
        rx_id = await self.create([line(THREE_MEALS, start=date(2026, 11, 18))])  # 11/18~11/22
        item = await self.item(rx_id)
        before = await self.logs(item.id)

        with self.assertRaises(PrescriptionValidationError) as ctx:
            await self.extend(rx_id, item.id, 2)  # 11/19까지 → 오늘(11/20)보다 앞

        assert ctx.exception.fields == {"items[0].total_days": "오늘 이전에 끝나게 바꿀 수 없어요"}
        assert (await PrescriptionItem.get(id=item.id)).total_days == 5
        assert await self.logs(item.id) == before

        await self.extend(rx_id, item.id, 3)  # 오늘까지는 됨
        assert max(d for d, _, _ in await self.logs(item.id)) == START

    async def test_ended_drug_same_days_is_not_checked(self):
        # 끝난 처방의 용량 문구만 고칠 때 화면이 같은 복용 일수를 함께 보내도 막지 않음(#294 설아 리뷰)
        rx_id = await self.create([line(THREE_MEALS, start=date(2026, 11, 10))])  # 11/14에 끝남
        item = await self.item(rx_id)

        await self.update(
            rx_id, {"items": [{"prescription_item_id": item.id, "dose_per_time": {"text": "2정"}, "total_days": 5}]}
        )

        assert (await PrescriptionItem.get(id=item.id)).dose_text == "2정"
        with self.assertRaises(PrescriptionValidationError):
            await self.extend(rx_id, item.id, 4)  # 바꾸면 검사(11/13 < 오늘)

    async def test_today_is_routine_day_after_midnight(self):
        # 11/21 00:30은 일과 기준으로 아직 11/20(경계 03:00) → 11/20까지로 줄여도 됨
        rx_id = await self.create([line(THREE_MEALS, start=date(2026, 11, 18))])
        item = await self.item(rx_id)

        await self.extend(rx_id, item.id, 3, now=datetime(2026, 11, 21, 0, 30, tzinfo=KST))

        assert (await PrescriptionItem.get(id=item.id)).total_days == 3


class TestPatchPrescriptionApi(PrescriptionEditTestBase):
    async def patch(self, prescription_id: int, body: Any, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.patch(
                f"{URL}/{prescription_id}", json=body, headers={"Authorization": f"Bearer {token}"}
            )

    async def test_200_returns_detail_shape(self):
        now = datetime.now(tz=KST)
        rx_id = await self.create(
            [line(THREE_MEALS, start=now.date() - timedelta(days=1), total_days=10)], now=now, hospital_name="옛병원"
        )

        response = await self.patch(rx_id, {"hospital_name": "다올내과의원"})

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["prescription_id"] == rx_id
        assert data["hospital_name"] == "다올내과의원"
        assert len(data["items"]) == 1  # GET /prescriptions/{prescription_id}와 같은 형식

    async def test_404_missing_prescription_and_item(self):
        response = await self.patch(999999, {"memo": "메모"})
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"

        rx_id = await self.create()
        response = await self.patch(rx_id, {"items": [{"prescription_item_id": 999999, "total_days": 7}]})
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"

    async def test_422_fields(self):
        rx_id = await self.create()
        item_id = (await Prescription.get(id=rx_id).prefetch_related("items")).items[0].id

        response = await self.patch(rx_id, {})
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["fields"] == {"body": "고칠 내용을 보내 주세요"}

        response = await self.patch(rx_id, {"items": [{"prescription_item_id": item_id, "dose_per_time": {}}]})
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["fields"] == {"items[0].dose_per_time.text": "필수 항목이에요"}

        response = await self.patch(rx_id, {"prescribed_date": "12월 14일"})
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert response.json()["fields"] == {"prescribed_date": "날짜 형식이 맞지 않아요"}


class TestDeletePrescription(PrescriptionEditTestBase):
    async def delete(self, prescription_id: int, *, user: User | None = None, now: datetime = MORNING) -> None:
        await delete_prescription((user or self.user).id, prescription_id, now=now)

    async def test_deletes_prescription_and_everything_under_it(self):
        """처방을 지우면 약·조건·시간표·복용 기록(지난 것 포함)·가이드가 함께 지워짐(4-11 처리 순서 3, CASCADE)."""
        rx_id = await self.create()
        item_ids = [i.id for i in await PrescriptionItem.filter(prescription_id=rx_id)]
        await IntakeLog.filter(prescription_item_id__in=item_ids, log_date=START).update(status=IntakeStatus.TAKEN)
        assert await Guide.filter(prescription_id=rx_id).exists()  # 등록 때 만든 가이드

        await self.delete(rx_id)

        assert not await Prescription.filter(id=rx_id).exists()
        assert not await PrescriptionItem.filter(id__in=item_ids).exists()
        assert not await DoseCondition.filter(prescription_item_id__in=item_ids).exists()
        assert not await DoseSchedule.filter(dose_condition__prescription_item_id__in=item_ids).exists()
        assert not await IntakeLog.filter(prescription_item_id__in=item_ids).exists()
        assert not await Guide.filter(prescription_id=rx_id).exists()

    async def test_continued_item_keeps_and_link_is_cleared(self):
        """다른 처방에서 이어서 먹는 약은 남고 continued_from_item_id만 비워짐(4-11 처리 순서 4)."""
        old_rx = await self.create()
        new_rx = await self.create()
        old_item = await PrescriptionItem.get(prescription_id=old_rx)
        await PrescriptionItem.filter(prescription_id=new_rx).update(continued_from_item_id=old_item.id)

        await self.delete(old_rx)

        new_item = await PrescriptionItem.get(prescription_id=new_rx)
        assert new_item.continued_from_item_id is None  # type: ignore[attr-defined]

    async def test_unasked_auto_questions_go_and_others_stay_unlinked(self):
        """안 물어본 자동 질문은 지우고, 물어본 자동 질문·버튼·직접 질문은 남기고 처방·약 칸만 비움(4-11 처리 순서 2·4)."""
        rx_id = await self.create()
        item = await PrescriptionItem.get(prescription_id=rx_id)
        common = {
            "user_id": self.user.id,
            "prescription_id": rx_id,
            "prescription_item_id": item.id,
            "drug_name": "수정약",
        }
        unasked = await add_auto_question(None, reason=QuestionReason.DUR_WARNING, **common)
        asked = await add_auto_question(None, reason=QuestionReason.CONDITION_CHECK, **common)
        await VisitQuestion.filter(id=asked.id).update(is_asked=True)
        button = await VisitQuestion.create(
            user_id=self.user.id, prescription_id=rx_id, prescription_item_id=item.id,
            source=QuestionSource.BUTTON, reason=QuestionReason.VERIFY_FAILED,
            question_text=_encrypt_sensitive_text("수정약 주의사항 확인"), target=QuestionTarget.PHARMACY,
        )  # fmt: skip

        await self.delete(rx_id)

        assert not await VisitQuestion.filter(id=unasked.id).exists()
        left = await VisitQuestion.filter(id__in=[asked.id, button.id]).order_by("id")
        assert [(q.id, q.prescription_id, q.prescription_item_id) for q in left] == [  # type: ignore[attr-defined]
            (asked.id, None, None),
            (button.id, None, None),
        ]

    async def test_rejudges_todays_flower_and_keeps_past_flowers(self):
        """남은 오늘 기록이 다 먹은 것뿐이면 꽃이 핌. 지난 날 꽃은 그대로(4-11 처리 순서 5·비고)."""
        kept = await self.create()
        kept_item = await PrescriptionItem.get(prescription_id=kept)
        await IntakeLog.filter(prescription_item_id=kept_item.id, log_date=START).update(status=IntakeStatus.TAKEN)
        removed = await self.create([line(THREE_MEALS, start=date(2026, 11, 18))])  # 오늘 pending이 남아 꽃이 안 핌
        await DailyFlower.create(user=self.user, log_date=START - timedelta(days=1))

        await self.delete(removed)

        assert await DailyFlower.filter(user=self.user, log_date=START).exists()
        assert await DailyFlower.filter(user=self.user, log_date=START - timedelta(days=1)).exists()

    async def test_missing_or_other_members_prescription_is_404(self):
        others = await self.create(user=self.other)

        with self.assertRaises(PrescriptionNotFoundError):
            await self.delete(999999)
        with self.assertRaises(PrescriptionNotFoundError):
            await self.delete(others)
        assert await Prescription.filter(id=others).exists()  # 다른 회원 처방은 그대로


class TestDeletePrescriptionApi(PrescriptionEditTestBase):
    async def test_204_then_404(self):
        rx_id = await self.create()
        headers = {"Authorization": f"Bearer {AccessToken.for_user(self.user)}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            deleted = await client.delete(f"{URL}/{rx_id}", headers=headers)
            again = await client.delete(f"{URL}/{rx_id}", headers=headers)

        assert deleted.status_code == status.HTTP_204_NO_CONTENT
        assert deleted.content == b""
        assert again.status_code == status.HTTP_404_NOT_FOUND
        assert again.json()["code"] == "NOT_FOUND"

    async def test_demo_member_cannot_delete_but_can_edit(self):
        """데모 회원: 삭제는 403 DEMO_NOT_ALLOWED(만들고 지우기로 직접 입력 하루 3회를 넘기지 않게), 수정은 일반 회원과 같음(4장 데모 표)."""
        demo = await User.create(
            kakao_id="demo:rx-edit", nickname="체험회원", signup_type=SignupType.DEMO, is_profile_completed=True
        )
        now = datetime.now(tz=KST)
        rx_id = await self.create([line(THREE_MEALS, start=now.date(), total_days=5)], now=now, user=demo)
        headers = {"Authorization": f"Bearer {AccessToken.for_user(demo)}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            deleted = await client.delete(f"{URL}/{rx_id}", headers=headers)
            edited = await client.patch(f"{URL}/{rx_id}", json={"memo": "메모"}, headers=headers)

        assert deleted.status_code == status.HTTP_403_FORBIDDEN
        assert deleted.json()["code"] == "DEMO_NOT_ALLOWED"
        assert deleted.json()["message"] == "카카오로 시작하면 쓸 수 있어요"
        assert await Prescription.filter(id=rx_id).exists()
        assert edited.status_code == status.HTTP_200_OK
