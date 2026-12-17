"""프롬프트 버전 관리 (NFR-017, API 명세서 7-7 비고).

- 본문은 prompts/{kind}_{version}.md 파일로 두고 git으로 관리합니다.
- prompt_versions 행은 배포·로컬 준비 때 scripts/llm/register_prompts.py가 만듭니다. 실행 중에는 만들지 않습니다.
- 같은 (kind, version)인데 본문이나 모델이 바뀌면 등록이 실패합니다. 기록을 재현할 수 있게 새 버전 파일(_v2)을 만듭니다.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.models.enums import PromptKind
from app.models.guides import PromptVersion

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


class PromptNotRegistered(Exception):  # noqa: N818 (등록 안 됨을 그대로 드러내는 이름)
    """prompt_versions에 행이 없음 → 등록 스크립트를 먼저 실행해야 함."""


class PromptMismatch(Exception):  # noqa: N818
    """같은 버전의 본문·모델이 이미 등록된 행과 다름 → 새 버전 파일을 만들어야 함."""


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
GUIDE_LIFESTYLE_V2 = PromptRef(PromptKind.GUIDE_LIFESTYLE, "v2")
CHAT_V1 = PromptRef(PromptKind.CHAT, "v1")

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


async def register_prompts(model: str, prompt_dir: Path = PROMPT_DIR) -> list[str]:
    """폴더의 프롬프트 파일을 등록하고 새로 만든 이름을 돌려줍니다."""
    created = []
    for path in sorted(prompt_dir.glob("*.md")):
        ref = _ref_from_stem(path.stem)
        content = path.read_text(encoding="utf-8")
        row = await PromptVersion.get_or_none(kind=ref.kind, version=ref.version)
        if row is None:
            await PromptVersion.create(kind=ref.kind, version=ref.version, content=content, model=model)
            created.append(ref.name)
        elif row.content != content or row.model != model:
            raise PromptMismatch(ref.name)
    return created
