"""7-2-1 가이드 다시 만들기 (REQ-GUIDE-005 2차). 테스트 DB를 사용합니다.

처방 데이터는 공용 테스트 처방 `Case 01`을 `test_guide_apis.py`와 같은 함수로 생성합니다.
생성 작업은 가짜 함수로 대체해 등록 여부만 검증합니다(Claude 호출 방지).
"""

import asyncio
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch

from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase, TruncationTestCase

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import AttemptType, FeedbackRating, FeedbackTarget, GuideStatus, GuideType
from app.models.feedbacks import Feedback
from app.models.guides import Guide
from app.models.users import HealthProfile, User
from app.services.guide_query import GuideRegenLimitError, _load_guides, regenerate_guides
from app.tests.prescription.test_confirmed_prescription import create_seed_prescription

URL = "/api/v1/prescriptions"
COMPLETED_CONTENT = {"drugs": [], "sources": []}
TODAY = date(2026, 12, 14)


class GuideRegenerateTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="7101", nickname="다시만들기a1b2", is_profile_completed=True)
        self.rx = await create_seed_prescription(self.user, 1, {})

    async def request(self, method: str, path: str, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, path, headers={"Authorization": f"Bearer {token}"})

    async def make_guide(self, guide_type: GuideType, guide_status: GuideStatus, content=None, **values) -> Guide:
        return await Guide.create(
            user=self.user, prescription=self.rx, guide_type=guide_type, status=guide_status, content=content, **values
        )

    async def regenerate(self, user: User | None = None, today: date = TODAY):
        with (
            patch("app.services.guide_query.enqueue_guide", new=AsyncMock()) as run,
            patch("app.services.guide_query.kst_today", return_value=today),
        ):
            response = await self.request("POST", f"{URL}/{self.rx.id}/guides/regenerate", user=user)
        return response, run

    async def test_regenerate_restarts_both_guides(self):
        medication = await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT)
        lifestyle = await self.make_guide(GuideType.LIFESTYLE, GuideStatus.FAILED)

        response, _ = await self.regenerate()

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.json() == {
            "prescription_id": self.rx.id,
            "medication": {"guide_id": medication.id, "status": "generating"},
            "lifestyle": {"guide_id": lifestyle.id, "status": "generating"},
        }
        for guide_id in (medication.id, lifestyle.id):
            guide = await Guide.get(id=guide_id)
            assert guide.status == GuideStatus.GENERATING
            assert guide.content is None

    async def test_regenerate_enqueues_without_cache(self):
        """'다시 만들기'는 캐시를 거치지 않습니다(NFR-013, 명세 7-2-1)."""
        medication = await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT)
        lifestyle = await self.make_guide(GuideType.LIFESTYLE, GuideStatus.FAILED)

        _, run = await self.regenerate()

        assert run.await_count == 2
        run.assert_any_await(medication.id, use_cache=False, attempt_type=AttemptType.MANUAL_REGENERATE)
        run.assert_any_await(lifestyle.id, use_cache=False, attempt_type=AttemptType.MANUAL_REGENERATE)

    async def test_regenerate_counts_today(self):
        medication = await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT)
        await self.make_guide(GuideType.LIFESTYLE, GuideStatus.FAILED)

        await self.regenerate()

        guide = await Guide.get(id=medication.id)
        assert guide.regen_count == 1
        assert guide.regen_date == TODAY

    async def test_fourth_regenerate_same_day_is_429(self):
        medication = await self.make_guide(
            GuideType.MEDICATION,
            GuideStatus.COMPLETED,
            COMPLETED_CONTENT,
            regen_date=TODAY,
            regen_count=3,
        )
        await self.make_guide(GuideType.LIFESTYLE, GuideStatus.FAILED)

        response, run = await self.regenerate()

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert response.json() == {"code": "RATE_LIMITED", "message": "오늘은 더 이상 다시 만들 수 없어요"}
        guide = await Guide.get(id=medication.id)
        assert guide.status == GuideStatus.COMPLETED
        assert guide.content == COMPLETED_CONTENT
        assert guide.regen_count == 3
        run.assert_not_awaited()

    async def test_count_restarts_on_new_day(self):
        """KST 날짜가 바뀌면 1회부터 다시 셉니다."""
        medication = await self.make_guide(
            GuideType.MEDICATION,
            GuideStatus.COMPLETED,
            COMPLETED_CONTENT,
            regen_date=TODAY - timedelta(days=1),
            regen_count=3,
        )
        await self.make_guide(GuideType.LIFESTYLE, GuideStatus.FAILED)

        response, _ = await self.regenerate()

        assert response.status_code == status.HTTP_202_ACCEPTED
        guide = await Guide.get(id=medication.id)
        assert (guide.regen_date, guide.regen_count) == (TODAY, 1)

    async def test_not_completed_medication_is_409(self):
        for guide_status in (GuideStatus.GENERATING, GuideStatus.VERIFYING, GuideStatus.FAILED):
            await Guide.filter(prescription_id=self.rx.id).delete()
            await self.make_guide(GuideType.MEDICATION, guide_status)
            await self.make_guide(GuideType.LIFESTYLE, GuideStatus.FAILED)

            response, run = await self.regenerate()

            assert response.status_code == status.HTTP_409_CONFLICT, guide_status
            assert response.json()["code"] == "GUIDE_NOT_COMPLETED"
            run.assert_not_awaited()

    async def test_stuck_generating_becomes_failed_then_409(self):
        """30초 넘게 멈춘 생성 중 가이드는 먼저 failed가 된 뒤 409입니다(7-1 시간 초과 처리)."""
        medication = await self.make_guide(GuideType.MEDICATION, GuideStatus.GENERATING)
        old = datetime.now(config.TIMEZONE) - timedelta(seconds=31)
        await Guide.filter(id=medication.id).update(updated_at=old)

        response, _ = await self.regenerate()

        assert response.status_code == status.HTTP_409_CONFLICT
        assert (await Guide.get(id=medication.id)).status == GuideStatus.FAILED

    async def test_missing_lifestyle_row_is_created(self):
        medication = await self.make_guide(
            GuideType.MEDICATION, GuideStatus.COMPLETED_WITH_REPLACEMENTS, COMPLETED_CONTENT
        )

        response, run = await self.regenerate()

        assert response.status_code == status.HTTP_202_ACCEPTED
        lifestyle = await Guide.get(prescription_id=self.rx.id, guide_type=GuideType.LIFESTYLE)
        assert response.json()["lifestyle"] == {"guide_id": lifestyle.id, "status": "generating"}
        run.assert_any_await(medication.id, use_cache=False, attempt_type=AttemptType.MANUAL_REGENERATE)
        run.assert_any_await(lifestyle.id, use_cache=False, attempt_type=AttemptType.MANUAL_REGENERATE)

    async def test_lifestyle_in_progress_is_left_alone(self):
        await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT)
        lifestyle = await self.make_guide(GuideType.LIFESTYLE, GuideStatus.VERIFYING)

        response, run = await self.regenerate()

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.json()["lifestyle"] == {"guide_id": lifestyle.id, "status": "verifying"}
        assert run.await_count == 1

    async def test_other_users_or_missing_prescription_is_404(self):
        await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT)
        other = await User.create(kakao_id="7102", nickname="다른회원c3d4", is_profile_completed=True)

        response, _ = await self.regenerate(user=other)
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"

        with patch("app.services.guide_query.enqueue_guide", new=AsyncMock()):
            missing = await self.request("POST", f"{URL}/999999/guides/regenerate")
        assert missing.status_code == status.HTTP_404_NOT_FOUND

    async def test_regenerate_uses_current_health_profile(self):
        """프로필 없이 만든 가이드도 프로필을 넣은 뒤 다시 만들면 배너 기준이 바뀝니다(7-1 비고, #275 리뷰)."""
        medication = await self.make_guide(
            GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT, used_default_profile=True
        )
        lifestyle = await self.make_guide(GuideType.LIFESTYLE, GuideStatus.FAILED, used_default_profile=True)
        await HealthProfile.create(user=self.user)

        await self.regenerate()

        for guide_id in (medication.id, lifestyle.id):
            assert (await Guide.get(id=guide_id)).used_default_profile is False

    async def test_new_lifestyle_row_follows_health_profile(self):
        """행이 없어 새로 만드는 생활습관도 지금 프로필 기준으로 넣습니다."""
        await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT)

        await self.regenerate()

        lifestyle = await Guide.get(prescription_id=self.rx.id, guide_type=GuideType.LIFESTYLE)
        assert lifestyle.used_default_profile is True  # 프로필 없음

    async def test_feedback_is_kept(self):
        """다시 만들어도 가이드 평가(7-B)는 지우지 않습니다."""
        medication = await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT)
        await Feedback.create(
            user=self.user, target_type=FeedbackTarget.GUIDE, guide=medication, rating=FeedbackRating.HELPFUL
        )

        await self.regenerate()

        assert await Feedback.filter(guide_id=medication.id).count() == 1

    async def test_retry_does_not_count(self):
        """7-2 다시 시도는 하루 3회에 세지 않습니다."""
        medication = await self.make_guide(GuideType.MEDICATION, GuideStatus.FAILED, regen_date=TODAY, regen_count=2)

        with patch("app.services.guide_query.enqueue_guide", new=AsyncMock()):
            response = await self.request("POST", f"{URL}/{self.rx.id}/guides/retry")

        assert response.status_code == status.HTTP_202_ACCEPTED
        guide = await Guide.get(id=medication.id)
        assert (guide.regen_date, guide.regen_count) == (TODAY, 2)

    # ---- 7-1 regen_left ----
    async def get_guides(self, today: date = TODAY) -> dict:
        with patch("app.services.guide_query.kst_today", return_value=today):
            return (await self.request("GET", f"{URL}/{self.rx.id}/guides")).json()

    async def test_regen_left_counts_down_today(self):
        await self.make_guide(
            GuideType.MEDICATION, GuideStatus.COMPLETED, COMPLETED_CONTENT, regen_date=TODAY, regen_count=2
        )

        assert (await self.get_guides())["medication"]["regen_left"] == 1

    async def test_regen_left_resets_on_new_day(self):
        await self.make_guide(
            GuideType.MEDICATION,
            GuideStatus.COMPLETED,
            COMPLETED_CONTENT,
            regen_date=TODAY - timedelta(days=1),
            regen_count=3,
        )

        assert (await self.get_guides())["medication"]["regen_left"] == 3

    async def test_regen_left_only_on_completed_medication(self):
        await self.make_guide(GuideType.MEDICATION, GuideStatus.GENERATING)
        await self.make_guide(GuideType.LIFESTYLE, GuideStatus.COMPLETED, {"items": []})

        body = await self.get_guides()

        assert "regen_left" not in body["medication"]
        assert "regen_left" not in body["lifestyle"]


