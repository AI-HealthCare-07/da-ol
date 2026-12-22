"""하루치 복용 기록 칸의 시각 수정 칸 (명세 4-10 '기존 API에 더하는 칸', REQ-MED-010).

칸 안의 약마다 schedule_id(그날 일과 종류의 시간표 행)와 is_adjusted. 홈 [시각 수정]이 이 schedule_id로 PATCH /dose-schedules를 부릅니다.
"""

from datetime import datetime, time, timedelta

from tortoise.contrib.test import TestCase

from app.models.enums import DayType
from app.models.prescriptions import DoseSchedule
from app.models.users import DailyRoutine, User
from app.tests.prescription import test_daily_intakes as daily
from app.tests.prescription.test_daily_intakes import KST, TODAY, drug_line


class IntakeScheduleFieldsTest(TestCase):
    # 처방 만들기·하루치 조회는 하루치 기록 테스트의 도우미를 그대로 씀(상속하면 그 테스트들이 다시 돌아서 빌려 씀)
    create = daily.DailyIntakesTest.create
    get = daily.DailyIntakesTest.get

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-intake-schedule", nickname="시각수정홈")

    async def test_weekday_row_and_adjusted(self):
        created = await self.create([drug_line("다올정")])
        rows = await DoseSchedule.filter(
            dose_condition__prescription_item__prescription_id=created.prescription_id
        ).prefetch_related("dose_condition")
        by_slot = {r.dose_condition.slot_no: r for r in rows}
        by_slot[1].adjusted_time = time(9, 0)
        await by_slot[1].save()

        result = await self.get(TODAY)

        items = [i for s in result.slots for i in s.items]
        assert [(i.schedule_id, i.is_adjusted) for i in items] == [
            (by_slot[1].id, True),
            (by_slot[2].id, False),
            (by_slot[3].id, False),
        ]

    async def test_weekend_uses_weekend_row(self):
        """주말 일과가 있으면 주말 칸은 weekend 행 id."""
        for day_type, wake, breakfast in ((DayType.WEEKDAY, 7, 8), (DayType.WEEKEND, 8, 9)):
            await DailyRoutine.create(
                user=self.user, day_type=day_type, wake_time=time(wake, 0), breakfast_time=time(breakfast, 0),
                lunch_time=time(12, 30), dinner_time=time(18, 30), sleep_time=time(23, 0),
            )  # fmt: skip
        created = await self.create([drug_line("다올정")])
        weekend_ids = await DoseSchedule.filter(
            dose_condition__prescription_item__prescription_id=created.prescription_id, day_type=DayType.WEEKEND
        ).values_list("id", flat=True)

        saturday = TODAY + timedelta(days=1)
        result = await self.get(saturday, now=datetime(2026, 11, 21, 10, 0, tzinfo=KST))

        ids = [i.schedule_id for s in result.slots for i in s.items]
        assert ids and set(ids) <= set(weekend_ids)
