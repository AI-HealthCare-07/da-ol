"""llm_call_logs.is_demo(REQ-USER-014, ERD [2차]) 테스트. docker compose의 db가 켜져 있어야 합니다."""

from tortoise.contrib.test import TestCase

from app.models.enums import LlmPurpose
from app.models.llm_logs import LlmCallLog


async def _create_log(**values) -> LlmCallLog:
    return await LlmCallLog.create(
        purpose=LlmPurpose.CHAT,
        model="test-model",
        input_tokens=1,
        output_tokens=1,
        latency_ms=1,
        success=True,
        **values,
    )


class LlmCallLogIsDemoTest(TestCase):
    async def test_is_demo_defaults_to_false(self):
        log = await _create_log()

        saved = await LlmCallLog.get(id=log.id)

        self.assertFalse(saved.is_demo)

    async def test_is_demo_true_is_saved(self):
        log = await _create_log(is_demo=True)

        saved = await LlmCallLog.get(id=log.id)

        self.assertTrue(saved.is_demo)
