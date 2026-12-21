"""프롬프트 등록·조회(app/core/llm/prompts.py) 테스트. 테스트 DB를 씁니다."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from tortoise.contrib.test import TestCase

from app.core import config
from app.core.llm.prompts import (
    PARSE_DOCUMENT_V1,
    PromptMismatch,
    PromptNotRegistered,
    get_prompt_version_id,
    register_prompts,
    reset_prompt_cache,
)
from app.models.enums import PromptKind
from app.models.guides import PromptVersion


class TestPrompts(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        reset_prompt_cache()
        await PromptVersion.all().delete()
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        (self.dir / "parse_document_v1.md").write_text("본문 1", encoding="utf-8")

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()
        await super().asyncTearDown()

    async def test_register_creates_row(self):
        assert await register_prompts("m", self.dir) == ["parse_document_v1"]
        row = await PromptVersion.get(kind=PromptKind.PARSE_DOCUMENT, version="v1")
        assert row.content == "본문 1"
        assert row.model == "m"

    async def test_register_same_content_is_noop(self):
        await register_prompts("m", self.dir)
        assert await register_prompts("m", self.dir) == []
        assert await PromptVersion.all().count() == 1

    async def test_register_changed_content_fails(self):
        await register_prompts("m", self.dir)
        (self.dir / "parse_document_v1.md").write_text("본문 2", encoding="utf-8")
        with self.assertRaises(PromptMismatch):
            await register_prompts("m", self.dir)

    async def test_register_changed_model_updates_row(self):
        """본문이 같고 모델만 다르면 행의 모델만 수정합니다(배포 DB의 Haiku guide_medication_v2 행)."""
        await register_prompts("m", self.dir)
        assert await register_prompts("m2", self.dir) == ["parse_document_v1(모델 변경)"]
        row = await PromptVersion.get(kind=PromptKind.PARSE_DOCUMENT, version="v1")
        assert (row.content, row.model) == ("본문 1", "m2")
        assert await PromptVersion.all().count() == 1

    async def test_register_uses_prompt_model(self):
        """모델을 지정하지 않으면 프롬프트별 모델로 등록합니다(복약 가이드 v2만 따로 정함)."""
        (self.dir / "guide_medication_v2.md").write_text("본문 2", encoding="utf-8")
        with patch.object(config, "LLM_GUIDE_MEDICATION_MODEL", "guide-model"):
            await register_prompts(prompt_dir=self.dir)
        medication = await PromptVersion.get(kind=PromptKind.GUIDE_MEDICATION, version="v2")
        parse = await PromptVersion.get(kind=PromptKind.PARSE_DOCUMENT, version="v1")
        assert (medication.model, parse.model) == ("guide-model", config.LLM_MODEL)

    async def test_get_id_missing_raises(self):
        with self.assertRaises(PromptNotRegistered):
            await get_prompt_version_id(PARSE_DOCUMENT_V1)

    async def test_get_id_after_register(self):
        await register_prompts("m", self.dir)
        row = await PromptVersion.get(kind=PromptKind.PARSE_DOCUMENT, version="v1")
        assert await get_prompt_version_id(PARSE_DOCUMENT_V1) == row.id

    async def test_unknown_kind_file_fails(self):
        (self.dir / "nope_v1.md").write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            await register_prompts("m", self.dir)
