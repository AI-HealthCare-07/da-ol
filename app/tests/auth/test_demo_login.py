"""데모 계정으로 둘러보기(REQ-USER-014, 명세 4장 `POST /auth/demo`) 테스트. docker compose의 db가 켜져 있어야 합니다."""

import io
from datetime import date, datetime, time, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import BackgroundTasks
from httpx import ASGITransport, AsyncClient
from PIL import Image
from starlette import status
from tortoise.contrib.test import TestCase

from app.apis.v1.chat_routers import get_chat_llm
from app.apis.v1.user_routers import get_profile_file_store
from app.core import config
from app.core.exceptions import AppError
from app.core.jwt.tokens import AccessToken
from app.core.llm.client import LlmClient
from app.core.llm.prompts import register_prompts, reset_prompt_cache
from app.jobs.demo_template import (
    DEMO_TEMPLATE_KAKAO_ID,
    DemoTemplateError,
    create_demo_template,
    wait_for_template_guides,
)
from app.main import app
from app.models.chats import ChatMessage, ChatSession
from app.models.drugs import Drug
from app.models.enums import (
    AttemptType,
    ChatRole,
    ConsentType,
    DrugDataSource,
    FeedbackRating,
    FeedbackTarget,
    Gender,
    GuideStatus,
    GuideType,
    IntakeStatus,
    LlmPurpose,
    PointReason,
    PrescriptionSource,
    PrescriptionStatus,
    SignupType,
)
from app.models.feedbacks import Feedback
from app.models.garden import DailyFlower, GardenProfile, PointLog
from app.models.guides import Guide, GuideAttempt, PromptVersion
from app.models.intake import IntakeLog
from app.models.llm_logs import LlmCallLog
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import HealthProfile, RefreshToken, User, UserCondition, UserConsent
from app.services import chat_service, demo_limits, demo_service
from app.services.auth_service import AuthService, hash_refresh_token
from app.services.chat_quota import CHAT_RATE_LIMIT_MESSAGE, DAILY_CHAT_LIMIT
from app.services.demo_service import DEMO_HEALTH_PROFILE, DEMO_PROFILE
from app.services.file_store import LocalFileStore
from app.services.lifestyle_guide import LIFESTYLE_PROMPT
from app.services.medication_guide import MEDICATION_PROMPT
from app.services.prescription_service import end_date_of
from app.services.text_rules import normalize_drug_name
from app.tests.conftest import FakeQueue
from app.tests.core.fakes import FakeAnthropic, stream_response


@pytest.fixture(autouse=True)
def demo_enabled():
    """이 파일의 테스트는 둘러보기를 켠 상태로 돕니다(기본값은 꺼짐, `DEMO_ENABLED`)."""
    with patch.object(config, "DEMO_ENABLED", True):
        yield


class DemoSignupTypeTest(TestCase):
    async def test_demo_signup_type_is_saved(self):
        user = await User.create(
            kakao_id="demo:signup-type", nickname="체험회원ab12", signup_type=SignupType.DEMO, is_profile_completed=True
        )

        saved = await User.get(id=user.id)

        self.assertEqual(saved.signup_type, SignupType.DEMO)


DEMO_TEMPLATE_DRUG_NAMES = (
    "노바스크정 5mg",
    "다이아벡스정 500mg",
    "크레스토정 10mg",
    "아스피린프로텍트정 100mg",
    "란스톤엘에프디티정 30mg",
    "가스모틴정 5mg",
    "하루날디정 0.2mg",
)
# 쿠키에 Secure가 붙어 있어서 https 주소로 불러야 클라이언트가 쿠키를 다시 보냅니다(test_auth_apis.py와 같음).
BASE_URL = "https://test"
TEMPLATE_NOW = datetime(2026, 12, 15, 9, 0, tzinfo=config.TIMEZONE)


async def _create_template_drugs(names: tuple[str, ...] = DEMO_TEMPLATE_DRUG_NAMES) -> None:
    """견본에 필요한 약과 가이드 프롬프트(지금 쓰는 버전)를 넣습니다."""
    reset_prompt_cache()  # 프롬프트 버전 id 캐시가 다른 테스트의 행을 가리키지 않게
    for prompt in (MEDICATION_PROMPT, LIFESTYLE_PROMPT):
        await PromptVersion.create(kind=prompt.kind, version=prompt.version, content="test", model="test-model")
    for i, name in enumerate(names):
        await Drug.create(
            item_seq=f"20990{i:04d}",
            item_name=name,
            item_name_norm=normalize_drug_name(name),
            is_oral=True,
            data_fetched_at=date(2026, 12, 1),
            data_source=DrugDataSource.PERMIT,
            is_otc=False,
        )


