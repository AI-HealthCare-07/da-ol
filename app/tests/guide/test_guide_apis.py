"""7장 가이드 API (명세 7-1 ~ 7-3): 조회, 재시도, 목록. 테스트 DB를 사용합니다.

처방 데이터는 재경님 공용 테스트 처방(`scripts/seed_data.json`) `Case 01`을 `test_confirmed_prescription.py`와 같은 함수로 생성합니다.
재시도의 생성 작업은 가짜 함수로 대체해 등록 여부만 검증합니다(Claude 호출 방지).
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
from app.models.drugs import Drug
from app.models.enums import AttemptType, DrugDataSource, GuideStatus, GuideType
from app.models.guides import Guide
from app.models.prescriptions import PrescriptionItem
from app.models.users import User
from app.services.guide_query import GuideNotFailedError, _load_guides, retry_guides
from app.services.guide_service import change_guide_status
from app.tests.prescription.test_confirmed_prescription import create_seed_prescription

URL = "/api/v1/prescriptions"


class GuideApiTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="7001", nickname="가이드조회a1b2", is_profile_completed=True)
        self.other = await User.create(kakao_id="7002", nickname="다른회원c3d4", is_profile_completed=True)
        self.amozaltan = await Drug.create(
            item_seq="TEST_7001",
            item_name="아모잘탄정5/50밀리그램",
            item_name_norm="아모잘탄정5/50mg",
            efficacy="고혈압",
            data_fetched_at=date(2026, 11, 20),
            data_source=DrugDataSource.PERMIT,
            is_oral=True,
        )
        # Case 01: 아모잘탄(공공데이터와 일치) + 리바로(일치하지 않음)
        self.rx = await create_seed_prescription(self.user, 1, {"SEED_1001": self.amozaltan})
        self.item_ids = [i.id for i in await PrescriptionItem.filter(prescription_id=self.rx.id).order_by("id")]

    async def request(self, method: str, path: str, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, path, headers={"Authorization": f"Bearer {token}"})

    async def make_guide(self, guide_type: GuideType, guide_status: GuideStatus, content=None) -> Guide:
        return await Guide.create(
            user=self.user, prescription=self.rx, guide_type=guide_type, status=guide_status, content=content
        )

    # ---- 7-1 조회 ----
    async def test_other_users_prescription_is_404(self):
        response = await self.request("GET", f"{URL}/{self.rx.id}/guides", user=self.other)

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"

    async def test_in_progress_returns_status_only(self):
        medication = await self.make_guide(GuideType.MEDICATION, GuideStatus.VERIFYING)
        lifestyle = await self.make_guide(GuideType.LIFESTYLE, GuideStatus.GENERATING)

        body = (await self.request("GET", f"{URL}/{self.rx.id}/guides")).json()

        assert body["medication"] == {"guide_id": medication.id, "status": "verifying"}
        assert body["lifestyle"] == {"guide_id": lifestyle.id, "status": "generating"}
        assert body["is_outdated"] is False
        assert body["disclaimer"]

    async def test_used_default_profile_follows_lifestyle_guide(self):
        """건강 프로필은 생활습관 가이드에만 사용하므로 그 행의 값을 반환합니다(7-1 비고)."""
        await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, {"drugs": [], "sources": []})
        lifestyle = await self.make_guide(GuideType.LIFESTYLE, GuideStatus.COMPLETED, {"items": []})
        await Guide.filter(id=lifestyle.id).update(used_default_profile=True)

        body = (await self.request("GET", f"{URL}/{self.rx.id}/guides")).json()

        assert body["used_default_profile"] is True

    async def test_completed_adds_how_to_take_from_prescription(self):
        """how_to_take는 저장하지 않고 조회 시 확정 처방 값으로 채웁니다(7-1 비고)."""
        content = {
            "drugs": [
                {"prescription_item_id": item_id, "cautions": [], "side_effects": [], "see_doctor_if": []}
                for item_id in self.item_ids
            ],
            "sources": [],
        }
        await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, content)

        body = (await self.request("GET", f"{URL}/{self.rx.id}/guides")).json()

        medication = body["medication"]
        assert medication["status"] == "completed"
        assert medication["created_at"].endswith("+09:00")
        how_to_take = medication["content"]["drugs"][0]["how_to_take"]
        assert how_to_take["times_per_day"] == 1
        assert how_to_take["total_days"] == 30
        assert how_to_take["as_needed"] is False
        assert how_to_take["dose_times"] == ["08:30"]
        assert how_to_take["easy_text"] == "하루 한 번, 아침 식사 후 30분에 1정씩 드세요."

    async def test_as_needed_drug_how_to_take(self):
        """필요시 약은 how_to_take.as_needed가 true, dose_times는 빈 목록입니다(12/09 회의 안건 5)."""
        rx = await create_seed_prescription(self.user, 6)  # Case 06: 일반 약 + 타이레놀정 500mg(필요시)
        item_ids = [i.id for i in await PrescriptionItem.filter(prescription_id=rx.id).order_by("id")]
        content = {
            "drugs": [
                {"prescription_item_id": item_id, "cautions": [], "side_effects": [], "see_doctor_if": []}
                for item_id in item_ids
            ],
            "sources": [],
        }
        await Guide.create(
            user=self.user,
            prescription=rx,
            guide_type=GuideType.MEDICATION,
            status=GuideStatus.COMPLETED,
            content=content,
        )

        body = (await self.request("GET", f"{URL}/{rx.id}/guides")).json()

        regular, as_needed = (d["how_to_take"] for d in body["medication"]["content"]["drugs"])
        assert regular["as_needed"] is False
        assert as_needed["as_needed"] is True
        assert as_needed["dose_times"] == []
        assert as_needed["easy_text"] == "필요할 때 1정씩 드세요."

    async def test_timed_out_guide_becomes_failed_with_fallback(self):
        """5분을 초과해 멈춘 가이드는 조회 시 `failed`로 갱신하고 약 기본 정보를 반환합니다(7-1 비고 ②)."""
        guide = await self.make_guide(GuideType.MEDICATION, GuideStatus.GENERATING)
        old = datetime.now(config.TIMEZONE) - timedelta(seconds=301)
        await Guide.filter(id=guide.id).update(updated_at=old)

        body = (await self.request("GET", f"{URL}/{self.rx.id}/guides")).json()

        assert body["medication"]["status"] == "failed"
        assert (await Guide.get(id=guide.id)).status == GuideStatus.FAILED
        fallback = body["medication"]["fallback"]["drugs"]
        assert [d["drug_name"] for d in fallback] == ["아모잘탄정5/50밀리그램", "리바로정 2mg"]
        assert fallback[0]["efficacy"] == "고혈압"
        assert fallback[0]["data_fetched_at"] == "2026-11-20"
        assert fallback[1]["efficacy"] is None  # 공공데이터와 일치하지 않은 약

    async def test_timed_out_guide_changed_by_job_keeps_db_status(self):
        """`failed` 전환 직전 생성 작업이 상태를 갱신하면 DB의 현재 상태로 응답합니다(#207 리뷰)."""
        guide = await self.make_guide(GuideType.MEDICATION, GuideStatus.GENERATING)
        old = datetime.now(config.TIMEZONE) - timedelta(seconds=301)
        await Guide.filter(id=guide.id).update(updated_at=old)

        async def job_moves_first(guide_id, before, after, **values):
            await Guide.filter(id=guide_id).update(
                status=GuideStatus.VERIFYING, updated_at=datetime.now(config.TIMEZONE)
            )
            return await change_guide_status(guide_id, before, after, **values)

        with patch("app.services.guide_query.change_guide_status", new=job_moves_first):
            body = (await self.request("GET", f"{URL}/{self.rx.id}/guides")).json()

        assert body["medication"]["status"] == "verifying"
        assert (await Guide.get(id=guide.id)).status == GuideStatus.VERIFYING

    async def test_no_guide_rows_are_failed(self):
        body = (await self.request("GET", f"{URL}/{self.rx.id}/guides")).json()

        assert body["medication"]["guide_id"] is None
        assert body["medication"]["status"] == "failed"
        assert body["lifestyle"] == {"guide_id": None, "status": "failed"}
        assert body["is_outdated"] is None

    # ---- 7-2 다시 시도 ----
    async def test_retry_restarts_only_failed_guide(self):
        medication = await self.make_guide(GuideType.MEDICATION, GuideStatus.FAILED)
        lifestyle = await self.make_guide(GuideType.LIFESTYLE, GuideStatus.COMPLETED, {"items": []})

        with patch("app.services.guide_query.enqueue_guide", new=AsyncMock()) as run:
            response = await self.request("POST", f"{URL}/{self.rx.id}/guides/retry")

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.json() == {
            "prescription_id": self.rx.id,
            "medication": {"guide_id": medication.id, "status": "generating"},
            "lifestyle": {"guide_id": lifestyle.id, "status": "completed"},
        }
        assert (await Guide.get(id=medication.id)).status == GuideStatus.GENERATING
        run.assert_awaited_once_with(medication.id, attempt_type=AttemptType.USER_RETRY)

    async def test_retry_without_failed_guide_is_409(self):
        await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, {"drugs": [], "sources": []})
        await self.make_guide(GuideType.LIFESTYLE, GuideStatus.GENERATING)

        response = await self.request("POST", f"{URL}/{self.rx.id}/guides/retry")

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "GUIDE_NOT_FAILED"

    async def test_retry_creates_missing_rows(self):
        with patch("app.services.guide_query.enqueue_guide", new=AsyncMock()) as run:
            response = await self.request("POST", f"{URL}/{self.rx.id}/guides/retry")

        assert response.status_code == status.HTTP_202_ACCEPTED
        guides = await Guide.filter(prescription_id=self.rx.id)
        assert {g.guide_type: g.status for g in guides} == {
            GuideType.MEDICATION: GuideStatus.GENERATING,
            GuideType.LIFESTYLE: GuideStatus.GENERATING,
        }
        assert run.await_count == 2

    # ---- 7-3 목록 ----
    async def test_list_newest_prescription_first(self):
        await self.make_guide(GuideType.MEDICATION, GuideStatus.COMPLETED, {"drugs": [], "sources": []})
        newer = await create_seed_prescription(self.user, 2)
        await Guide.create(user=self.user, prescription=newer, guide_type=GuideType.MEDICATION)
        other_rx = await create_seed_prescription(self.other, 1)
        await Guide.create(user=self.other, prescription=other_rx, guide_type=GuideType.MEDICATION)

        body = (await self.request("GET", "/api/v1/guides?page=1&size=1")).json()

        assert body["total"] == 2  # 다른 회원의 가이드 제외
        assert [i["prescription_id"] for i in body["items"]] == [newer.id]
        first = body["items"][0]
        assert first["status"] == "generating"
        assert first["drug_count"] == len(await PrescriptionItem.filter(prescription_id=newer.id))

    async def test_list_shows_timed_out_guide_as_failed(self):
        """5분을 초과해 멈춘 가이드는 목록에서 `failed`로 표시하고 DB 상태는 유지합니다(7-3, 홈 `generating_guides`와 동일한 기준)."""
        guide = await self.make_guide(GuideType.MEDICATION, GuideStatus.GENERATING)
        old = datetime.now(config.TIMEZONE) - timedelta(seconds=301)
        await Guide.filter(id=guide.id).update(updated_at=old)

        body = (await self.request("GET", "/api/v1/guides")).json()

        assert body["items"][0]["status"] == "failed"
        assert (await Guide.get(id=guide.id)).status == GuideStatus.GENERATING


