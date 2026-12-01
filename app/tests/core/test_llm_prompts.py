"""프롬프트 등록·조회(app/core/llm/prompts.py) 테스트. 테스트 DB를 씁니다."""

import tempfile
from pathlib import Path

from tortoise.contrib.test import TestCase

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

    async def test_register_changed_model_fails(self):
        await register_prompts("m", self.dir)
        with self.assertRaises(PromptMismatch):
            await register_prompts("m2", self.dir)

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
