import pytest

from app.dependencies.scan import get_scan_deps
from app.dtos.scan import DocType
from app.repositories.drug_repository import DrugRepository
from app.repositories.scan_repository import ScanRepository
from app.services.instruction_parser import RuleInstructionParser


async def test_get_scan_deps_builds_real_parts():
    deps = get_scan_deps()

    assert isinstance(deps.repo, ScanRepository)
    assert isinstance(deps.catalog, DrugRepository)
    assert isinstance(deps.instructions, RuleInstructionParser)


async def test_get_scan_deps_unconnected_parts_raise():
    deps = get_scan_deps()

    with pytest.raises(RuntimeError):
        await deps.files.delete_pages(1)
    with pytest.raises(RuntimeError):
        await deps.llm.structure([], DocType.PRESCRIPTION)
    with pytest.raises(RuntimeError):
        await deps.ocr.read_page(b"")