class GuideRetryConcurrencyTest(TruncationTestCase):
    """실제 연결 두 개로 동시 재시도를 재현. TestCase는 연결 하나로 묶여 재현 불가(#177 리뷰)."""

    async def test_retry_twice_at_once_without_rows(self):
        """행이 없을 때 재시도 요청이 두 번 동시에 들어와도 `500` 오류 없이 유형별 행을 1개만 생성합니다(#207 리뷰)."""
        user = await User.create(kakao_id="7003", nickname="동시재시도e5f6", is_profile_completed=True)
        rx = await create_seed_prescription(user, 1)

        barrier = asyncio.Barrier(2)

        async def load_then_wait(prescription_id):
            guides = await _load_guides(prescription_id)
            await barrier.wait()  # 두 요청 모두 "행 없음" 확인 후 생성 시작 (경합 고정)
            return guides

        with patch("app.services.guide_query._load_guides", new=load_then_wait):
            results = await asyncio.gather(
                *(retry_guides(rx.id, user_id=user.id, background_tasks=BackgroundTasks()) for _ in range(2)),
                return_exceptions=True,
            )

        errors = [r for r in results if isinstance(r, Exception)]
        assert all(isinstance(e, GuideNotFailedError) for e in errors)  # IntegrityError(500) 없음
        assert len(errors) < 2  # 최소 한 요청은 202
        assert await Guide.filter(prescription_id=rx.id, guide_type=GuideType.MEDICATION).count() == 1
        assert await Guide.filter(prescription_id=rx.id, guide_type=GuideType.LIFESTYLE).count() == 1