class DemoTemplateTest(TestCase):
    async def test_creates_template_user_with_profile_and_two_prescriptions(self):
        await _create_template_drugs()

        user = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        saved = await User.get(kakao_id=DEMO_TEMPLATE_KAKAO_ID)
        self.assertEqual(saved.id, user.id)
        self.assertEqual(saved.signup_type, SignupType.DEMO)
        self.assertTrue(saved.is_profile_completed)
        self.assertIsNotNone(saved.name)
        self.assertIsNotNone(saved.birth_date)
        self.assertEqual(saved.gender, Gender.MALE)
        consents = await UserConsent.filter(user=saved, agreed=True).values_list("consent_type", flat=True)
        self.assertEqual(set(consents), {ConsentType.TERMS, ConsentType.PRIVACY, ConsentType.SENSITIVE_HEALTH})
        self.assertTrue(await HealthProfile.exists(user=saved))
        self.assertEqual(await UserCondition.filter(user=saved).count(), 0)

        prescriptions = await Prescription.filter(user=saved).order_by("id").prefetch_related("items__drug")
        self.assertEqual([p.hospital_name for p in prescriptions], ["화원대학내과", "구지속편한내과"])
        item_drugs = [item.drug.item_name for p in prescriptions for item in p.items]
        self.assertEqual(sorted(item_drugs), sorted(DEMO_TEMPLATE_DRUG_NAMES))
        self.assertEqual(await Guide.filter(user=saved).count(), 4)

    async def test_finds_drugs_by_public_data_names(self):
        # 공공데이터(drugs)의 실제 이름은 제조사·성분이 붙어 있습니다. 이름 정리 규칙으로 정확히 맞는지 봅니다(12/15 로컬 실행에서
        # 모사프리드정 5mg를 못 찾은 일). 나머지 6개는 로컬 DB에서 찾은 이름 그대로입니다.
        public_names = tuple(
            "가스모틴정5밀리그램(모사프리드시트르산염수화물)" if name == "가스모틴정 5mg" else name
            for name in DEMO_TEMPLATE_DRUG_NAMES
        )
        await _create_template_drugs(public_names)

        user = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        item_names = await PrescriptionItem.filter(prescription__user=user).values_list("drug__item_name", flat=True)
        self.assertIn("가스모틴정5밀리그램(모사프리드시트르산염수화물)", item_names)
        self.assertEqual(len(item_names), 7)

    async def test_skips_when_template_already_exists(self):
        await _create_template_drugs()
        await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        again = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        self.assertIsNone(again)
        self.assertEqual(await User.filter(kakao_id=DEMO_TEMPLATE_KAKAO_ID).count(), 1)
        self.assertEqual(await Prescription.filter(user__kakao_id=DEMO_TEMPLATE_KAKAO_ID).count(), 2)

    async def test_stops_without_creating_anything_when_a_drug_is_missing(self):
        await _create_template_drugs(DEMO_TEMPLATE_DRUG_NAMES[:-1])

        with self.assertRaises(DemoTemplateError) as caught:
            await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        self.assertIn("하루날디정 0.2mg", str(caught.exception))
        self.assertFalse(await User.exists(kakao_id=DEMO_TEMPLATE_KAKAO_ID))
        self.assertEqual(await Prescription.all().count(), 0)

    async def test_stops_without_creating_anything_when_guide_prompts_are_not_registered(self):
        await _create_template_drugs()
        await PromptVersion.filter(kind=MEDICATION_PROMPT.kind).delete()
        reset_prompt_cache()

        with self.assertRaises(DemoTemplateError) as caught:
            await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        self.assertIn("register_prompts", str(caught.exception))
        self.assertFalse(await User.exists(kakao_id=DEMO_TEMPLATE_KAKAO_ID))

    async def test_ignores_seed_drugs(self):
        await _create_template_drugs(DEMO_TEMPLATE_DRUG_NAMES[:-1])
        await Drug.create(
            item_seq="SEED_1011",
            item_name="하루날디정 0.2mg",
            item_name_norm=normalize_drug_name("하루날디정 0.2mg"),
            is_oral=True,
            data_fetched_at=date(2026, 11, 24),
            data_source=DrugDataSource.PERMIT,
            is_otc=False,
        )

        with self.assertRaises(DemoTemplateError):
            await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)


class _FakeClock:
    """기다리는 동안 시간이 흐른 것처럼 보이게 하고, 한 번 쉴 때마다 `on_sleep`을 부릅니다."""

    def __init__(self, on_sleep=None):
        self.now = 0.0
        self.on_sleep = on_sleep

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        if self.on_sleep is not None:
            await self.on_sleep()


class DemoTemplateWaitTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _create_template_drugs()
        self.user = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

    async def _set_all(self, status: GuideStatus) -> None:
        await Guide.filter(user=self.user).update(status=status)

    async def test_returns_when_all_guides_are_done(self):
        async def finish():
            await Guide.filter(user=self.user, guide_type=GuideType.MEDICATION).update(status=GuideStatus.COMPLETED)
            await Guide.filter(user=self.user, guide_type=GuideType.LIFESTYLE).update(
                status=GuideStatus.COMPLETED_WITH_REPLACEMENTS
            )

        clock = _FakeClock(on_sleep=finish)

        await wait_for_template_guides(self.user.id, timeout=180, sleep=clock.sleep, monotonic=clock.monotonic)

        self.assertLess(clock.now, 180)

    async def test_fails_with_reset_hint_when_a_guide_failed(self):
        await self._set_all(GuideStatus.COMPLETED)
        failed = await Guide.filter(user=self.user, guide_type=GuideType.LIFESTYLE).first()
        await Guide.filter(id=failed.id).update(status=GuideStatus.FAILED)
        clock = _FakeClock()

        with self.assertRaises(DemoTemplateError) as caught:
            await wait_for_template_guides(self.user.id, timeout=180, sleep=clock.sleep, monotonic=clock.monotonic)

        self.assertIn("실패", str(caught.exception))
        self.assertIn("--reset", str(caught.exception))
        self.assertEqual(clock.now, 0)  # 시간 초과까지 기다리지 않고 바로 멈춤

    async def test_fails_fast_with_worker_hint_when_guides_stay_in_progress_past_30_seconds(self):
        stale = datetime.now(config.TIMEZONE) - timedelta(seconds=301)
        await Guide.filter(user=self.user).update(updated_at=stale)
        clock = _FakeClock()

        with self.assertRaises(DemoTemplateError) as caught:
            await wait_for_template_guides(self.user.id, timeout=180, sleep=clock.sleep, monotonic=clock.monotonic)

        self.assertIn("docker compose ps worker redis", str(caught.exception))
        self.assertIn("--reset", str(caught.exception))
        self.assertEqual(clock.now, 0)  # 3분을 기다리지 않고 바로 멈춤

    async def test_fails_when_guides_are_not_done_in_time(self):
        clock = _FakeClock()

        with self.assertRaises(DemoTemplateError) as caught:
            await wait_for_template_guides(self.user.id, timeout=180, sleep=clock.sleep, monotonic=clock.monotonic)

        self.assertIn("--reset", str(caught.exception))
        self.assertGreaterEqual(clock.now, 180)


class DemoTemplateResetTest(TestCase):
    async def test_reset_keeps_the_old_template_when_a_drug_is_missing(self):
        await _create_template_drugs()
        old = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)
        await Drug.filter(item_name="하루날디정 0.2mg").delete()

        with self.assertRaises(DemoTemplateError):
            await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW, reset=True)

        self.assertTrue(await User.exists(id=old.id))
        self.assertEqual(await Prescription.filter(user_id=old.id).count(), 2)

    async def test_reset_recreates_only_the_template_user(self):
        await _create_template_drugs()
        other = await User.create(kakao_id="kakao-other", nickname="다른회원", is_profile_completed=True)
        old = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        new = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW, reset=True)

        self.assertIsNotNone(new)
        self.assertNotEqual(new.id, old.id)
        self.assertFalse(await User.exists(id=old.id))
        self.assertEqual(await Prescription.filter(user_id=old.id).count(), 0)
        self.assertEqual(await Prescription.filter(user_id=new.id).count(), 2)
        self.assertTrue(await User.exists(id=other.id))
        self.assertEqual(await Drug.all().count(), len(DEMO_TEMPLATE_DRUG_NAMES))

    async def test_reset_works_when_todays_demo_ai_limit_is_reached(self):
        await _create_template_drugs()
        old = await create_demo_template(background_tasks=BackgroundTasks())
        await _fill_demo_llm_calls(300)

        new = await create_demo_template(background_tasks=BackgroundTasks(), reset=True)

        self.assertFalse(await User.exists(id=old.id))
        self.assertEqual(await Prescription.filter(user_id=new.id).count(), 2)

    async def test_reset_keeps_the_old_template_when_creating_fails(self):
        await _create_template_drugs()
        old = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        with (
            patch("app.jobs.demo_template.create_prescription", new=AsyncMock(side_effect=RuntimeError("failed"))),
            self.assertRaises(RuntimeError),
        ):
            await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW, reset=True)

        self.assertTrue(await User.exists(id=old.id))
        self.assertEqual(await Prescription.filter(user_id=old.id).count(), 2)


class DemoLoginApiTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _create_template_with_completed_guides()

    async def _post_demo(self, client: AsyncClient):
        return await client.post("/api/v1/auth/demo")

    async def test_creates_demo_user_and_returns_tokens(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            response = await self._post_demo(client)

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["token_type"] == "Bearer"
        assert body["expires_in"] == 1800
        assert body["is_new_user"] is True
        assert body["is_profile_completed"] is True
        assert body["user"]["nickname"].startswith("체험회원")

        user = await User.get(id=body["user"]["user_id"])
        assert user.kakao_id.startswith("demo:")
        assert user.signup_type == SignupType.DEMO
        assert user.is_profile_completed is True
        assert (user.name, user.birth_date, user.gender) == (
            DEMO_PROFILE["name"],
            DEMO_PROFILE["birth_date"],
            DEMO_PROFILE["gender"],
        )
        consents = await UserConsent.filter(user=user, agreed=True).values_list("consent_type", flat=True)
        assert set(consents) == {ConsentType.TERMS, ConsentType.PRIVACY, ConsentType.SENSITIVE_HEALTH}
        profile = await HealthProfile.get(user=user)
        assert profile.drinks_per_week == DEMO_HEALTH_PROFILE["drinks_per_week"]
        assert await UserCondition.filter(user=user).count() == 0

        cookie = response.headers["set-cookie"]
        assert "refresh_token=" in cookie and "HttpOnly" in cookie and "Path=/api/v1/auth" in cookie
        stored = await RefreshToken.get(token_hash=hash_refresh_token(response.cookies["refresh_token"]))
        assert stored.user_id == user.id  # type: ignore[attr-defined]

    async def test_each_call_creates_a_new_demo_user(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            first = (await self._post_demo(client)).json()["user"]
            second = (await self._post_demo(client)).json()["user"]

        assert first["user_id"] != second["user_id"]
        assert first["nickname"] != second["nickname"]
        assert await User.filter(signup_type=SignupType.DEMO).exclude(kakao_id=DEMO_TEMPLATE_KAKAO_ID).count() == 2

    async def test_access_token_works_for_users_me(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            token = (await self._post_demo(client)).json()["access_token"]
            me = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})

        assert me.status_code == status.HTTP_200_OK
        assert me.json()["is_profile_completed"] is True


DEMO_NOW = datetime(2026, 12, 15, 10, 0, tzinfo=config.TIMEZONE)
DEMO_TODAY = DEMO_NOW.date()


async def _demo_login(now: datetime = DEMO_NOW) -> User:
    result = await AuthService().demo_login(now=now)
    return result.user


class DemoSampleCopyTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.template = await _create_template_with_completed_guides()

    async def _items_of(self, user_id: int) -> list[PrescriptionItem]:
        return (
            await PrescriptionItem.filter(prescription__user_id=user_id)
            .order_by("id")
            .prefetch_related("conditions__schedules")
        )

    async def test_copies_two_prescriptions_starting_six_days_ago(self):
        user = await _demo_login()

        prescriptions = await Prescription.filter(user=user).order_by("id")
        start = DEMO_TODAY - timedelta(days=6)
        self.assertEqual([p.hospital_name for p in prescriptions], ["화원대학내과", "구지속편한내과"])
        for p in prescriptions:
            self.assertEqual(p.source, PrescriptionSource.OCR)
            self.assertIsNone(p.document_id)  # type: ignore[attr-defined]
            self.assertEqual(p.prescribed_date, start)
            self.assertEqual(p.status, PrescriptionStatus.ACTIVE)

        items = await self._items_of(user.id)
        template_items = await self._items_of(self.template.id)
        self.assertEqual(len(items), 7)
        for item, original in zip(items, template_items, strict=True):
            self.assertEqual(item.drug_id, original.drug_id)  # type: ignore[attr-defined]
            self.assertEqual(
                (item.dose_text, item.times_per_day, item.total_days),
                (original.dose_text, original.times_per_day, original.total_days),
            )
            self.assertEqual(item.start_date, start)
            self.assertIsNone(item.continued_from_item_id)  # type: ignore[attr-defined]
            self.assertGreater(end_date_of(item.start_date, item.total_days), DEMO_TODAY)  # 오늘 이후까지 이어짐
            conditions = [(c.slot_no, c.condition_type, c.meal, c.offset_minutes) for c in item.conditions]
            original_conditions = [(c.slot_no, c.condition_type, c.meal, c.offset_minutes) for c in original.conditions]
            self.assertEqual(sorted(conditions), sorted(original_conditions))
            times = sorted(s.calculated_time for c in item.conditions for s in c.schedules)
            original_times = sorted(s.calculated_time for c in original.conditions for s in c.schedules)
            self.assertEqual(times, original_times)

    async def test_template_is_left_as_is(self):
        before = [(p.id, p.prescribed_date) for p in await Prescription.filter(user=self.template).order_by("id")]

        await _demo_login()

        after = [(p.id, p.prescribed_date) for p in await Prescription.filter(user=self.template).order_by("id")]
        self.assertEqual(after, before)

    async def test_samples_do_not_count_as_todays_manual_input(self):
        user = await _demo_login()

        manual_today = await Prescription.filter(
            user=user,
            source=PrescriptionSource.MANUAL,
            created_at__gte=datetime.combine(DEMO_TODAY, time.min, config.TIMEZONE),
        ).count()
        self.assertEqual(manual_today, 0)


class DemoHomeTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _create_template_with_completed_guides()

    async def test_home_shows_todays_doses(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            token = (await client.post("/api/v1/auth/demo")).json()["access_token"]
            home = await client.get("/api/v1/home", headers={"Authorization": f"Bearer {token}"})

        assert home.status_code == status.HTTP_200_OK
        body = home.json()
        assert body["is_today"] is True
        assert body["has_active_prescription"] is True
        # Case 07: 노바스크 1 + 다이아벡스 2 + 크레스토 1 + 아스피린 1, Case 05: 란스톤 1 + 가스모틴 3 + 하루날디 1
        assert body["day_summary"]["total_count"] == 10
        drug_names = {item["drug_name"] for slot in body["slots"] for item in slot["items"]}
        assert len(drug_names) == 7

    async def test_doses_continue_until_each_prescription_ends(self):
        user = await _demo_login()

        last_dates = {
            item.id: await IntakeLog.filter(prescription_item=item)
            .order_by("-log_date")
            .first()
            .values_list("log_date", flat=True)
            for item in await PrescriptionItem.filter(prescription__user=user)
        }
        items = {item.id: item for item in await PrescriptionItem.filter(prescription__user=user)}
        for item_id, last in last_dates.items():
            self.assertEqual(last, end_date_of(items[item_id].start_date, items[item_id].total_days))


class DemoPastIntakesTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _create_template_with_completed_guides()
        self.user = await _demo_login()

    async def _statuses(self, day: date) -> list[str]:
        return await IntakeLog.filter(user=self.user, log_date=day).values_list("status", flat=True)

    async def test_demo_user_starts_with_500_points(self):
        """둘러보기 시작 포인트 500P, 내역 demo_grant 한 줄. 견본의 지난 날 꽃은 지난 날짜라 0P (명세 7-H)."""
        profile = await GardenProfile.get(user=self.user)
        logs = await PointLog.filter(user=self.user).values_list("reason", "amount", "balance_after", "log_date")

        self.assertEqual(profile.point_balance, 500)
        self.assertEqual(logs, [(PointReason.DEMO_GRANT, 500, 500, DEMO_TODAY)])

    async def test_flowers_on_full_days_and_empty_soil_on_partial_days(self):
        flowers = set(await DailyFlower.filter(user=self.user).values_list("log_date", flat=True))

        self.assertEqual(flowers, {DEMO_TODAY - timedelta(days=d) for d in (6, 4, 3, 1)})

    async def test_past_days_have_records_and_partial_days_have_a_missed_dose(self):
        for days_ago in range(1, 7):
            statuses = await self._statuses(DEMO_TODAY - timedelta(days=days_ago))
            self.assertEqual(len(statuses), 10)
            if days_ago in (5, 2):
                self.assertIn(IntakeStatus.MISSED, statuses)
                self.assertIn(IntakeStatus.TAKEN, statuses)
            else:
                self.assertTrue(all(s == IntakeStatus.TAKEN for s in statuses))

    async def test_today_doses_before_now_are_taken(self):
        logs = await IntakeLog.filter(user=self.user, log_date=DEMO_TODAY)
        now_time = DEMO_NOW.time().replace(tzinfo=None)

        self.assertEqual(len(logs), 10)
        for log in logs:
            if log.scheduled_time < now_time:
                self.assertEqual(log.status, IntakeStatus.TAKEN)
                self.assertIsNotNone(log.taken_at)
            else:
                self.assertEqual(log.status, IntakeStatus.PENDING)
        self.assertTrue(any(log.status == IntakeStatus.TAKEN for log in logs))
        self.assertTrue(any(log.status == IntakeStatus.PENDING for log in logs))


def _guide_content(guide_type: GuideType, item_ids: list[int]) -> dict:
    """견본 가이드에 넣을 내용. 처방 약 id가 들어가는 자리는 실제 가이드와 같게 둡니다(복약 drugs[], 생활습관 items[])."""
    check = {"result": "pass", "reasons": []}
    if guide_type == GuideType.MEDICATION:
        return {
            "drugs": [
                {"prescription_item_id": item_id, "cautions": [{"item_id": f"m{i}", "text": "주의", "check": check}]}
                for i, item_id in enumerate(item_ids)
            ]
        }
    return {
        "items": [
            {"item_id": f"l{i}", "prescription_item_id": item_id, "text": "생활", "check": check}
            for i, item_id in enumerate(item_ids)
        ]
    }


async def _create_template_with_completed_guides() -> User:
    """견본을 만들고, 워커가 가이드를 다 만든 것처럼 가이드 4개를 completed + 내용으로 채웁니다."""
    await _create_template_drugs()
    template = await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)
    for guide in await Guide.filter(user=template).prefetch_related("prescription__items"):
        item_ids = sorted(item.id for item in guide.prescription.items)
        await Guide.filter(id=guide.id).update(
            status=GuideStatus.COMPLETED,
            content=_guide_content(guide.guide_type, item_ids),
            input_hash=f"hash-{guide.id}",
        )
    return template


class DemoGuideCopyTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.template = await _create_template_with_completed_guides()

    async def test_copies_completed_guides_with_new_prescription_item_ids(self):
        user = await _demo_login()

        guides = await Guide.filter(user=user).order_by("id").prefetch_related("prescription__items")
        originals = await Guide.filter(user=self.template).order_by("id")
        self.assertEqual(len(guides), 4)
        for guide, original in zip(guides, originals, strict=True):
            self.assertEqual(guide.guide_type, original.guide_type)
            self.assertEqual(guide.status, GuideStatus.COMPLETED)
            self.assertEqual(guide.input_hash, original.input_hash)
            self.assertEqual(guide.prompt_version_id, original.prompt_version_id)  # type: ignore[attr-defined]
            own_item_ids = sorted(item.id for item in guide.prescription.items)
            key = "drugs" if guide.guide_type == GuideType.MEDICATION else "items"
            self.assertEqual(sorted(e["prescription_item_id"] for e in guide.content[key]), own_item_ids)
            # 처방 약 id만 바뀌고 검증 결과(check)·문장은 그대로
            self.assertEqual(
                _guide_content(guide.guide_type, own_item_ids),
                guide.content,
            )

    async def test_template_guides_are_left_as_is_and_no_llm_is_called(self):
        before = [(g.id, g.content) for g in await Guide.filter(user=self.template).order_by("id")]

        await _demo_login()

        after = [(g.id, g.content) for g in await Guide.filter(user=self.template).order_by("id")]
        self.assertEqual(after, before)
        self.assertEqual(await LlmCallLog.all().count(), 0)


def _id_values(value, key: str | None = None):
    """응답 JSON 안의 (칸 이름, 값)을 모두 돌려줍니다. id 칸만 골라 보려고 씁니다."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _id_values(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _id_values(v, key)
    elif key is not None:
        yield key, value


class DemoTemplateIdsHiddenTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.template = await _create_template_with_completed_guides()

    async def test_demo_responses_never_show_template_ids(self):
        template_ids = {
            "user_id": {self.template.id},
            "prescription_id": set(await Prescription.filter(user=self.template).values_list("id", flat=True)),
            "prescription_item_id": set(
                await PrescriptionItem.filter(prescription__user=self.template).values_list("id", flat=True)
            ),
            "guide_id": set(await Guide.filter(user=self.template).values_list("id", flat=True)),
        }
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            login = (await client.post("/api/v1/auth/demo")).json()
            headers = {"Authorization": f"Bearer {login['access_token']}"}
            bodies = [login]
            for path in ("/api/v1/home", "/api/v1/prescriptions", "/api/v1/guides"):
                bodies.append((await client.get(path, headers=headers)).json())
            for prescription_id in await Prescription.filter(user_id=login["user"]["user_id"]).values_list(
                "id", flat=True
            ):
                bodies.append((await client.get(f"/api/v1/prescriptions/{prescription_id}", headers=headers)).json())
                guides = (await client.get(f"/api/v1/prescriptions/{prescription_id}/guides", headers=headers)).json()
                assert all(entry["how_to_take"] is not None for entry in guides["medication"]["content"]["drugs"])
                bodies.append(guides)
            for item_id in await PrescriptionItem.filter(prescription__user_id=login["user"]["user_id"]).values_list(
                "id", flat=True
            ):
                bodies.append((await client.get(f"/api/v1/prescription-items/{item_id}", headers=headers)).json())

        seen = [(key, value) for body in bodies for key, value in _id_values(body) if key in template_ids]
        assert seen  # id 칸을 실제로 훑었는지
        leaked = [(key, value) for key, value in seen if value in template_ids[key]]
        assert leaked == []

    async def test_demo_user_gets_404_for_template_prescriptions(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            token = (await client.post("/api/v1/auth/demo")).json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            for prescription_id in await Prescription.filter(user=self.template).values_list("id", flat=True):
                detail = await client.get(f"/api/v1/prescriptions/{prescription_id}", headers=headers)
                guides = await client.get(f"/api/v1/prescriptions/{prescription_id}/guides", headers=headers)
                assert (detail.status_code, guides.status_code) == (404, 404)


class DemoUnavailableTest(TestCase):
    async def _post_demo(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            return await client.post("/api/v1/auth/demo")

    async def _assert_unavailable(self):
        response = await self._post_demo()

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert response.json() == {"code": "DEMO_UNAVAILABLE", "message": "지금은 둘러보기를 쓸 수 없어요"}
        assert await User.filter(signup_type=SignupType.DEMO).exclude(kakao_id=DEMO_TEMPLATE_KAKAO_ID).count() == 0
        assert await RefreshToken.all().count() == 0

    async def test_503_without_template(self):
        await self._assert_unavailable()

    async def test_503_while_template_guides_are_generating(self):
        await _create_template_drugs()
        await create_demo_template(background_tasks=BackgroundTasks(), now=TEMPLATE_NOW)

        await self._assert_unavailable()

    async def test_503_when_a_template_guide_failed(self):
        template = await _create_template_with_completed_guides()
        failed = await Guide.filter(user=template, guide_type=GuideType.LIFESTYLE).first()
        await Guide.filter(id=failed.id).update(status=GuideStatus.FAILED, content=None)

        await self._assert_unavailable()

    async def test_guides_completed_with_replacements_are_ready(self):
        template = await _create_template_with_completed_guides()
        await Guide.filter(user=template, guide_type=GuideType.MEDICATION).update(
            status=GuideStatus.COMPLETED_WITH_REPLACEMENTS
        )

        response = await self._post_demo()

        assert response.status_code == status.HTTP_200_OK


class DemoLoginAtomicTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.template = await _create_template_with_completed_guides()

    async def test_failure_in_the_middle_leaves_no_demo_user(self):
        async def copy_then_fail(conn, user_id, now):
            await demo_service.copy_demo_prescriptions(conn, user_id, now)
            raise RuntimeError("copy failed")

        with (
            patch("app.services.auth_service.copy_demo_prescriptions", new=copy_then_fail),
            pytest.raises(RuntimeError),
        ):
            await _demo_login()

        demo_users = User.filter(signup_type=SignupType.DEMO).exclude(id=self.template.id)
        assert await demo_users.count() == 0
        assert await UserConsent.exclude(user_id=self.template.id).count() == 0
        assert await HealthProfile.exclude(user_id=self.template.id).count() == 0
        assert await Prescription.exclude(user_id=self.template.id).count() == 0
        assert await Guide.exclude(user_id=self.template.id).count() == 0


async def _post_demo_with(headers: dict[str, str] | None = None):
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
        return await client.post("/api/v1/auth/demo", headers=headers or {})


def _created_demo_users():
    return User.filter(signup_type=SignupType.DEMO).exclude(kakao_id=DEMO_TEMPLATE_KAKAO_ID)


class DemoDisabledTest(TestCase):
    async def test_404_when_demo_is_disabled(self):
        await _create_template_with_completed_guides()

        with patch.object(config, "DEMO_ENABLED", False):
            response = await _post_demo_with()

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"
        assert await _created_demo_users().count() == 0


class DemoIpLimitTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _create_template_with_completed_guides()

    async def test_sixth_demo_from_the_same_ip_is_rate_limited(self):
        for _ in range(demo_service.DEMO_LOGINS_PER_IP_PER_DAY):
            ok = await _post_demo_with({"X-Real-IP": "203.0.113.7"})
            assert ok.status_code == status.HTTP_200_OK

        response = await _post_demo_with({"X-Real-IP": "203.0.113.7"})

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert response.json() == {
            "code": "RATE_LIMITED",
            "message": "오늘은 더 둘러볼 수 없어요. 카카오로 시작해 보세요",
        }
        assert await _created_demo_users().count() == demo_service.DEMO_LOGINS_PER_IP_PER_DAY

    async def test_changing_x_forwarded_for_does_not_bypass_the_limit(self):
        for i in range(demo_service.DEMO_LOGINS_PER_IP_PER_DAY):
            await _post_demo_with({"X-Real-IP": "203.0.113.7", "X-Forwarded-For": f"198.51.100.{i}"})

        response = await _post_demo_with({"X-Real-IP": "203.0.113.7", "X-Forwarded-For": "198.51.100.99"})

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    async def test_another_ip_is_counted_separately(self):
        for _ in range(demo_service.DEMO_LOGINS_PER_IP_PER_DAY):
            await _post_demo_with({"X-Real-IP": "203.0.113.7"})

        response = await _post_demo_with({"X-Real-IP": "203.0.113.8"})

        assert response.status_code == status.HTTP_200_OK

    async def test_unavailable_demo_does_not_use_up_the_limit(self):
        # 원본 가이드가 준비되지 않아 503인 동안 여러 번 눌러도, 준비되면 하루 한도를 그대로 쓸 수 있음
        await Guide.all().update(status=GuideStatus.GENERATING)
        for _ in range(demo_service.DEMO_LOGINS_PER_IP_PER_DAY):
            unavailable = await _post_demo_with({"X-Real-IP": "203.0.113.7"})
            assert unavailable.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        await Guide.all().update(status=GuideStatus.COMPLETED)

        response = await _post_demo_with({"X-Real-IP": "203.0.113.7"})

        assert response.status_code == status.HTTP_200_OK

    async def test_counter_expires_at_next_kst_midnight(self):
        now = datetime(2026, 12, 15, 23, 30, tzinfo=config.TIMEZONE)
        fake = FakeQueue()

        with patch("app.core.queue.get_queue", new=AsyncMock(return_value=fake)):
            count = await demo_service.count_demo_login(ip="203.0.113.7", now=now)

        assert count == 1
        ((key, expire_at),) = fake.expire_at.items()
        assert "20261215" in key and "203.0.113.7" in key
        assert expire_at == datetime(2026, 12, 16, 0, 0, tzinfo=config.TIMEZONE)


class DemoRedisDownTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _create_template_with_completed_guides()
        self.demo_user = await _demo_login()
        self.normal_user = await User.create(
            kakao_id="kakao-redis-down", nickname="일반회원", is_profile_completed=True
        )

    async def test_demo_login_is_503_when_redis_is_unreachable(self):
        with patch("app.core.queue.get_queue", new=AsyncMock(side_effect=ConnectionError("redis down"))):
            response = await _post_demo_with({"X-Real-IP": "203.0.113.7"})

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert response.json() == {"code": "DEMO_UNAVAILABLE", "message": "지금은 둘러보기를 쓸 수 없어요"}
        assert await _created_demo_users().count() == 1  # setUp에서 만든 한 명뿐

    async def test_other_features_work_when_redis_is_unreachable(self):
        with patch("app.core.queue.get_queue", new=AsyncMock(side_effect=ConnectionError("redis down"))):
            async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
                for user in (self.demo_user, self.normal_user):
                    me = await client.get(
                        "/api/v1/users/me", headers={"Authorization": f"Bearer {AccessToken.for_user(user)}"}
                    )
                    assert me.status_code == status.HTTP_200_OK
                    home = await client.get(
                        "/api/v1/home", headers={"Authorization": f"Bearer {AccessToken.for_user(user)}"}
                    )
                    assert home.status_code == status.HTTP_200_OK


class UsersMeIsDemoTest(TestCase):
    async def _me(self, user: User) -> dict:
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            response = await client.get(
                "/api/v1/users/me", headers={"Authorization": f"Bearer {AccessToken.for_user(user)}"}
            )
        assert response.status_code == status.HTTP_200_OK
        return response.json()

    async def test_is_demo_true_for_demo_user(self):
        user = await User.create(
            kakao_id="demo:me", nickname="체험회원me12", signup_type=SignupType.DEMO, is_profile_completed=True
        )

        assert (await self._me(user))["is_demo"] is True

    async def test_is_demo_false_for_kakao_user(self):
        user = await User.create(kakao_id="kakao-me", nickname="일반회원me", is_profile_completed=True)

        assert (await self._me(user))["is_demo"] is False


async def _create_demo_user(suffix: str = "1") -> User:
    return await User.create(
        kakao_id=f"demo:{suffix}", nickname=f"체험회원{suffix}", signup_type=SignupType.DEMO, is_profile_completed=True
    )


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {AccessToken.for_user(user)}"}


DEMO_NOT_ALLOWED_BODY = {"code": "DEMO_NOT_ALLOWED", "message": "카카오로 시작하면 쓸 수 있어요"}


class DemoScanBlockedTest(TestCase):
    async def test_demo_user_cannot_upload_scan(self):
        user = await _create_demo_user()

        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            response = await client.post(
                "/api/v1/scans",
                headers=_auth(user),
                files={"files": ("rx.png", b"not-an-image", "image/png")},
                data={"doc_type": "prescription"},
            )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == DEMO_NOT_ALLOWED_BODY


class DemoRegenerateBlockedTest(TestCase):
    async def test_demo_user_cannot_regenerate_guides(self):
        await _create_template_with_completed_guides()
        user = await _demo_login()
        prescription = await Prescription.filter(user=user).first()

        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            response = await client.post(
                f"/api/v1/prescriptions/{prescription.id}/guides/regenerate", headers=_auth(user)
            )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == DEMO_NOT_ALLOWED_BODY
        # 가이드는 그대로 다 만든 상태
        statuses = set(await Guide.filter(prescription=prescription).values_list("status", flat=True))
        assert statuses <= {GuideStatus.COMPLETED, GuideStatus.COMPLETED_WITH_REPLACEMENTS}


def _manual_body() -> dict:
    """직접 입력 요청(약 이름만 적은 1알·하루 1번, 오늘 시작)."""
    today = datetime.now(config.TIMEZONE).date()
    return {
        "drugs": [
            {
                "drug_id": None,
                "drug_name": "다올정 10mg",
                "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
                "times_per_day": 1,
                "total_days": 7,
                "dosage": {
                    "parsed_by": "user",
                    "as_needed": False,
                    "doses": [{"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}],
                    "cycle": {"type": "daily", "start_date": today.isoformat()},
                },
            }
        ]
    }


async def _post_manual_times(user: User, times: int) -> list:
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
        return [
            await client.post("/api/v1/prescriptions", json=_manual_body(), headers=_auth(user)) for _ in range(times)
        ]


class DemoManualInputLimitTest(TestCase):
    async def test_demo_user_with_samples_gets_three_manual_inputs_then_429(self):
        # 샘플 처방 2건(source=ocr)이 있어도 직접 입력 3번이 남음 (12/15 민정 PR 댓글 답)
        await _create_template_with_completed_guides()
        user = await _demo_login(now=datetime.now(config.TIMEZONE))
        assert await Prescription.filter(user=user).count() == 2

        responses = await _post_manual_times(user, 4)

        assert [r.status_code for r in responses[:3]] == [status.HTTP_201_CREATED] * 3
        assert responses[3].status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert responses[3].json() == {
            "code": "RATE_LIMITED",
            "message": "데모에서는 하루 3번까지 직접 입력할 수 있어요",
        }
        assert await Prescription.filter(user=user, source=PrescriptionSource.MANUAL).count() == 3

    async def test_kakao_user_is_not_limited(self):
        user = await User.create(kakao_id="kakao-manual", nickname="일반입력", is_profile_completed=True)

        responses = await _post_manual_times(user, 4)

        assert [r.status_code for r in responses] == [status.HTTP_201_CREATED] * 4


DEMO_CLOSED_BODY = {"code": "DEMO_CLOSED", "message": "오늘 데모 체험이 마감됐어요. 카카오로 시작해 보세요"}


async def _fill_demo_llm_calls(count: int, *, days_ago: int = 0, purpose: LlmPurpose = LlmPurpose.GUIDE) -> None:
    """오늘(또는 며칠 전) 데모 회원 LLM 호출 기록을 count개 넣습니다."""
    await LlmCallLog.bulk_create(
        [
            LlmCallLog(
                purpose=purpose,
                model="m",
                input_tokens=1,
                output_tokens=1,
                latency_ms=1,
                success=True,
                is_demo=True,
            )
            for _ in range(count)
        ]
    )
    if days_ago:
        await LlmCallLog.all().update(created_at=datetime.now(config.TIMEZONE) - timedelta(days=days_ago))


class DemoDailyAiLimitTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _create_template_with_completed_guides()
        await LlmCallLog.all().delete()  # 견본을 만들며 생긴 기록은 세지 않음
        self.user = await _demo_login(now=datetime.now(config.TIMEZONE))
        self.prescription = await Prescription.filter(user=self.user).first()

    async def _retry(self, user: User):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            return await client.post(f"/api/v1/prescriptions/{self.prescription.id}/guides/retry", headers=_auth(user))

    async def test_manual_input_closed_at_limit(self):
        await _fill_demo_llm_calls(300)

        [response] = await _post_manual_times(self.user, 1)

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert response.json() == DEMO_CLOSED_BODY
        assert not await Prescription.filter(user=self.user, source=PrescriptionSource.MANUAL).exists()

    async def test_manual_input_open_below_limit(self):
        await _fill_demo_llm_calls(299)

        [response] = await _post_manual_times(self.user, 1)

        assert response.status_code == status.HTTP_201_CREATED

    async def test_yesterdays_calls_do_not_count(self):
        await _fill_demo_llm_calls(300, days_ago=1)

        [response] = await _post_manual_times(self.user, 1)

        assert response.status_code == status.HTTP_201_CREATED

    async def test_guide_retry_closed_at_limit(self):
        await _fill_demo_llm_calls(300)

        response = await self._retry(self.user)

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert response.json() == DEMO_CLOSED_BODY

    async def test_guide_retry_open_below_limit(self):
        # 상한 아래면 원래 흐름: 샘플 가이드는 다 만든 상태라 409
        response = await self._retry(self.user)

        assert response.status_code == status.HTTP_409_CONFLICT

    async def test_kakao_user_not_affected(self):
        await _fill_demo_llm_calls(300)
        kakao = await User.create(kakao_id="kakao-ai", nickname="일반AI", is_profile_completed=True)

        [response] = await _post_manual_times(kakao, 1)

        assert response.status_code == status.HTTP_201_CREATED

    async def test_embedding_calls_do_not_count(self):
        # 임베딩은 데모 비용 구분용으로만 기록하고, 질문 하나가 여러 번으로 세어지지 않게 상한에서는 뺌
        await _fill_demo_llm_calls(300, purpose=LlmPurpose.EMBED)

        [response] = await _post_manual_times(self.user, 1)

        assert response.status_code == status.HTTP_201_CREATED

    async def test_kakao_calls_do_not_count(self):
        await _fill_demo_llm_calls(300)
        await LlmCallLog.all().update(is_demo=False)

        [response] = await _post_manual_times(self.user, 1)

        assert response.status_code == status.HTTP_201_CREATED


class DemoProfileImageBlockedTest(TestCase):
    """데모 회원은 프로필 사진을 올릴 수 없음. 닉네임 수정은 그대로 (12/17 팀장 결정)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.store = LocalFileStore("uploads/test_demo_profiles")
        app.dependency_overrides[get_profile_file_store] = lambda: self.store

    async def asyncTearDown(self):
        app.dependency_overrides.pop(get_profile_file_store, None)
        await self.store.delete_prefix("profiles")
        await super().asyncTearDown()

    async def _patch_me(self, user: User, **kwargs):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            return await client.patch("/api/v1/users/me", headers=_auth(user), **kwargs)

    async def test_demo_user_cannot_upload_profile_image(self):
        user = await _create_demo_user()

        response = await self._patch_me(
            user, data={"nickname": "바꾼이름"}, files={"profile_image": ("a.png", _png_bytes(), "image/png")}
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == DEMO_NOT_ALLOWED_BODY
        saved = await User.get(id=user.id)
        assert (saved.profile_image_url, saved.nickname) == (None, user.nickname)

    async def test_demo_user_can_change_nickname(self):
        user = await _create_demo_user()

        response = await self._patch_me(user, data={"nickname": "바꾼이름"})

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["nickname"] == "바꾼이름"


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(120, 180, 220)).save(buf, format="PNG")
    return buf.getvalue()


class DemoCleanupTest(TestCase):
    """만든 지 24시간 지난 데모 회원 삭제(명세 4장 `POST /auth/demo` '24시간 정리')."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.template = await _create_template_with_completed_guides()
        self.now = datetime.now(config.TIMEZONE)

    async def _demo_created_hours_ago(self, hours: int) -> User:
        user = await _demo_login(now=self.now)
        await User.filter(id=user.id).update(created_at=self.now - timedelta(hours=hours))
        return user

    async def test_deletes_demo_user_and_all_their_data(self):
        user = await self._demo_created_hours_ago(25)
        guide = await Guide.filter(user=user).first()
        await GuideAttempt.create(guide=guide, attempt_no=1, attempt_type=AttemptType.USER_RETRY)
        await Feedback.create(user=user, target_type=FeedbackTarget.GUIDE, guide=guide, rating=FeedbackRating.HELPFUL)
        await LlmCallLog.create(
            user=user, purpose=LlmPurpose.GUIDE, model="m", input_tokens=1, output_tokens=1, latency_ms=1,
            success=True, is_demo=True,
        )  # fmt: skip
        prescription_ids = list(await Prescription.filter(user=user).values_list("id", flat=True))
        assert await RefreshToken.filter(user=user).exists()
        assert await DailyFlower.filter(user=user).exists()

        deleted = await demo_service.purge_expired_demo_users(self.now)

        assert deleted == 1
        assert not await User.filter(id=user.id).exists()
        for model in (Prescription, IntakeLog, DailyFlower, Guide, Feedback, RefreshToken, UserConsent, HealthProfile):
            assert not await model.filter(user_id=user.id).exists(), model.__name__
        assert not await PrescriptionItem.filter(prescription_id__in=prescription_ids).exists()
        assert not await GuideAttempt.filter(guide_id=guide.id).exists()
        # 비용 기록은 남고 데모로 구분됨
        log = await LlmCallLog.get()
        assert (log.user_id, log.is_demo) == (None, True)

    async def test_keeps_recent_demo_template_and_kakao_users(self):
        recent = await self._demo_created_hours_ago(23)
        await User.filter(id=self.template.id).update(created_at=self.now - timedelta(days=30))
        kakao = await User.create(kakao_id="kakao-old", nickname="오래된회원", is_profile_completed=True)
        await User.filter(id=kakao.id).update(created_at=self.now - timedelta(days=30))

        deleted = await demo_service.purge_expired_demo_users(self.now)

        assert deleted == 0
        assert await User.filter(id__in=[recent.id, self.template.id, kakao.id]).count() == 3


# ---- 챗봇 (명세 7-6 비고: 데모 회원은 하루 10개, 차감 규칙은 같음. 4장: 데모 전체 상한) ----
class DemoChatTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        reset_prompt_cache()
        await PromptVersion.all().delete()
        await register_prompts("claude-haiku-5-5")
        self.demo = await _create_demo_user()
        self.kakao = await User.create(kakao_id="kakao-chat-demo", nickname="일반챗봇", is_profile_completed=True)
        # 근거 검색(임베딩)과 LLM은 실제로 부르지 않음
        self.search = patch.object(chat_service, "search_chunks", new=AsyncMock(return_value=[]))
        self.search.start()
        llm = LlmClient(
            FakeAnthropic([stream_response(["답"]) for _ in range(3)]), model="claude-haiku-5-5", max_concurrency=4
        )
        app.dependency_overrides[get_chat_llm] = lambda: (lambda: llm)

    async def asyncTearDown(self):
        self.search.stop()
        app.dependency_overrides.pop(get_chat_llm, None)
        await super().asyncTearDown()

    async def _used(self, user: User, count: int, *, counts_toward_quota: bool = True) -> ChatSession:
        session = await ChatSession.create(user=user)
        for i in range(count):
            await ChatMessage.create(
                session=session, role=ChatRole.USER, content=f"질문 {i}", counts_toward_quota=counts_toward_quota
            )
        return session

    async def _ask(self, user: User, session: ChatSession):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
            return await client.post(
                f"/api/v1/chat/sessions/{session.id}/messages", json={"content": "약 먹고 산책해도 되나요?"},
                headers=_auth(user),
            )  # fmt: skip

    async def test_demo_11th_question_is_rate_limited(self):
        session = await self._used(self.demo, 10)

        response = await self._ask(self.demo, session)

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert response.json() == {"code": "RATE_LIMITED", "message": CHAT_RATE_LIMIT_MESSAGE}

    async def test_demo_10th_question_is_allowed(self):
        session = await self._used(self.demo, 9)

        response = await self._ask(self.demo, session)

        assert response.status_code == status.HTTP_200_OK

    async def test_demo_uncounted_questions_do_not_count(self):
        # 응급·범위 밖·실패(counts_toward_quota=False)는 데모도 세지 않음
        session = await self._used(self.demo, 10, counts_toward_quota=False)

        response = await self._ask(self.demo, session)

        assert response.status_code == status.HTTP_200_OK

    async def test_kakao_user_keeps_50(self):
        session = await self._used(self.kakao, 10)

        response = await self._ask(self.kakao, session)

        assert response.status_code == status.HTTP_200_OK

    async def test_demo_question_closed_at_demo_ai_limit(self):
        await _fill_demo_llm_calls(300)

        response = await self._ask(self.demo, await self._used(self.demo, 0))

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert response.json() == DEMO_CLOSED_BODY
        assert not await ChatMessage.filter(session__user_id=self.demo.id).exists()  # 질문 행도 안 남김

    async def test_demo_question_open_below_demo_ai_limit(self):
        await _fill_demo_llm_calls(299)

        response = await self._ask(self.demo, await self._used(self.demo, 0))

        assert response.status_code == status.HTTP_200_OK

    async def test_kakao_question_not_affected_by_demo_ai_limit(self):
        await _fill_demo_llm_calls(300)

        response = await self._ask(self.kakao, await self._used(self.kakao, 0))

        assert response.status_code == status.HTTP_200_OK


class DemoLimitsOffTest(TestCase):
    """데모데이 스위치(`DEMO_LIMITS_OFF`)를 켜면 데모 회원 한도를 모두 풉니다. 막은 기능(403)은 그대로."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _create_template_with_completed_guides()
        await LlmCallLog.all().delete()
        self.switch = patch.object(config, "DEMO_LIMITS_OFF", True)
        self.switch.start()

    async def asyncTearDown(self):
        self.switch.stop()
        await super().asyncTearDown()

    async def test_same_ip_is_not_limited(self):
        for _ in range(demo_service.DEMO_LOGINS_PER_IP_PER_DAY + 3):
            response = await _post_demo_with({"X-Real-IP": "203.0.113.7"})
            assert response.status_code == status.HTTP_200_OK

    async def test_manual_input_is_not_limited(self):
        user = await _demo_login(now=datetime.now(config.TIMEZONE))

        responses = await _post_manual_times(user, 5)

        assert [r.status_code for r in responses] == [status.HTTP_201_CREATED] * 5

    async def test_demo_ai_budget_is_not_applied(self):
        user = await _demo_login(now=datetime.now(config.TIMEZONE))
        await _fill_demo_llm_calls(300)

        [response] = await _post_manual_times(user, 1)

        assert response.status_code == status.HTTP_201_CREATED

    async def test_demo_chat_limit_becomes_general_limit(self):
        user = await _create_demo_user()

        assert demo_limits.daily_chat_limit(user) == DAILY_CHAT_LIMIT

    async def test_blocked_features_stay_blocked(self):
        user = await _create_demo_user()

        with pytest.raises(AppError) as e:
            demo_limits.ensure_not_demo(user)

        assert e.value.status_code == status.HTTP_403_FORBIDDEN
