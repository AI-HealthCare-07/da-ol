"""꽃 포인트 DB 테스트 (명세 7-H [내부] 꽃 포인트, REQ-MED-017·022·023).

judge_flower()가 꽃을 피우고 지울 때 포인트·내역·꽃 종류가 같이 움직이는지 봅니다.
"""

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import BackgroundTasks
from tortoise.contrib.test import TestCase
from tortoise.transactions import in_transaction

from app.core import config
from app.models.enums import IntakeStatus, PointReason
from app.models.garden import DailyFlower, FlowerType, GardenProfile, PointLog
from app.models.intake import IntakeLog
from app.models.users import User
from app.services.intake_service import judge_flower
from app.services.prescription_service import create_prescription

KST = config.TIMEZONE
REGISTERED = datetime(2026, 11, 20, 7, 0, tzinfo=KST)
TODAY = date(2026, 11, 20)
TOMORROW = TODAY + timedelta(days=1)

MORNING = {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}


def drug_line(name: str) -> dict[str, Any]:
    return {
        "drug_id": None,
        "drug_name": name,
        "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": 1,
        "total_days": 1,
        "dosage": {
            "parsed_by": "rule",
            "as_needed": False,
            "doses": [MORNING],
            "cycle": {"type": "daily", "start_date": TODAY.isoformat()},
        },
    }


class FlowerPointsTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-flower-points", nickname="정원사", is_profile_completed=True)
        async with in_transaction() as conn:
            await create_prescription(
                conn,
                self.user.id,
                {"drugs": [drug_line("다올정")]},
                source="ocr",
                background_tasks=BackgroundTasks(),
                now=REGISTERED,
            )

    async def set_taken(self, taken: bool) -> None:
        status = IntakeStatus.TAKEN if taken else IntakeStatus.PENDING
        await IntakeLog.filter(user_id=self.user.id, log_date=TODAY).update(status=status)

    async def judge(self, *, today: date = TODAY) -> None:
        async with in_transaction() as conn:
            await User.filter(id=self.user.id).using_db(conn).select_for_update().get()  # 부르는 쪽처럼 회원 행 잠금
            await judge_flower(conn, self.user.id, TODAY, today=today)

    async def balance(self) -> int:
        profile = await GardenProfile.get_or_none(user_id=self.user.id)
        return profile.point_balance if profile else 0

    async def logs(self) -> list[PointLog]:
        return await PointLog.filter(user_id=self.user.id).order_by("id")

    async def test_today_flower_gives_5_points_once(self) -> None:
        """오늘 꽃이 피면 5P와 flower_complete 내역 한 줄. 다시 판정해도 한 번만."""
        await self.set_taken(True)

        await self.judge()
        await self.judge()

        flower = await DailyFlower.get(user_id=self.user.id, log_date=TODAY)
        assert flower.points_awarded == 5
        assert await self.balance() == 5
        logs = await self.logs()
        assert [(log.reason, log.amount, log.balance_after, log.log_date) for log in logs] == [
            (PointReason.FLOWER_COMPLETE, 5, 5, TODAY)
        ]
        assert logs[0].daily_flower_id == flower.id  # type: ignore[attr-defined]

    async def test_wilting_takes_back_points_and_keeps_history(self) -> None:
        """꽃이 지면 받은 5P를 빼고 flower_cancel 내역. 꽃 행이 지워져도 앞 내역은 날짜와 함께 남는다."""
        await self.set_taken(True)
        await self.judge()
        await self.set_taken(False)

        await self.judge()

        assert not await DailyFlower.filter(user_id=self.user.id).exists()
        assert await self.balance() == 0
        logs = await self.logs()
        assert [(log.reason, log.amount, log.balance_after, log.log_date) for log in logs] == [
            (PointReason.FLOWER_COMPLETE, 5, 5, TODAY),
            (PointReason.FLOWER_CANCEL, -5, 0, TODAY),
        ]
        assert all(log.daily_flower_id is None for log in logs)  # type: ignore[attr-defined]

    async def test_past_day_flower_gives_no_points(self) -> None:
        """지난 날짜 수정으로 핀 꽃은 0P·내역 없음(REQ-MED-017 예외). 져도 빼지 않는다."""
        await self.set_taken(True)
        await self.judge(today=TOMORROW)

        flower = await DailyFlower.get(user_id=self.user.id, log_date=TODAY)
        assert flower.points_awarded == 0
        assert await self.balance() == 0
        assert await self.logs() == []

        await self.set_taken(False)
        await self.judge(today=TOMORROW)

        assert await self.balance() == 0
        assert await self.logs() == []

    async def test_balance_can_go_below_zero(self) -> None:
        """받은 포인트를 쓴 뒤 꽃이 지면 잔액이 음수가 된다(다시 받아 모으는 것 막기)."""
        await self.set_taken(True)
        await self.judge()
        await GardenProfile.filter(user_id=self.user.id).update(point_balance=0)  # 5P를 써 버림
        await self.set_taken(False)

        await self.judge()

        assert await self.balance() == -5

    async def test_flower_uses_next_flower_type_when_it_blooms(self) -> None:
        """필 때의 '다음에 키울 꽃'을 꽃 행에 적고, 나중에 바꿔도 이미 핀 꽃은 그대로."""
        tulip = await FlowerType.create(code="tulip", name="튤립", image_path="/flowers/tulip.svg", price_points=100)
        sunflower = await FlowerType.create(
            code="sunflower", name="해바라기", image_path="/flowers/sunflower.svg", price_points=200
        )
        await GardenProfile.create(user_id=self.user.id, next_flower_type_id=tulip.id)
        await self.set_taken(True)

        await self.judge()
        await GardenProfile.filter(user_id=self.user.id).update(next_flower_type_id=sunflower.id)
        await self.judge()

        flower = await DailyFlower.get(user_id=self.user.id, log_date=TODAY)
        assert flower.flower_type_id == tulip.id  # type: ignore[attr-defined]

    async def test_without_profile_flower_is_default(self) -> None:
        """'다음에 키울 꽃'을 고른 적이 없으면 기본 꽃(NULL)."""
        await self.set_taken(True)

        await self.judge()

        flower = await DailyFlower.get(user_id=self.user.id, log_date=TODAY)
        assert flower.flower_type_id is None  # type: ignore[attr-defined]
