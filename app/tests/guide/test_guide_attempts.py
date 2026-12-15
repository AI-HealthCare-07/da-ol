"""가이드 시도 기록 guide_attempts (VERI-006, 명세 6-5) 테스트. 테스트 DB를 사용합니다."""

from unittest.mock import patch

from tortoise.contrib.test import TestCase

from app.models.enums import AttemptType, GuideType, PrescriptionSource
from app.models.guides import Guide, GuideAttempt
from app.models.prescriptions import Prescription
from app.models.users import User
from app.services.guide_attempt import attempt_reasons, record_guide_attempt


def test_attempt_reasons_drop_drug_name_and_llm_words():
    """문장 원문·약 이름은 저장하지 않아요: drug_name은 빼고, unknown_drug의 detail(LLM이 쓴 약 이름)은 비움."""
    reasons = [
        {
            "type": "unknown_drug",
            "drug_name": "가상캡슐",
            "prescription_item_id": 1,
            "item_id": "d1-c1",
            "detail": "타이레놀",
        },
        {
            "type": "no_source",
            "drug_name": "가상캡슐",
            "prescription_item_id": 1,
            "item_id": None,
            "detail": "has_public_data",
        },
    ]

    assert attempt_reasons(reasons) == [
        {"type": "unknown_drug", "prescription_item_id": 1, "item_id": "d1-c1", "detail": None},
        {"type": "no_source", "prescription_item_id": 1, "item_id": None, "detail": "has_public_data"},
    ]


class GuideAttemptModelTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        user = await User.create(kakao_id="kakao-attempt", nickname="시도기록", is_profile_completed=True)
        prescription = await Prescription.create(user=user, source=PrescriptionSource.MANUAL)
        self.guide = await Guide.create(user=user, prescription=prescription, guide_type=GuideType.MEDICATION)

    async def test_create_and_read_attempt(self):
        await GuideAttempt.create(
            guide=self.guide,
            attempt_no=1,
            attempt_type=AttemptType.INITIAL,
            verify_passed=False,
            failure_reasons=[{"type": "forbidden", "prescription_item_id": 1, "item_id": "d1-h1", "detail": "x"}],
            verify_ms=12,
        )

        row = await GuideAttempt.get(guide_id=self.guide.id)
        assert (row.attempt_no, row.attempt_type, row.verify_passed, row.verify_ms) == (
            1,
            AttemptType.INITIAL,
            False,
            12,
        )
        assert row.failure_reasons[0]["item_id"] == "d1-h1"
        assert row.error_message is None
        assert row.prompt_version_id is None

    async def test_record_saves_verify_result(self):
        result = {
            "passed": False,
            "fail_reasons": [
                {
                    "type": "forbidden",
                    "drug_name": "가상캡슐",
                    "prescription_item_id": 502,
                    "item_id": "d1-h1",
                    "detail": "복용 중단 권유 표현",
                }
            ],
            "duration_ms": 7,
        }

        await record_guide_attempt(
            self.guide.id, attempt_type=AttemptType.INITIAL, prompt_version_id=None, result=result
        )

        row = await GuideAttempt.get(guide_id=self.guide.id)
        assert (row.attempt_no, row.verify_passed, row.verify_ms, row.error_message) == (1, False, 7, None)
        assert row.failure_reasons == [
            {"type": "forbidden", "prescription_item_id": 502, "item_id": "d1-h1", "detail": "복용 중단 권유 표현"}
        ]

    async def test_record_numbers_attempts_per_guide(self):
        for _ in range(2):
            await record_guide_attempt(
                self.guide.id,
                attempt_type=AttemptType.USER_RETRY,
                prompt_version_id=None,
                result={"passed": True, "fail_reasons": [], "duration_ms": 1},
            )

        rows = await GuideAttempt.filter(guide_id=self.guide.id).order_by("attempt_no")
        assert [(r.attempt_no, r.attempt_type) for r in rows] == [
            (1, AttemptType.USER_RETRY),
            (2, AttemptType.USER_RETRY),
        ]

    async def test_record_error_without_result(self):
        await record_guide_attempt(
            self.guide.id,
            attempt_type=AttemptType.INITIAL,
            prompt_version_id=None,
            error=TimeoutError("30초 넘음 — 본문은 저장 안 함"),
        )

        row = await GuideAttempt.get(guide_id=self.guide.id)
        assert (row.verify_passed, row.failure_reasons, row.error_message, row.verify_ms) == (
            None,
            None,
            "TimeoutError",
            None,
        )

    async def test_record_db_error_does_not_raise(self):
        with patch.object(GuideAttempt, "create", side_effect=RuntimeError("db down")):
            await record_guide_attempt(self.guide.id, attempt_type=AttemptType.INITIAL, prompt_version_id=None)

        assert await GuideAttempt.filter(guide_id=self.guide.id).count() == 0

    def test_attempt_types_match_erd(self):
        assert [t.value for t in AttemptType] == [
            "initial",
            "auto_regenerate",
            "error_retry",
            "manual_regenerate",
            "user_retry",
        ]