class GuideRegenerateConcurrencyTest(TruncationTestCase):
    """실제 연결 두 개로 동시 다시 만들기를 재현. TestCase는 연결 하나로 묶여 재현 불가(#177 리뷰)."""

    async def test_regenerate_twice_at_once_counts_once(self):
        user = await User.create(kakao_id="7103", nickname="동시다시e5f6", is_profile_completed=True)
        rx = await create_seed_prescription(user, 1)
        medication = await Guide.create(
            user=user, prescription=rx, guide_type=GuideType.MEDICATION, status=GuideStatus.COMPLETED, content={}
        )
        await Guide.create(user=user, prescription=rx, guide_type=GuideType.LIFESTYLE, status=GuideStatus.FAILED)

        barrier = asyncio.Barrier(2)

        async def load_then_wait(prescription_id):
            guides = await _load_guides(prescription_id)
            await barrier.wait()  # 두 요청 모두 "다 만든 상태"를 읽은 뒤 진행 (경합 고정)
            return guides

        tasks = [BackgroundTasks(), BackgroundTasks()]
        with patch("app.services.guide_query._load_guides", new=load_then_wait):
            results = await asyncio.gather(
                *(regenerate_guides(rx.id, user_id=user.id, background_tasks=t) for t in tasks),
                return_exceptions=True,
            )

        errors = [r for r in results if isinstance(r, Exception)]
        assert len(errors) == 1, results
        assert not isinstance(errors[0], GuideRegenLimitError)  # 횟수가 아니라 상태(만드는 중)로 막힘
        assert (await Guide.get(id=medication.id)).regen_count == 1
        assert sum(len(t.tasks) for t in tasks) == 2  # 한 벌(가이드 2개)만 등록
