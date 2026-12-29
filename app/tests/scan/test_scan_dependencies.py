import pytest

from app.core.config import Config
from app.dependencies import scan as scan_deps
from app.dependencies.scan import NotConnected, get_scan_deps
from app.dtos.scan import DocType
from app.repositories.drug_repository import DrugRepository
from app.repositories.scan_repository import ScanRepository
from app.services.file_store import LocalFileStore
from app.services.instruction_parser import RuleInstructionParser
from app.services.scan_files import ScanPageFiles
from app.services.structurer import ClaudeStructurer


@pytest.fixture
def api_key(monkeypatch):
    """LLM 키 값을 테스트마다 정하고, 앱 전체에 하나만 두는 정리기 캐시를 앞뒤로 비움."""

    def set_key(value: str) -> None:
        monkeypatch.setattr(scan_deps.config, "ANTHROPIC_API_KEY", value)
        scan_deps._structurer.cache_clear()

    yield set_key
    scan_deps._structurer.cache_clear()


@pytest.fixture
def store(tmp_path):
    return LocalFileStore(tmp_path)


async def test_get_scan_deps_builds_real_parts(store):
    deps = get_scan_deps(store)

    assert isinstance(deps.repo, ScanRepository)
    assert isinstance(deps.catalog, DrugRepository)
    assert isinstance(deps.instructions, RuleInstructionParser)
    assert isinstance(deps.files, ScanPageFiles)  # 원본 삭제가 파일 저장소에 연결됨(#65)
    assert deps.files._pdf_page_paths == deps.repo.pdf_page_paths  # 읽기 전 PDF 그리기가 문서의 PDF 행을 봄(NFR-002)


async def test_repo_reads_page_images_from_store(store):
    await store.save("scans/x/page-1.png", b"png")

    assert await get_scan_deps(store).repo._read_file("scans/x/page-1.png") == b"png"


def test_ocr_not_connected_without_clova_settings(monkeypatch):
    monkeypatch.setattr(scan_deps.config, "CLOVA_OCR_URL", "")
    scan_deps._ocr.cache_clear()
    try:
        assert isinstance(scan_deps._ocr(), NotConnected)
    finally:
        scan_deps._ocr.cache_clear()


async def test_not_connected_parts_raise():
    part = NotConnected()

    with pytest.raises(RuntimeError):
        await part.delete_pages(1)
    with pytest.raises(RuntimeError):
        await part.structure([], DocType.PRESCRIPTION, user_id=7)  # run_scan_job과 같은 인자로 불러도 TypeError가 아님
    with pytest.raises(RuntimeError):
        await part.read_page(b"")


def test_llm_is_claude_structurer_and_shared_when_key_set(api_key, store):
    api_key("test-key-not-real")  # 객체만 만들고 API는 부르지 않음

    first, second = get_scan_deps(store), get_scan_deps(store)

    assert isinstance(first.llm, ClaudeStructurer)
    assert first.llm is second.llm  # 요청마다 새로 만들면 동시 호출 제한이 사라짐


async def test_ocr_slots_shared_and_sized_from_config(store):
    # 설정 객체는 바꾸지 않음: 실패 메시지에 설정 전체(키 포함)가 찍힐 수 있어서 개수만 꺼내 씀
    size = scan_deps.config.OCR_MAX_CONCURRENCY
    scan_deps._ocr_slots.cache_clear()
    try:
        first, second = get_scan_deps(store), get_scan_deps(store)

        assert first.ocr_slots is second.ocr_slots  # 처방마다 새로 만들면 동시 호출 제한이 사라짐
        for _ in range(size):
            await first.ocr_slots.acquire()
        assert first.ocr_slots.locked()  # 설정한 수만큼 자리가 참
    finally:
        scan_deps._ocr_slots.cache_clear()


def test_concurrency_defaults():
    # #282 6장: 개발용 키에서 CLOVA는 동시 5건까지 성공, Claude는 서버 전체 10건(NFR-002)
    assert Config.model_fields["OCR_MAX_CONCURRENCY"].default == 5
    assert Config.model_fields["LLM_MAX_CONCURRENCY"].default == 10


def test_concurrency_at_least_one():
    # 0이면 세마포어가 자리를 하나도 안 줘서 모든 처방 읽기가 90초 뒤 timeout이 됨(#288 리뷰). 설정 객체는 만들지 않고 칸 조건만 봄
    for name in ("OCR_MAX_CONCURRENCY", "LLM_MAX_CONCURRENCY"):
        lower = [getattr(m, "ge", None) for m in Config.model_fields[name].metadata]
        assert 1 in lower, name


def test_llm_not_connected_without_key(api_key, store):
    api_key("")

    assert isinstance(get_scan_deps(store).llm, NotConnected)


def test_fill_default_meals_adapter_fills_dict_doses():
    """scan_service는 끼니 채우기에 dict를 넘기고 민정 함수는 DoseIn을 받으므로, 어댑터가 dict와 DoseIn을 오가며 바꿔 줌"""
    fill = scan_deps.get_fill_default_meals()
    doses = [{"dose_no": i, "meal": None, "timing": "after_meal", "offset_min": 30} for i in (1, 2, 3)]

    filled = fill(doses, 3)

    assert [d["meal"] for d in filled] == ["breakfast", "lunch", "dinner"]
    assert all(isinstance(d, dict) for d in filled)


def test_fill_default_meals_adapter_leaves_other_cases_unchanged():
    fill = scan_deps.get_fill_default_meals()
    doses = [{"dose_no": i, "meal": None, "timing": "after_meal", "offset_min": 30} for i in (1, 2)]

    assert fill(doses, 2) == doses
