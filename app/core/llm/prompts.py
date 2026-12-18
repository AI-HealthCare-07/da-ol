"""프롬프트 버전 관리 (NFR-017, API 명세서 7-7 비고).

- 본문은 prompts/{kind}_{version}.md 파일로 두고 git으로 관리합니다.
- prompt_versions 행은 배포·로컬 준비 때 scripts/llm/register_prompts.py가 만듭니다. 실행 중에는 만들지 않습니다.
- 동일한 `(kind, version)`에서 본문이 변경되면 등록이 실패하므로, 이력 재현이 가능하도록 새 버전 파일(`_v2`)을 생성합니다.
- 모델만 변경되면 행의 모델만 수정합니다. 호출마다 실제 모델은 `llm_call_logs.model`에 기록됩니다.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core import config
from app.models.enums import PromptKind
from app.models.guides import PromptVersion

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


class PromptNotRegistered(Exception):  # noqa: N818 (등록 안 됨을 그대로 드러내는 이름)
    """prompt_versions에 행이 없음 → 등록 스크립트를 먼저 실행해야 함."""


class PromptMismatch(Exception):  # noqa: N818
    """같은 버전의 본문이 이미 등록된 행과 다름 → 새 버전 파일을 만들어야 함."""


@dataclass(frozen=True)
class PromptRef:
    kind: PromptKind
    version: str

    @property
    def name(self) -> str:
        return f"{self.kind.value}_{self.version}"


PARSE_DOCUMENT_V1 = PromptRef(PromptKind.PARSE_DOCUMENT, "v1")
GUIDE_MEDICATION_V1 = PromptRef(PromptKind.GUIDE_MEDICATION, "v1")
GUIDE_MEDICATION_V2 = PromptRef(PromptKind.GUIDE_MEDICATION, "v2")
GUIDE_MEDICATION_V3 = PromptRef(PromptKind.GUIDE_MEDICATION, "v3")
GUIDE_MEDICATION_V4 = PromptRef(PromptKind.GUIDE_MEDICATION, "v4")
GUIDE_MEDICATION_V5 = PromptRef(PromptKind.GUIDE_MEDICATION, "v5")
GUIDE_LIFESTYLE_V2 = PromptRef(PromptKind.GUIDE_LIFESTYLE, "v2")
CHAT_V1 = PromptRef(PromptKind.CHAT, "v1")


def prompt_model(ref: PromptRef) -> str:
    """프롬프트별 호출 모델을 반환합니다. 복약 가이드 v2~v5만 `LLM_GUIDE_MEDICATION_MODEL`, 나머지는 `LLM_MODEL`입니다(12/16 회의 안건 1)."""
    if ref in (GUIDE_MEDICATION_V2, GUIDE_MEDICATION_V3, GUIDE_MEDICATION_V4, GUIDE_MEDICATION_V5):
        return config.LLM_GUIDE_MEDICATION_MODEL
    return config.LLM_MODEL


_ids: dict[PromptRef, int] = {}


def load_prompt_text(ref: PromptRef, prompt_dir: Path = PROMPT_DIR) -> str:
    return (prompt_dir / f"{ref.name}.md").read_text(encoding="utf-8")


def _ref_from_stem(stem: str) -> PromptRef:
    kind, sep, version = stem.rpartition("_v")
    if not sep:
        raise ValueError(f"프롬프트 파일 이름은 kind_vN.md 형식이어야 해요: {stem}")
    return PromptRef(PromptKind(kind), f"v{version}")  # 없는 kind면 ValueError


async def get_prompt_version_id(ref: PromptRef) -> int:
    if ref not in _ids:
        row = await PromptVersion.get_or_none(kind=ref.kind, version=ref.version)
        if row is None:
            raise PromptNotRegistered(ref.name)
        _ids[ref] = row.id
    return _ids[ref]


def reset_prompt_cache() -> None:
    _ids.clear()


async def register_prompts(model: str | None = None, prompt_dir: Path = PROMPT_DIR) -> list[str]:
    """폴더의 프롬프트 파일을 등록하고 새로 만들거나 모델을 수정한 이름을 반환합니다.

    model이 없으면 프롬프트별 모델(`prompt_model()`), 있으면 모든 파일에 해당 모델(테스트용)로 등록합니다.
    """
    changed = []
    for path in sorted(prompt_dir.glob("*.md")):
        ref = _ref_from_stem(path.stem)
        content = path.read_text(encoding="utf-8")
        target_model = model or prompt_model(ref)
        row = await PromptVersion.get_or_none(kind=ref.kind, version=ref.version)
        if row is None:
            await PromptVersion.create(kind=ref.kind, version=ref.version, content=content, model=target_model)
            changed.append(ref.name)
        elif row.content != content:
            raise PromptMismatch(ref.name)
        elif row.model != target_model:
            # 배포 모델 변경 반영(배포 DB의 Haiku guide_medication_v2 행). 호출별 실제 모델은 llm_call_logs.model에 기록
            await PromptVersion.filter(id=row.id).update(model=target_model)
            changed.append(f"{ref.name}(모델 변경)")
    return changed
