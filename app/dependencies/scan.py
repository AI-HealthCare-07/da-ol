"""scan 라우터가 쓰는 의존성. `Depends(get_scan_deps)`로 scan_service에 넘길 부품 묶음을 만듭니다."""

from functools import lru_cache

from tortoise import timezone

from app.core import config
from app.core.llm.client import build_llm_client
from app.dtos.prescription import DoseIn
from app.dtos.scan import DocType
from app.repositories.drug_repository import DrugRepository
from app.repositories.scan_repository import ScanRepository
from app.services.instruction_parser import RuleInstructionParser
from app.services.prescription_service import create_prescription, fill_default_meals
from app.services.scan_service import Deps, Structurer
from app.services.structurer import ClaudeStructurer


class NotConnected:
    """아직 연결되지 않은 부품의 자리 채움 객체.

    OCR·파일 저장소의 실제 구현은 뒤에 연결됩니다(예: FileStore는 #65). LLM 키가 없는 환경(CI 등)에서는
    LLM 정리기 자리에도 씁니다. 호출되면 조용히 넘어가지 않고 RuntimeError를 냅니다.
    """

    async def read_page(self, image: bytes):
        raise RuntimeError("OCR이 아직 연결되지 않았어요")

    async def structure(self, numbered_lines: list[str], doc_type: DocType, *, user_id: int | None) -> str:
        raise RuntimeError("LLM 구조화가 아직 연결되지 않았어요")

    async def delete_pages(self, scan_id: int) -> None:
        raise RuntimeError("파일 저장소가 아직 연결되지 않았어요")


@lru_cache(maxsize=1)
def _structurer() -> Structurer:
    """LLM 정리기는 앱 전체에서 하나만 만듭니다. 요청마다 만들면 LlmClient의 동시 호출 제한(Semaphore)이 사라져요."""
    if not config.ANTHROPIC_API_KEY:
        return NotConnected()  # 키가 없으면 문서 종류 다시 고르기는 structure_error로 끝남
    return ClaudeStructurer(build_llm_client())


def get_scan_deps() -> Deps:
    return Deps(
        repo=ScanRepository(),
        ocr=NotConnected(),
        llm=_structurer(),
        catalog=DrugRepository(),
        instructions=RuleInstructionParser(),
        files=NotConnected(),
        now=timezone.now,
    )


def fill_default_meal_dicts(doses: list[dict], times_per_day: int | None) -> list[dict]:
    """scan_service는 복용 칸을 dict로 다루고 prescription_service.fill_default_meals는 DoseIn을 받아서, 사이에서 바꿔 줌."""
    filled = fill_default_meals([DoseIn.model_validate(d) for d in doses], times_per_day)
    return [d.model_dump(mode="json") for d in filled]


def get_fill_default_meals():
    """GET /scans에서 끼니 기본값을 채우는 함수. 테스트에서 dependency_overrides로 바꿀 수 있게 의존성으로 둠."""
    return fill_default_meal_dicts


def get_create_prescription():
    """확정 때 처방을 저장하는 함수. 테스트에서 dependency_overrides로 가짜로 바꿀 수 있게 의존성으로 둠."""
    return create_prescription
