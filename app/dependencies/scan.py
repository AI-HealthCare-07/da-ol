"""scan 라우터가 쓰는 의존성. `Depends(get_scan_deps)`로 scan_service에 넘길 부품 묶음을 만듭니다."""

from tortoise import timezone

from app.dtos.scan import DocType
from app.repositories.drug_repository import DrugRepository
from app.repositories.scan_repository import ScanRepository
from app.services.instruction_parser import RuleInstructionParser
from app.services.scan_service import Deps


class NotConnected:
    """아직 연결되지 않은 부품의 자리 채움 객체.

    OCR·LLM 구조화·파일 저장소의 실제 구현은 뒤에 연결됩니다(예: FileStore는 #65, LLM Structurer).
    그때까지 호출되면 조용히 넘어가지 않고 RuntimeError를 냅니다.
    """

    async def read_page(self, image: bytes):
        raise RuntimeError("OCR이 아직 연결되지 않았어요")

    async def structure(self, numbered_lines: list[str], doc_type: DocType) -> str:
        raise RuntimeError("LLM 구조화가 아직 연결되지 않았어요")

    async def delete_pages(self, scan_id: int) -> None:
        raise RuntimeError("파일 저장소가 아직 연결되지 않았어요")


def get_scan_deps() -> Deps:
    return Deps(
        repo=ScanRepository(),
        ocr=NotConnected(),
        llm=NotConnected(),
        catalog=DrugRepository(),
        instructions=RuleInstructionParser(),
        files=NotConnected(),
        now=timezone.now,
    )
