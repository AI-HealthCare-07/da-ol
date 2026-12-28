"""
처방 등록 OCR 파이프라인 v2 (비동기) — 담당: AI A 채민
기준: API 명세서 6장, 계약 app/dtos/scan.py(v1.1), 공용 함수 app/services/text_rules.py(6-4)

구성
- 순수 함수(동기, 테스트 있음): mask_lines, build_field, build_scan_drug, apply_edits,
  can_repick_doc_type, is_timed_out, select_cleanup_actions
- 오케스트레이션(async): run_scan_job, assemble_parsed_result, get_scan, lookup_edit_drugs,
  repick_doc_type, confirm_scan, cancel_scan, run_cleanup
- 외부 연결(async, 백엔드 코드에 맞춰 구현): ScanRepo(Tortoise), OcrClient(CLOVA), Structurer(LLM),
  DrugCatalog(pg_trgm), FileStore. InstructionParser(표현 사전)는 메모리 안에서 끝나므로 동기.

트랜잭션
- 상태를 바꿀 때마다 저장소 메서드 하나가 짧은 트랜잭션으로 끝납니다. CLOVA·LLM을 기다리는 동안
  문서 행을 잠그지 않아야 그사이 들어온 취소(DELETE)가 막히지 않기 때문입니다.
- 확정·취소·다시 고르기처럼 "잠그고 확인 후 바꾸기"는 repo.transaction() 안에서 conn을 넘겨 처리하고,
  파일 삭제는 블록을 나온 뒤(커밋 후)에 합니다.
- PDF 렌더링 같은 무거운 동기 작업을 async 함수 안에서 할 때는 asyncio.to_thread()로 감쌉니다.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel

from app.dtos.scan import (
    CONFIRM_ALLOWED_TIMINGS,
    DOC_TYPE_RETRY_REASONS,
    FAIL_MESSAGES,
    ConfirmRequest,
    ConfirmResponse,
    Cycle,
    CycleType,
    DocType,
    DocumentStatus,
    Dosage,
    DosageEdit,
    Dose,
    DosePerTimeField,
    DrugMatch,
    FailReason,
    FieldValue,
    MatchStatus,
    ParsedBy,
    ScanConfirmedResponse,
    ScanDocTypeResponse,
    ScanDrug,
    ScanDrugEdit,
    ScanEditRequest,
    ScanExpiredResponse,
    ScanOcrDoneResponse,
    ScanOcrFailedResponse,
    ScanPage,
    ScanStep,
    ScanUploadedResponse,
)
from app.services.missing_drugs import find_possibly_missing_drugs
from app.services.pdf_text import read_pdf_page_text
from app.services.text_rules import (
    MaskSpan,
    apply_mask_spans,
    find_mask_spans,
    find_name_spans,
    has_sure_non_oral_word,
    is_suspicious_dose,
    parse_dose_text,
)

if TYPE_CHECKING:  # app.core는 설정(Config)을 읽어서, 가져오기만 해도 CLOVA 모듈이 설정을 읽게 되므로 실행 때 불러옴
    from fastapi import BackgroundTasks

    from app.core.exceptions import ErrorCode
    from app.dtos.prescription import PrescriptionCreated

# ---------------------------------------------------------------------------
# 명세서 수치 (테스트 후 조정)
# ---------------------------------------------------------------------------
IMAGE_TTL = timedelta(hours=3)  # image_delete_due_at
JOB_TIMEOUT = timedelta(seconds=90)  # ocr_failed(timeout)
OCR_TIMEOUT_SEC = 10  # 페이지당
OCR_MAX_RETRY = 2
OCR_RETRY_DELAY_SEC = 1.0  # OCR 재시도 전 기다림. 바로 다시 부르면 같은 호출 제한(CLOVA code=0025)에 또 걸림
PDF_TEXT_TIMEOUT_SEC = 10  # 전자 PDF 글자 읽기(페이지당). 넘으면 그 페이지는 OCR
LLM_MAX_RETRY = 1
UNLIMITED_OCR_SLOTS = 1_000  # Deps를 직접 만들 때(테스트 등) 기본값: 사실상 제한 없음
NEEDS_CHECK_BELOW = 0.8
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 30 * 1024 * 1024
MAX_PAGES = 10
DAILY_SCAN_LIMIT = 20  # expired 문서도 셈
PROMPT_VERSION = "parse_document_v1"

logger = logging.getLogger(__name__)


class ScanFailed(Exception):  # noqa: N818 (명세서 용어 그대로 유지)
    def __init__(self, reason: FailReason):
        super().__init__(reason.value)
        self.reason = reason


class ScanCancelled(Exception):  # noqa: N818 (명세서 용어 그대로 유지)
    """DELETE /scans로 expired가 됨 → 결과를 버리고 끝냄."""


class ScanValidationError(Exception):
    """VALIDATION_ERROR(422). fields = {"drugs[1].line_no": "사유 문장"}"""

    def __init__(self, fields: dict[str, str]):
        super().__init__("VALIDATION_ERROR")
        self.fields = fields


# ---------------------------------------------------------------------------
# OCR 결과 모양 (메모리 안에서만 쓰고, 가리기 전 글자는 저장·로그·LLM으로 보내지 않음)
# ---------------------------------------------------------------------------
@dataclass
class OcrWord:
    text: str
    confidence: float
    start: int = 0  # 줄 글자 안의 위치
    end: int = 0


@dataclass
class OcrLine:
    page_no: int
    line_idx: int  # 페이지 안 줄 순서(0부터)
    words: list[OcrWord]
    text: str = ""

    @property
    def ref(self) -> str:  # LLM에 넘기는 줄 번호
        return f"p{self.page_no}-l{self.line_idx}"


def make_line(page_no: int, line_idx: int, words: list[OcrWord]) -> OcrLine:
    """단어를 공백 하나로 이어 줄 글자를 만들고 단어 위치를 기록합니다."""
    pos, placed = 0, []
    for w in words:
        if not w.text:
            continue
        placed.append(replace(w, start=pos, end=pos + len(w.text)))
        pos += len(w.text) + 1
    return OcrLine(page_no, line_idx, placed, " ".join(w.text for w in placed))


def _apply_spans_to_line(line: OcrLine, spans: list[MaskSpan]) -> OcrLine:
    """줄 글자 기준 구간(spans)을 단어별로 나눠 가립니다.
    여러 단어에 걸친 구간은 첫 단어에 토큰을 두고 나머지 단어에서는 그 부분을 지웁니다.
    토큰이 빈 글자("")인 구간은 지우기만 합니다(이웃 줄에 토큰이 있는 경우)."""
    if not spans:
        return line
    used: set[int] = set()
    new_words = []
    for w in line.words:
        local = []
        for i, (s, e, token) in enumerate(spans):
            if e <= w.start or s >= w.end:
                continue
            cs, ce = max(s, w.start) - w.start, min(e, w.end) - w.start
            local.append((cs, ce, "" if i in used else token))
            used.add(i)
        new_words.append(replace(w, text=apply_mask_spans(w.text, local)) if local else w)
    return make_line(line.page_no, line.line_idx, new_words)


def mask_line(line: OcrLine) -> OcrLine:
    """② 줄 단위로 가립니다. '성명'과 이름이 다른 단어여도 같은 줄이면 잡힙니다.
    단어 신뢰도는 그대로 둡니다(6-2 칸 신뢰도 계산용)."""
    return _apply_spans_to_line(line, find_mask_spans(line.text))


def _cross_line_spans(a: str, b: str) -> tuple[list[MaskSpan], list[MaskSpan]]:
    """두 줄을 공백 하나로 이어 붙였을 때 '경계를 걸치는' 구간만 각 줄 위치로 나눠 돌려줍니다.
    토큰은 앞 줄에만 두고 뒷줄은 지우기만 합니다."""
    cut = len(a) + 1
    spans_a: list[MaskSpan] = []
    spans_b: list[MaskSpan] = []
    for s, e, token in find_mask_spans(f"{a} {b}"):
        if s < len(a) and e > cut:
            spans_a.append((s, len(a), token))
            spans_b.append((0, e - cut, ""))
    return spans_a, spans_b


def mask_lines(lines: list[OcrLine], user_name: str | None = None) -> list[OcrLine]:
    """② 한 페이지의 줄들을 가립니다. 줄 안의 개인정보에 더해,
    줄바꿈으로 두 줄에 나뉜 값('연락처: 010-' / '0000-0000')도 이웃한 줄을 이어 보고 가립니다.
    user_name(문서 주인 User.name)이 있으면 표지가 없어도 그 이름을 어디서든 가립니다(#165, NFR-004).
    NULL이면 지금처럼 표지('성명'·'님 귀하') 방식만 씁니다. 반드시 가리기 전 원문 줄에 적용합니다."""
    extra: list[list[MaskSpan]] = [[] for _ in lines]
    for i in range(len(lines) - 1):
        a, b = _cross_line_spans(lines[i].text, lines[i + 1].text)
        extra[i] += a
        extra[i + 1] += b
    out = []
    for line, cross in zip(lines, extra, strict=True):
        spans = list(cross)
        for sp in find_mask_spans(line.text) + find_name_spans(line.text, user_name):
            if all(sp[1] <= c[0] or sp[0] >= c[1] for c in spans):  # 이미 가린 구간과 겹치면 앞의 것
                spans.append(sp)
        out.append(_apply_spans_to_line(line, sorted(spans)))
    return out


# ---------------------------------------------------------------------------
# 외부 연결
# ---------------------------------------------------------------------------
class OcrClient(Protocol):
    async def read_page(self, image: bytes) -> list[OcrLine]:
        """CLOVA General OCR(V2, ko, enableTableDetection). 표가 있으면 표의 한 행을 한 줄로,
        없으면 lineBreak·boundingPoly y좌표로 묶어 make_line()으로 만든 줄 목록.
        httpx.AsyncClient 사용. 실패 시 예외(재시도·10초 제한은 호출하는 쪽)."""


class LlmDrug(BaseModel):
    line_ref: str  # "p1-l7"
    drug_name: str
    dose_text: str | None = None
    times_per_day: int | None = None
    total_days: int | None = None
    instruction_text: str | None = None


class LlmDocument(BaseModel):
    """parse_document_v1 프롬프트가 돌려줄 JSON. 형식 검사 실패 = 재요청 대상."""

    hospital_name: str | None = None
    prescribed_date: date | None = None
    drugs: list[LlmDrug]


class Structurer(Protocol):
    async def structure(self, numbered_lines: list[str], doc_type: DocType, *, user_id: int | None) -> str:
        """LLM 원문 응답(JSON 문자열). llm_call_logs에는 메타 정보만 남기고 본문은 남기지 않음.
        user_id는 llm_call_logs.user용(회원 없는 스크립트 호출은 None). 구현: app/services/structurer.py"""


class DrugCatalog(Protocol):
    async def match(self, drug_name: str) -> tuple[DrugMatch, bool | None]:
        """GET /drugs와 같은 검색 함수(item_name_norm 기준 exact → prefix → pg_trgm ≥ 0.35).
        검색어도 normalize_drug_name()으로 정규화. DrugMatch와 is_oral을 돌려줌."""

    async def get_many(self, drug_ids: list[int]) -> dict[int, tuple[str, bool | None]]:
        """{drug_id: (item_name, is_oral)}. 없는 id는 빠짐."""


class InstructionParser(Protocol):
    def parse(self, instruction_text: str | None, times_per_day: int | None, start_date: date) -> Dosage:
        """복용 조건 표현 사전(parsed_by=rule). 사전에 없거나 1차 미계산 조건이면 needs_confirm=True."""


class FileStore(Protocol):
    async def delete_pages(self, scan_id: int) -> None: ...
    # PDF 페이지를 document_pages.image_path에 그려 넣음(NFR-002). 깨진 PDF는 ScanFailed(ocr_error),
    # 원본이 없으면 FileNotFoundError
    async def draw_pdf_pages(self, scan_id: int) -> None: ...


class ScanRepo(Protocol):
    """Tortoise 구현은 app/repositories/scan_repository.py. conn이 있으면 그 트랜잭션 안에서 실행."""

    def transaction(self) -> AbstractAsyncContextManager[Any]: ...  # in_transaction()
    async def count_scans_since(self, user_id: int, since: datetime) -> int: ...  # 하루 20회(expired 포함)
    async def create_scan(
        self, user_id: int, doc_type: DocType, now: datetime, pages: list[Any]
    ) -> ScanDoc: ...  # pages: scan_repository.NewPage (파일은 먼저 저장)
    async def get(self, scan_id: int, *, for_update: bool = False, conn: Any = None) -> ScanDoc: ...
    async def set_step(self, scan_id: int, step: ScanStep) -> None: ...
    async def set_reprocessing(self, scan_id: int, doc_type: DocType, now: datetime, *, conn: Any = None) -> None: ...
    async def finish_ocr_done(self, scan_id: int, parsed_result: dict) -> bool: ...
    async def finish_ocr_failed(self, scan_id: int, reason: FailReason) -> bool: ...
    async def save_parsed_result(self, scan_id: int, parsed_result: dict, *, conn: Any = None) -> None: ...
    async def expire(
        self, scan_id: int, *, conn: Any = None
    ) -> None: ...  # status=expired, parsed_result·masked_lines=NULL
    async def page_images(self, scan_id: int) -> list[tuple[int, bytes]]: ...
    async def pdf_pages(self, scan_id: int) -> dict[int, tuple[bytes, int]]: ...  # page_no → (원본 PDF, source_page_no)
    async def mark_pdf_text_pages(self, scan_id: int, page_nos: list[int]) -> None: ...  # text_source = pdf_text
    async def page_image(self, scan_id: int, page_no: int) -> tuple[str, bytes] | None: ...  # (image_path, 바이트)
    async def save_masked_lines(self, scan_id: int, lines: list[dict]) -> None: ...  # medical_documents.masked_lines
    async def load_masked_lines(self, scan_id: int) -> list[dict]: ...
    async def owner_name(self, scan_id: int) -> str | None: ...  # 문서 주인 User.name(가리기용, NULL 가능)
    async def mark_pages_deleted(self, scan_id: int, now: datetime) -> None: ...
    async def cleanup_candidates(self, now: datetime) -> list[ScanDoc]: ...  # 정리 작업이 돌 문서


@dataclass
class ScanDoc:
    scan_id: int
    user_id: int
    status: DocumentStatus
    step: ScanStep | None
    doc_type: DocType
    processing_started_at: datetime  # 90초 기준. 업로드 시각, 문서 종류 다시 고르면 그 시각
    image_delete_due_at: datetime
    page_count: int
    fail_reason: FailReason | None = None
    parsed_result: dict | None = None
    prescription_id: int | None = None
    pages_left: bool = True  # document_pages.deleted_at이 빈 페이지가 있는지


# ---------------------------------------------------------------------------
# 칸 만들기 (6-2)
# ---------------------------------------------------------------------------
def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def build_field(
    value, line: OcrLine | None, *, kind: str = "text", exclude: tuple[int, int] | None = None
) -> FieldValue:
    """원문 단어에서 그대로 온 값이면 그 단어들의 최소 신뢰도, 아니면 confidence=None·needs_check=True.
    kind: "text"(부분 문자열), "int"(같은 숫자 단어, 여러 개면 가장 낮은 신뢰도), "date"(숫자만 비교).
    값이 없으면 needs_check=True."""
    if value is None or line is None:
        return FieldValue(value=value, confidence=None, needs_check=True)

    hits: list[OcrWord] = []
    if kind == "int":
        target = str(value)
        hits = [
            w
            for w in line.words
            if re.sub(r"[^\d]", "", w.text) == target
            and w.text.strip(".회일정 ").isdigit()
            and not (exclude and exclude[0] <= w.start < exclude[1])
        ]
    elif kind == "date":
        digits = value.strftime("%Y%m%d") if isinstance(value, date) else re.sub(r"\D", "", str(value))
        joined = "".join(re.sub(r"\D", "", w.text) for w in line.words)
        if digits and digits in joined:
            hits = [w for w in line.words if re.sub(r"\D", "", w.text) and re.sub(r"\D", "", w.text) in digits]
    else:
        target = _norm(str(value))
        compact, owner = "", []
        for w in line.words:
            for ch in _norm(w.text):
                compact += ch
                owner.append(w)
        idx = compact.find(target) if target else -1
        if idx >= 0:
            hits = list({id(w): w for w in owner[idx : idx + len(target)]}.values())

    if not hits:
        return FieldValue(value=value, confidence=None, needs_check=True)
    conf = min(w.confidence for w in hits)
    return FieldValue(value=value, confidence=conf, needs_check=conf < NEEDS_CHECK_BELOW)


def _span_of(line: OcrLine, text: str) -> tuple[int, int] | None:
    i = line.text.find(text)
    return (i, i + len(text)) if i >= 0 else None


def fallback_dosage(times_per_day: int | None, start_date: date, *, as_needed: bool = False) -> Dosage:
    """사전으로 못 읽었을 때: 회차만 만들고 끼니·시점은 비워 needs_confirm=True."""
    n = 0 if as_needed or not times_per_day else times_per_day
    return Dosage(
        parsed_by=ParsedBy.RULE,
        needs_confirm=True,
        as_needed=as_needed,
        doses=[Dose(dose_no=i + 1, meal=None, timing=None, offset_min=None) for i in range(n)],
        cycle=Cycle(type=CycleType.DAILY, start_date=start_date),
    )


def build_scan_drug(
    llm: LlmDrug,
    line: OcrLine | None,
    line_no: int,
    *,
    start_date: date,
    match: DrugMatch,
    is_oral: bool | None,
    instructions: InstructionParser,
) -> ScanDrug:
    """약 한 줄의 칸을 만듭니다(동기·순수). 약품 매칭은 부르는 쪽에서 미리 해서 넘깁니다.
    is_oral은 매칭된 약의 drugs.is_oral이지만, 이름에 먹는 약이 아닌 게 확실한 말이 있으면 false입니다(6-2)."""
    if has_sure_non_oral_word(llm.drug_name):
        is_oral = False  # 확정 때 422가 나기 전에 B-2에서 회색으로 보여 주려고(12/7 회의 안건 4)
    name_field = build_field(llm.drug_name, line)
    name_span = _span_of(line, llm.drug_name) if line else None  # 약 이름 속 숫자(5mg)를 횟수로 잡지 않게

    dose = parse_dose_text(llm.dose_text or "")
    dose_src = build_field(llm.dose_text, line)
    dose_field = DosePerTimeField(
        **dose,
        confidence=dose_src.confidence,
        needs_check=dose_src.needs_check or not dose["parsed"] or is_suspicious_dose(dose),
    )

    try:
        dosage = instructions.parse(llm.instruction_text, llm.times_per_day, start_date)
    except Exception as e:
        # 메시지에는 복용법 글자가 섞일 수 있어 에러 종류 이름만 남김
        logger.warning("instruction parse failed, fallback used: error=%s", type(e).__name__)
        dosage = fallback_dosage(llm.times_per_day, start_date)
    if is_oral is False:
        # 먹는 약이 아니면 확정 때 빠지므로(6-2 is_oral 표) 복용 조건 확인을 요구하지 않음
        dosage = dosage.model_copy(update={"needs_confirm": False})

    times_field = build_field(llm.times_per_day, line, kind="int", exclude=name_span)
    if dosage.as_needed and llm.times_per_day is None:
        times_field = FieldValue(value=None, confidence=None, needs_check=False)  # 필요시 약은 비어 있어도 정상

    return ScanDrug(
        line_no=line_no,
        page_no=line.page_no if line else None,
        raw_text=line.text if line else None,  # 가린 줄
        drug_name=name_field,
        match=match,
        is_oral=is_oral,
        dose_per_time=dose_field,
        times_per_day=times_field,
        total_days=build_field(llm.total_days, line, kind="int", exclude=name_span),
        instruction_text=llm.instruction_text,
        dosage=dosage,
    )


def parse_llm_output(raw: str) -> LlmDocument:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    return LlmDocument.model_validate_json(text)


def drop_drugs_not_in_lines(doc: LlmDocument, lines: list[OcrLine]) -> tuple[LlmDocument, int]:
    """OCR 줄에 없는 약을 뺍니다(#102, 12/1 결정): 없는 줄 번호를 가리키거나, 가리킨 줄에 약 이름이 없는 약.
    공백은 무시하고 비교합니다(build_field의 text 비교와 같은 기준). (남은 문서, 뺀 개수)를 돌려줍니다.
    빠진 약의 줄은 linked_refs에 들어가지 않으므로 빠진 약 알림(#45) 후보로 남습니다."""
    by_ref = {ln.ref: _norm(ln.text) for ln in lines}
    kept = [
        d
        for d in doc.drugs
        if d.line_ref in by_ref and _norm(d.drug_name) and _norm(d.drug_name) in by_ref[d.line_ref]  # 빈 이름도 뺌
    ]
    return doc.model_copy(update={"drugs": kept}), len(doc.drugs) - len(kept)


async def assemble_parsed_result(
    doc: LlmDocument, lines: list[OcrLine], *, today: date, catalog: DrugCatalog, instructions: InstructionParser
) -> dict:
    """③ LLM 결과 + ④ 줄별 규칙 → medical_documents.parsed_result(가린 값).
    drugs는 원문 줄 순서대로, 같은 약이어도 합치지 않습니다. 약품 매칭은 동시에 실행합니다."""
    by_ref = {ln.ref: ln for ln in lines}
    order = {ln.ref: i for i, ln in enumerate(lines)}
    drugs_sorted = sorted(doc.drugs, key=lambda d: order.get(d.line_ref, len(order)))
    matches = await asyncio.gather(*(catalog.match(d.drug_name) for d in drugs_sorted))

    start_date = doc.prescribed_date or today
    drugs = [
        build_scan_drug(
            d, by_ref.get(d.line_ref), i + 1, start_date=start_date, match=m, is_oral=oral, instructions=instructions
        ).model_dump(mode="json")
        for i, (d, (m, oral)) in enumerate(zip(drugs_sorted, matches, strict=True))
    ]

    listed = {m.drug_id for m, _ in matches if m.drug_id is not None}
    possibly_missing = await _find_missing_quietly(lines, {d.line_ref for d in doc.drugs}, catalog, listed)

    def doc_field(value, kind):
        for ln in lines:
            f = build_field(value, ln, kind=kind)
            if f.confidence is not None:
                return f
        return build_field(value, None)

    return {
        "masked": True,
        "prompt_version": PROMPT_VERSION,
        "edited": False,
        "hospital_name": doc_field(doc.hospital_name, "text").model_dump(mode="json"),
        "prescribed_date": doc_field(doc.prescribed_date, "date").model_dump(mode="json"),
        "drugs": drugs,
        "possibly_missing": possibly_missing,
    }


async def _find_missing_quietly(
    lines: list[OcrLine], linked_refs: set[str], catalog: DrugCatalog, listed: set[int]
) -> list[dict]:
    """빠진 약 알림(6-2, #45). 보조 기능이라 실패해도 인식 결과는 그대로 저장하고 알림만 뺍니다."""
    try:
        found = await find_possibly_missing_drugs(lines, linked_refs, catalog, listed_drug_ids=listed)
    except Exception as e:
        logger.warning("missing drug check failed: error=%s", type(e).__name__)  # 줄 글자는 남기지 않음
        return []
    return [m.to_json() for m in found]


def drop_resolved_missing(result: dict) -> None:
    """회원이 같은 drug_id의 약을 목록에 넣으면(새 줄·약 바꾸기) 그 빠진 약 알림을 지웁니다(#45)."""
    listed = {d["match"]["drug_id"] for d in result["drugs"] if d["match"]["drug_id"] is not None}
    result["possibly_missing"] = [m for m in result.get("possibly_missing", []) if m["drug_id"] not in listed]


# ---------------------------------------------------------------------------
# 읽기 작업 (POST /scans 202 뒤, PATCH 문서 종류 다시 고르기 뒤)
# ---------------------------------------------------------------------------
@dataclass
class Deps:
    repo: ScanRepo
    ocr: OcrClient
    llm: Structurer
    catalog: DrugCatalog
    instructions: InstructionParser
    files: FileStore
    now: Callable[[], datetime]  # 시간대 있는 현재 시각(Tortoise use_tz 설정과 맞추기)
    # 전자 PDF 바로 읽기(REQ-OCR-002 2차). 줄마다 단어 목록, 바로 읽을 수 없으면 None. 테스트에서 가짜로 바꿈
    read_pdf_text: Callable[[bytes, int], list[list[str]] | None] = read_pdf_page_text
    # CLOVA 동시 호출 자리(REQ-NFR-002). 워커 프로세스에 하나를 두고 처방 읽기가 나눠 씀(get_scan_deps)
    ocr_slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(UNLIMITED_OCR_SLOTS))


async def _retry(
    make_call: Callable[[], Awaitable],
    *,
    retries: int,
    fail: FailReason,
    timeout: float | None = None,
    delay: float = 0,
):
    """실패하면 retries번 더 부릅니다. timeout은 시도 한 번당, delay는 다시 부르기 전에 기다리는 시간입니다."""
    for attempt in range(retries + 1):
        try:
            return await asyncio.wait_for(make_call(), timeout)
        except Exception as e:
            if attempt == retries:
                # from e 금지: LLM 검증 에러 메시지에 처방 내용(약 이름·복용법)이 들어 있어
                # 예외를 연결하면 로그·스택에 남을 수 있음. 원인을 남길 땐 에러 종류 이름만 기록
                logger.warning("scan retry failed: reason=%s error=%s", fail.value, type(e).__name__)
                raise ScanFailed(fail) from None
            if delay:
                await asyncio.sleep(delay)


async def _check_alive(deps: Deps, scan_id: int) -> ScanDoc:
    doc = await deps.repo.get(scan_id)
    if doc.status == DocumentStatus.EXPIRED:
        raise ScanCancelled
    if is_timed_out(doc, deps.now()):
        raise ScanFailed(FailReason.TIMEOUT)
    return doc


async def _structure_lines(deps: Deps, scan_id: int, lines: list[OcrLine]) -> LlmDocument:
    """③ 가린 줄을 LLM으로 정리하고 OCR 줄에 없는 약을 뺍니다. 약이 남지 않으면 NO_DRUG_FOUND."""
    doc = await _check_alive(deps, scan_id)
    numbered = [f"[{ln.ref}] {ln.text}" for ln in lines]

    async def ask_llm() -> LlmDocument:
        return parse_llm_output(await deps.llm.structure(numbered, doc.doc_type, user_id=doc.user_id))

    # LLM 단계 전체(동시 호출 대기·SDK 재시도·형식 재요청)를 남은 작업 시간 안에 끝냄(#102 리뷰)
    remaining = (JOB_TIMEOUT - (deps.now() - doc.processing_started_at)).total_seconds()
    try:
        llm_doc = await asyncio.wait_for(
            _retry(ask_llm, retries=LLM_MAX_RETRY, fail=FailReason.STRUCTURE_ERROR), timeout=max(remaining, 0)
        )
    except TimeoutError:
        raise ScanFailed(FailReason.TIMEOUT) from None

    llm_doc, dropped = drop_drugs_not_in_lines(llm_doc, lines)
    if dropped:
        logger.info("dropped drugs not in ocr lines: scan_id=%s count=%s", scan_id, dropped)  # 약 이름은 남기지 않음
    if not llm_doc.drugs:
        raise ScanFailed(FailReason.NO_DRUG_FOUND)
    return llm_doc


async def _read_pdf_lines(deps: Deps, pdf_page: tuple[bytes, int] | None) -> list[OcrLine] | None:
    """PDF 페이지면 PDF 글자로 줄을 만듭니다. 이미지 페이지이거나 바로 읽을 수 없으면 None(OCR로 읽음).

    PDF 글자는 인식한 글자가 아니라서 확신도를 1.0으로 둡니다. page_no는 부른 쪽에서 OCR 줄과 같이 붙입니다.
    """
    if pdf_page is None:
        return None
    pdf, source_page_no = pdf_page
    try:
        # 스레드는 멈출 수 없어서 기다리기만 그만두고 OCR로 넘어갑니다(스레드는 끝나면 사라짐)
        words = await asyncio.wait_for(
            asyncio.to_thread(deps.read_pdf_text, pdf, source_page_no - 1), PDF_TEXT_TIMEOUT_SEC
        )
    except TimeoutError:
        return None
    if words is None:
        return None
    return [make_line(0, i, [OcrWord(w, 1.0) for w in line]) for i, line in enumerate(words)]


async def _draw_pdf_pages(deps: Deps, scan_id: int) -> ScanDoc:
    """① 앞에서 PDF 페이지를 그려 둡니다(OCR과 B-2 원본 보기용, NFR-002). 업로드 요청에서는 그리지 않습니다.

    - 그리기 전에 취소·시간 초과를 봅니다. 90초는 업로드 시각부터라 큐에서 기다린 시간도 들어갑니다.
    - 깨진 PDF는 다시 그려도 같아서 다시 시도하지 않고 ocr_error. 로그에는 에러 종류만 남깁니다.
    - 원본이 없으면 대개 읽는 중 취소로 지운 경우라 상태를 다시 봅니다. 취소면 그린 파일을 지우고 조용히 끝, 아니면 ocr_error.
      (PDF가 여럿이면 앞 파일의 그림이 취소 뒤에 저장됐을 수 있어서, #271 채민 리뷰)
    - 그린 뒤 취소됐으면 방금 그린 파일을 다시 지웁니다. 취소가 먼저 지우고 지운 표시를 해서 정리 작업도 다시 찾지 않아요.
    """
    await _check_alive(deps, scan_id)
    try:
        await deps.files.draw_pdf_pages(scan_id)
    except ScanFailed as e:
        logger.warning("pdf page draw failed: scan_id=%s error=%s", scan_id, type(e.__cause__ or e).__name__)
        raise
    except FileNotFoundError:
        try:
            await _check_alive(deps, scan_id)
        except ScanCancelled:
            await _delete_files_quietly(deps, scan_id)  # 앞 PDF에서 취소 뒤에 저장된 그림을 지움
            raise
        raise ScanFailed(FailReason.OCR_ERROR) from None
    try:
        return await _check_alive(deps, scan_id)
    except ScanCancelled:
        await _delete_files_quietly(deps, scan_id)
        raise


async def _read_ocr_page(deps: Deps, doc: ScanDoc, image: bytes) -> list[OcrLine]:
    """CLOVA 자리(`Deps.ocr_slots`)를 얻은 뒤 한 페이지를 읽습니다(REQ-NFR-002).

    - 워커가 처방 읽기를 여러 건 같이 돌려서, 자리가 없으면 CLOVA가 호출 제한(code=0025)으로 거절합니다(측정 3-7).
    - 자리를 기다린 시간은 페이지당 제한(OCR_TIMEOUT_SEC)에 넣지 않고, 남은 작업 시간(90초, 업로드 시각부터) 안에서만
      기다립니다. 넘으면 timeout입니다.
    - 자리를 얻은 뒤 취소·시간 초과를 다시 봅니다. 기다리는 동안 취소된 처방의 사진을 CLOVA로 보내지 않습니다.
    - 자리는 재시도까지 쥐고 있고, 다시 부르기 전에 잠깐 기다립니다(OCR_RETRY_DELAY_SEC).
    """
    remaining = (JOB_TIMEOUT - (deps.now() - doc.processing_started_at)).total_seconds()
    try:
        await asyncio.wait_for(deps.ocr_slots.acquire(), timeout=max(remaining, 0))
    except TimeoutError:
        raise ScanFailed(FailReason.TIMEOUT) from None
    try:
        await _check_alive(deps, doc.scan_id)  # 기다리는 동안 취소·시간 초과됐으면 CLOVA를 부르지 않음
        return await _retry(
            lambda: deps.ocr.read_page(image),
            retries=OCR_MAX_RETRY,
            fail=FailReason.OCR_ERROR,
            timeout=OCR_TIMEOUT_SEC,
            delay=OCR_RETRY_DELAY_SEC,
        )
    finally:
        deps.ocr_slots.release()


async def _record_scan_error(scan_id: int, error_type: str, *, user_id: int | None = None) -> None:
    # clova_ocr가 앱 설정 없이 이 모듈을 가져오므로 쓸 때만 불러옴(_error_codes와 같음)
    from app.services.log_store import save_job_error

    await save_job_error(job_name="read_scan", target_id=scan_id, error_type=error_type, user_id=user_id)


async def run_scan_job(deps: Deps, scan_id: int, *, from_saved_lines: bool = False) -> None:
    """처방 읽기 작업. 워커(app/worker.py read_scan)가 큐에서 꺼내 부릅니다(NFR-002)."""
    user_id: int | None = None
    try:
        if from_saved_lines:
            lines = [_line_from_dict(d) for d in await deps.repo.load_masked_lines(scan_id)]
        else:
            doc = await _draw_pdf_pages(deps, scan_id)
            user_id = doc.user_id
            # ① 읽기 (step=reading) → ② 줄로 묶자마자 가리기
            # 가리기 전 글자는 이 함수의 메모리에만 있고, 저장·로그·LLM으로 나가지 않습니다.
            lines: list[OcrLine] = []
            owner_name = await deps.repo.owner_name(scan_id)  # 표지 없는 이름도 가리기(#165)
            pdf_pages = await deps.repo.pdf_pages(scan_id)
            direct_pages: list[int] = []  # 전자 PDF에서 바로 읽은 page_no
            for page_no, image in await deps.repo.page_images(scan_id):
                raw_lines = await _read_pdf_lines(deps, pdf_pages.get(page_no))
                if raw_lines is not None:
                    direct_pages.append(page_no)
                else:  # 이미지 페이지이거나 바로 읽을 수 없는 PDF 페이지
                    raw_lines = await _read_ocr_page(deps, doc, image)
                lines.extend(mask_lines([replace(ln, page_no=page_no) for ln in raw_lines], user_name=owner_name))
                await _check_alive(deps, scan_id)
            if direct_pages:
                await deps.repo.mark_pdf_text_pages(scan_id, direct_pages)  # text_source = pdf_text
                # 개수만 남기고 글자는 남기지 않음(NFR-004)
                logger.info("text pdf pages read directly: scan_id=%s count=%s", scan_id, len(direct_pages))
            if is_no_text(lines):
                raise ScanFailed(FailReason.NO_TEXT)
            await deps.repo.save_masked_lines(scan_id, [_line_to_dict(ln) for ln in lines])
            await deps.repo.set_step(scan_id, ScanStep.STRUCTURING)

        # ③ 약 정보 정리 (LLM, 가린 줄만)
        llm_doc = await _structure_lines(deps, scan_id, lines)

        # ④ 줄별 규칙 처리
        parsed = await assemble_parsed_result(
            llm_doc, lines, today=deps.now().date(), catalog=deps.catalog, instructions=deps.instructions
        )

        # ⑤ 저장 직전에 취소·시간 초과 다시 확인
        await _check_alive(deps, scan_id)
        await deps.repo.finish_ocr_done(scan_id, parsed)

    except ScanCancelled:
        return
    except ScanFailed as e:
        await _record_scan_error(scan_id, e.reason.value, user_id=user_id)
        await _fail_unless_expired(deps, scan_id, e.reason)
    except Exception as e:
        # 예상 못 한 에러. 메시지·스택에 OCR 글자가 섞일 수 있어 문서 번호와 에러 종류 이름만 남김
        # (logger.exception·exc_info 금지)
        logger.error(
            "scan job failed: scan_id=%s error=%s", scan_id, type(e).__name__
        )  # 코드 버그일 가능성이 높아 error
        await _record_scan_error(scan_id, type(e).__name__, user_id=user_id)
        await _fail_unless_expired(deps, scan_id, FailReason.OCR_ERROR)


async def _fail_unless_expired(deps: Deps, scan_id: int, reason: FailReason) -> None:
    """Tortoise 구현은 'status가 expired가 아닐 때만' 조건부 UPDATE로 하면 확인과 변경 사이의 틈이 없습니다."""
    if (await deps.repo.get(scan_id)).status != DocumentStatus.EXPIRED:
        await deps.repo.finish_ocr_failed(scan_id, reason)


def is_no_text(lines: list[OcrLine], *, min_words: int = 5, min_avg_conf: float = 0.5) -> bool:
    """⚠ 기준값은 가상 처방전 테스트로 정함."""
    words = [w for ln in lines for w in ln.words if w.text]
    if len(words) < min_words:
        return True
    return sum(w.confidence for w in words) / len(words) < min_avg_conf


def is_timed_out(doc: ScanDoc, now: datetime) -> bool:
    return doc.status == DocumentStatus.UPLOADED and now - doc.processing_started_at > JOB_TIMEOUT


def _line_to_dict(ln: OcrLine) -> dict:
    return {"page_no": ln.page_no, "line_idx": ln.line_idx, "words": [[w.text, w.confidence] for w in ln.words]}


def _line_from_dict(d: dict) -> OcrLine:
    return make_line(d["page_no"], d["line_idx"], [OcrWord(t, c) for t, c in d["words"]])


# ---------------------------------------------------------------------------
# GET /scans/{scan_id}
# ---------------------------------------------------------------------------
async def get_scan(
    deps: Deps, scan_id: int, user_id: int, *, fill_default_meals: Callable[[list[dict], int | None], list[dict]]
):
    doc = await deps.repo.get(scan_id)
    require_owner(doc, user_id)  # 시간 초과 처리보다 먼저: 남의 문서는 건드리지 않음
    if is_timed_out(doc, deps.now()):  # 작업이 멈춰도(서버 재시작 등) 조회에서 실패로 바꿈
        await deps.repo.finish_ocr_failed(scan_id, FailReason.TIMEOUT)
        doc = await deps.repo.get(scan_id)

    if doc.status == DocumentStatus.UPLOADED:
        return ScanUploadedResponse(
            scan_id=scan_id,
            status=doc.status,
            step=doc.step or ScanStep.READING,  # 업로드 직후 작업이 아직 step을 못 채웠으면 '읽는 중'
            doc_type=doc.doc_type,
            image_delete_due_at=doc.image_delete_due_at,
        )
    if doc.status == DocumentStatus.OCR_FAILED:
        return ScanOcrFailedResponse(
            scan_id=scan_id,
            status=doc.status,
            doc_type=doc.doc_type,
            fail_reason=doc.fail_reason,
            message=FAIL_MESSAGES[doc.fail_reason],
        )
    if doc.status == DocumentStatus.CONFIRMED:
        return ScanConfirmedResponse(scan_id=scan_id, status=doc.status, prescription_id=doc.prescription_id)
    if doc.status == DocumentStatus.EXPIRED:
        return ScanExpiredResponse(scan_id=scan_id, status=doc.status)

    return ocr_done_response(doc, fill_default_meals)


def ocr_done_response(
    doc: ScanDoc, fill_default_meals: Callable[[list[dict], int | None], list[dict]]
) -> ScanOcrDoneResponse:
    # ocr_done: 끼니 기본값은 저장하지 않고 조회할 때마다 채움(민정 fill_default_meals)
    parsed = dict(doc.parsed_result)
    drugs = []
    for d in parsed["drugs"]:
        d = dict(d)
        times = d["times_per_day"]["value"]
        d["dosage"] = {**d["dosage"], "doses": fill_default_meals(d["dosage"]["doses"], times)}
        drugs.append(d)
    return ScanOcrDoneResponse(
        scan_id=doc.scan_id,
        status=doc.status,
        doc_type=doc.doc_type,
        image_delete_due_at=doc.image_delete_due_at,
        pages=[ScanPage(page_no=i + 1) for i in range(doc.page_count)],
        **{**parsed, "drugs": drugs},
    )


# ---------------------------------------------------------------------------
# GET /scans/{scan_id}/pages/{page_no}/image
# ---------------------------------------------------------------------------
IMAGE_TYPES = {"jpg": "image/jpeg", "png": "image/png"}


async def get_page_image(deps: Deps, scan_id: int, page_no: int, user_id: int) -> tuple[bytes, str]:
    """원본 페이지 이미지 (바이트, Content-Type).

    읽는 중(uploaded)이면 DOCUMENT_NOT_READY. PDF 페이지는 읽기 작업이 그려서(NFR-002), 사진·PDF 모두 상태로만 판단합니다.
    확정·취소·만료로 지웠거나 3시간이 지났으면 DOCUMENT_EXPIRED, 없는 페이지는 NOT_FOUND
    (그리다 실패했거나 그리기 전에 시간 초과된 PDF 페이지도 파일이 없어 NOT_FOUND).
    """
    doc = await deps.repo.get(scan_id)
    require_owner(doc, user_id)
    codes = _error_codes()
    gone = doc.status in (DocumentStatus.CONFIRMED, DocumentStatus.EXPIRED) or deps.now() >= doc.image_delete_due_at
    if gone or not doc.pages_left:
        raise ScanStateError(codes.DOCUMENT_EXPIRED)  # 정리 작업이 아직 안 돌았어도 3시간이 지나면 보여 주지 않음
    if doc.status == DocumentStatus.UPLOADED:
        raise ScanStateError(codes.DOCUMENT_NOT_READY)
    found = await deps.repo.page_image(scan_id, page_no)
    if found is None:
        raise ScanStateError(codes.NOT_FOUND)
    path, image = found
    return image, IMAGE_TYPES.get(path.rsplit(".", 1)[-1].lower(), "application/octet-stream")


# ---------------------------------------------------------------------------
# PATCH /scans/{scan_id}
# ---------------------------------------------------------------------------
async def lookup_edit_drugs(
    catalog: DrugCatalog, req: ScanEditRequest, parsed: dict | None = None
) -> dict[int, tuple[str, bool | None]]:
    """apply_edits()에 넘길 약 정보를 한 번에 조회합니다.
    이름만 고친 줄도 매칭된 약을 함께 조회합니다. 이름에서 '연고' 같은 말을 지우면 그 약의 is_oral로 되돌려야 해서요."""
    ids = {d.drug_id for d in (req.drugs or []) if d.drug_id is not None}
    name_edited = {d.line_no for d in (req.drugs or []) if d.line_no is not None and "drug_name" in d.model_fields_set}
    for line in (parsed or {}).get("drugs", []):
        if line["line_no"] in name_edited and line["match"]["drug_id"] is not None:
            ids.add(line["match"]["drug_id"])
    ids = sorted(ids)
    return await catalog.get_many(ids) if ids else {}


async def save_edits(
    deps: Deps,
    scan_id: int,
    user_id: int,
    req: ScanEditRequest,
    *,
    fill_default_meals: Callable[[list[dict], int | None], list[dict]],
) -> ScanOcrDoneResponse:
    """PATCH ① 고친 값 저장. 잠그고 회원·상태를 확인한 뒤 저장합니다. 칸 하나라도 잘못이면 아무것도 저장하지 않습니다."""
    async with deps.repo.transaction() as conn:
        doc = await deps.repo.get(scan_id, for_update=True, conn=conn)
        require_owner(doc, user_id)
        require_ocr_done(doc)
        drug_lookup = await lookup_edit_drugs(deps.catalog, req, doc.parsed_result)
        edited = apply_edits(
            doc.parsed_result,
            req,
            drug_lookup=drug_lookup,
            instructions=deps.instructions,
            today=deps.now().date(),
        )
        await deps.repo.save_parsed_result(scan_id, edited, conn=conn)
    return ocr_done_response(replace(doc, parsed_result=edited), fill_default_meals)


# PATCH에서 null을 보낼 수 없는 칸. 프론트는 안 바꾼 칸을 빼고 보내므로 null은 프론트 버그 → 422 (6장, 11/26 설아)
NOT_NULL_DRUG_FIELDS = ("dose_per_time", "dosage")


def _user_field(value: Any) -> dict:
    """회원이 고친 칸: confidence=None, needs_check=False."""
    return {"value": value, "confidence": None, "needs_check": False}


def _edit_doc_fields(result: dict, req: ScanEditRequest) -> None:
    sent = req.model_dump(exclude_unset=True)
    if "hospital_name" in sent:
        result["hospital_name"] = _user_field(req.hospital_name)
    if "prescribed_date" in sent:
        result["prescribed_date"] = _user_field(req.prescribed_date.isoformat() if req.prescribed_date else None)


def _null_errors(e: dict, path: str) -> dict[str, str]:
    return {
        f"{path}.{name}": "이 칸은 null로 보낼 수 없어요. 바꾸지 않을 칸은 빼고 보내 주세요"
        for name in NOT_NULL_DRUG_FIELDS
        if name in e and e[name] is None
    }


def _edit_match(drug: dict, drug_id: int | None, drug_lookup: dict[int, tuple[str, bool | None]]) -> bool:
    """약 매칭을 바꿉니다. 없는 약이면 False."""
    if drug_id is None:
        drug["match"] = {"status": MatchStatus.NONE.value, "drug_id": None, "candidates": []}
        drug["is_oral"] = None
        return True
    found = drug_lookup.get(drug_id)
    if found is None:
        return False
    drug["match"] = {"status": MatchStatus.EXACT.value, "drug_id": drug_id, "candidates": []}
    drug["is_oral"] = found[1]
    return True


def _refresh_name_oral(drug: dict, e: dict, drug_lookup: dict[int, tuple[str, bool | None]]) -> None:
    """이름 규칙으로 is_oral을 다시 맞춤(6-2): 확실한 말이 있으면 false.
    이름을 고쳐 그 말이 없어졌으면 매칭된 약의 drugs.is_oral(매칭이 없거나 후보면 null)로 되돌림."""
    if has_sure_non_oral_word(drug["drug_name"]["value"] or ""):
        drug["is_oral"] = False
    elif "drug_name" in e and "drug_id" not in e:  # 약을 바꾼 경우는 _edit_match()가 이미 맞춤
        match = drug["match"]
        found = drug_lookup.get(match["drug_id"]) if match["status"] == MatchStatus.EXACT.value else None
        drug["is_oral"] = found[1] if found else None


def _edit_dose(drug: dict, text: str) -> None:
    """용량을 글자로 고침. 빈 글자("")는 회원이 칸을 비운 것 → 읽을 수 없는 용량과 같게 처리."""
    dose = parse_dose_text(text)
    # 명세서 6-2 예외: 고친 칸은 needs_check=False가 원칙이지만, 읽을 수 없거나 정·캡슐·포 0.25 미만·4 초과인 용량은 계속 표시
    drug["dose_per_time"] = {
        **dose,
        "confidence": None,
        "needs_check": not dose["parsed"] or is_suspicious_dose(dose),
        "edited": True,
    }


def _edit_dosage(drug: dict, edit: DosageEdit, path: str, errors: dict[str, str]) -> None:
    """회원이 고른 복용 조건 → parsed_by=user, needs_confirm=False."""
    for j, d in enumerate(edit.doses or []):
        if d.timing is not None and d.timing not in CONFIRM_ALLOWED_TIMINGS:
            errors[f"{path}.dosage.doses[{j}].timing"] = "식전·식후·취침 전 중에서 골라 주세요"
    new = dict(drug["dosage"])
    if edit.as_needed is not None:
        new["as_needed"] = edit.as_needed
    if edit.doses is not None:
        new["doses"] = [d.model_dump(mode="json") for d in edit.doses]
    new.update(parsed_by=ParsedBy.USER.value, needs_confirm=False)
    drug["dosage"] = new


def _refresh_rule_dosage(drug: dict, e: dict, start_date: date, instructions: InstructionParser) -> None:
    """사전으로 만든 복용 조건(parsed_by=rule)을 다시 맞춤. 회원이 고른 조건(user)은 건드리지 않음.
    - 1일 횟수가 바뀌면 회차 수가 바뀌므로 다시 만듦
    - 약이나 이름이 바뀌면 먹는 약 여부가 달라질 수 있으니 다시 만듦(needs_confirm 되돌리기)
    - 먹는 약이 아니면 확정 때 빠지므로 복용 조건 확인을 요구하지 않음(6-2 is_oral 표)"""
    if "dosage" not in e and drug["dosage"]["parsed_by"] == ParsedBy.RULE.value:
        if "times_per_day" in e or "drug_id" in e or "drug_name" in e:
            drug["dosage"] = _rebuild_dosage(drug, drug["times_per_day"]["value"], start_date, instructions)
    if drug["is_oral"] is False:
        drug["dosage"] = {**drug["dosage"], "needs_confirm": False}


def _edit_drug(
    drug: dict,
    edit: ScanDrugEdit,
    e: dict,
    path: str,
    *,
    drug_lookup: dict[int, tuple[str, bool | None]],
    instructions: InstructionParser,
    start_date: date,
    errors: dict[str, str],
) -> None:
    """약 한 줄에 고친 칸을 반영합니다. 보낸 칸(e)만 바꿉니다."""
    if "drug_name" in e:
        drug["drug_name"] = _user_field(edit.drug_name)
    if "drug_id" in e and not _edit_match(drug, edit.drug_id, drug_lookup):
        errors[f"{path}.drug_id"] = "없는 약이에요. 다시 검색해 주세요"
        return
    _refresh_name_oral(drug, e, drug_lookup)
    if edit.dose_per_time is not None:
        _edit_dose(drug, edit.dose_per_time.text)
    if "total_days" in e:
        drug["total_days"] = _user_field(edit.total_days)
    if "times_per_day" in e:
        drug["times_per_day"] = _user_field(edit.times_per_day)
    if edit.dosage is not None:
        _edit_dosage(drug, edit.dosage, path, errors)
    _refresh_rule_dosage(drug, e, start_date, instructions)


def apply_edits(
    parsed: dict,
    req: ScanEditRequest,
    *,
    drug_lookup: dict[int, tuple[str, bool | None]],
    instructions: InstructionParser,
    today: date,
) -> dict:
    """① 고친 값 저장. 바꾼 칸만 반영하고, 고친 칸은 confidence=None·needs_check=False.
    용량을 글자로 고치면 parse_dose_text()로 다시 채우고, 복용 조건을 고르면 parsed_by=user."""
    result = {**parsed, "drugs": [dict(d) for d in parsed["drugs"]]}
    errors: dict[str, str] = {}
    if "drugs" in req.model_fields_set and req.drugs is None:
        # 안 바꿀 때는 drugs를 빼고 보냄. null은 프론트 버그라 422 (6장, 12/02 설아)
        raise ScanValidationError({"drugs": "약 목록을 보내 주세요"})
    _edit_doc_fields(result, req)

    by_no = {d["line_no"]: d for d in result["drugs"]}
    to_delete: set[int] = set()
    next_no = max(by_no, default=0) + 1
    start_date = date.fromisoformat(result["prescribed_date"]["value"]) if result["prescribed_date"]["value"] else today

    for i, edit in enumerate(req.drugs or []):
        path = f"drugs[{i}]"
        e = edit.model_dump(exclude_unset=True)
        if null_errors := _null_errors(e, path):
            errors.update(null_errors)
            continue

        if edit.line_no is None:  # 새 줄
            if not edit.drug_name:
                errors[f"{path}.drug_name"] = "약 이름을 입력해 주세요"
                continue
            drug = _new_line(next_no, start_date)
            by_no[next_no] = drug
            result["drugs"].append(drug)
            next_no += 1
        elif edit.line_no not in by_no:
            errors[f"{path}.line_no"] = "없는 약 줄이에요"
            continue
        else:
            drug = by_no[edit.line_no]

        if e.get("deleted"):
            to_delete.add(drug["line_no"])
            continue
        _edit_drug(
            drug,
            edit,
            e,
            path,
            drug_lookup=drug_lookup,
            instructions=instructions,
            start_date=start_date,
            errors=errors,
        )

    if errors:
        raise ScanValidationError(errors)
    result["drugs"] = [d for d in result["drugs"] if d["line_no"] not in to_delete]
    drop_resolved_missing(result)
    result["edited"] = True
    return result


def _new_line(line_no: int, start_date: date) -> dict:
    empty = {"value": None, "confidence": None, "needs_check": False}
    return {
        "line_no": line_no,
        "page_no": None,
        "raw_text": None,
        "drug_name": dict(empty),
        "match": {"status": "none", "drug_id": None, "candidates": []},
        "is_oral": None,
        "dose_per_time": {
            "text": "",
            "min": None,
            "max": None,
            "unit": None,
            "parsed": False,
            "confidence": None,
            "needs_check": True,
            "edited": True,
        },  # 회원이 직접 추가한 줄
        "times_per_day": dict(empty),
        "total_days": dict(empty),
        "instruction_text": None,
        "dosage": fallback_dosage(None, start_date).model_dump(mode="json"),
    }


def _rebuild_dosage(drug: dict, times: int | None, start_date: date, instructions: InstructionParser) -> dict:
    try:
        return instructions.parse(drug.get("instruction_text"), times, start_date).model_dump(mode="json")
    except Exception as e:
        logger.warning("instruction parse failed, fallback used: error=%s", type(e).__name__)
        return fallback_dosage(times, start_date).model_dump(mode="json")


def can_repick_doc_type(doc: ScanDoc) -> bool:
    if doc.status == DocumentStatus.OCR_DONE:
        return True
    return doc.status == DocumentStatus.OCR_FAILED and doc.fail_reason in DOC_TYPE_RETRY_REASONS


async def repick_doc_type(
    deps: Deps, scan_id: int, user_id: int, doc_type: DocType, schedule: Callable[..., None]
) -> ScanDocTypeResponse:
    """② 문서 종류 다시 고르기 → 202. 고친 값은 버리고, 그리기·OCR 없이 가린 줄로 ③부터 다시(워커).
    schedule에는 BackgroundTasks.add_task를 넘깁니다(커밋 뒤 큐에 넣음). 실패하면 schedule은 부르지 않습니다."""
    async with deps.repo.transaction() as conn:
        doc = await deps.repo.get(scan_id, for_update=True, conn=conn)
        require_owner(doc, user_id)
        if not can_repick_doc_type(doc):
            codes = _error_codes()
            state_codes = {
                DocumentStatus.CONFIRMED: codes.DOCUMENT_ALREADY_CONFIRMED,
                DocumentStatus.EXPIRED: codes.DOCUMENT_EXPIRED,
                DocumentStatus.UPLOADED: codes.DOCUMENT_NOT_READY,
            }
            if doc.status in state_codes:
                raise ScanStateError(state_codes[doc.status])
            raise ScanValidationError({"doc_type": "지금은 문서 종류를 바꿀 수 없어요"})
        await deps.repo.set_reprocessing(scan_id, doc_type, deps.now(), conn=conn)  # uploaded/structuring
    # app.core는 필요할 때만 불러옴(clova_ocr가 앱 설정 없이 이 모듈을 씀, _error_codes와 같음)
    from app.core.queue import enqueue_scan

    schedule(enqueue_scan, scan_id, from_saved_lines=True)
    return ScanDocTypeResponse(
        scan_id=scan_id, status=DocumentStatus.UPLOADED, step=ScanStep.STRUCTURING, doc_type=doc_type
    )


# ---------------------------------------------------------------------------
# POST /scans/{scan_id}/confirm, DELETE /scans/{scan_id}
# ---------------------------------------------------------------------------
def _error_codes() -> type[ErrorCode]:
    # app.core를 불러오면 설정(Config)을 읽는데 clova_ocr가 이 모듈을 가져오므로, 쓸 때 한 곳에서만 불러옴
    from app.core.exceptions import ErrorCode

    return ErrorCode


class ScanStateError(Exception):
    """문서 상태·소유 때문에 처리할 수 없음. 라우터가 `state_error()`로 {code, message}(1-1)로 바꿔 돌려줍니다.

    code: NOT_FOUND / DOCUMENT_NOT_READY / DOCUMENT_ALREADY_CONFIRMED / DOCUMENT_EXPIRED
    """

    def __init__(self, code: ErrorCode):
        super().__init__(code.value)
        self.code = code


def require_owner(doc: ScanDoc, user_id: int) -> None:
    """다른 회원의 문서는 403이 아니라 404(NOT_FOUND)."""
    if doc.user_id != user_id:
        raise ScanStateError(_error_codes().NOT_FOUND)


def require_ocr_done(doc: ScanDoc) -> None:
    if doc.status == DocumentStatus.OCR_DONE:
        return
    codes = _error_codes()
    raise ScanStateError(
        {
            DocumentStatus.CONFIRMED: codes.DOCUMENT_ALREADY_CONFIRMED,
            DocumentStatus.EXPIRED: codes.DOCUMENT_EXPIRED,
        }.get(doc.status, codes.DOCUMENT_NOT_READY)
    )


async def confirm_scan(
    deps: Deps,
    scan_id: int,
    user_id: int,
    body: ConfirmRequest,
    create_prescription: Callable[..., Awaitable[PrescriptionCreated]],
    *,
    background_tasks: BackgroundTasks,
) -> ConfirmResponse:
    """확정: 잠금 → 처방 저장(create_prescription, 같은 트랜잭션) → 커밋 → 원본 삭제.

    문서를 confirmed로 바꾸고 parsed_result·masked_lines를 비우는 일은 create_prescription()이 합니다(7단계).
    입력이 틀리면 PrescriptionValidationError가 그대로 올라가 트랜잭션이 되돌려지고 파일도 지우지 않습니다
    (라우터가 422로 바꿈). background_tasks는 가이드 생성 작업 등록용이라 꼭 넘겨야 합니다.
    """
    async with deps.repo.transaction() as conn:  # 블록이 끝나면 커밋(3)
        doc = await deps.repo.get(scan_id, for_update=True, conn=conn)  # 1. 잠그고 상태·소유 확인
        require_owner(doc, user_id)
        require_ocr_done(doc)
        result = await create_prescription(
            conn,
            user_id,
            body.model_dump(mode="json"),
            source="ocr",
            background_tasks=background_tasks,
            medical_document_id=scan_id,
        )  # 2. 처방 저장·시간표·문서 확정까지 한 트랜잭션
    await _delete_files_quietly(deps, scan_id)  # 4. 커밋 뒤, 실패해도 성공 응답
    return ConfirmResponse(  # 5. 네 칸만 내보냄(items·guide_ids 등은 뺌)
        scan_id=scan_id,
        status=DocumentStatus.CONFIRMED,
        prescription_id=result.prescription_id,
        conditions_to_confirm=result.conditions_to_confirm,
    )


async def cancel_scan(deps: Deps, scan_id: int, user_id: int) -> None:
    async with deps.repo.transaction() as conn:
        doc = await deps.repo.get(scan_id, for_update=True, conn=conn)
        require_owner(doc, user_id)
        if doc.status == DocumentStatus.CONFIRMED:
            raise ScanStateError(_error_codes().DOCUMENT_ALREADY_CONFIRMED)
        if doc.status == DocumentStatus.EXPIRED:
            return  # 여러 번 눌러도 204
        await deps.repo.expire(scan_id, conn=conn)  # 행은 남겨 하루 20회에 셈
    await _delete_files_quietly(deps, scan_id)


async def _delete_files_quietly(deps: Deps, scan_id: int) -> None:
    try:
        await deps.files.delete_pages(scan_id)
        await deps.repo.mark_pages_deleted(scan_id, deps.now())
    except Exception as e:
        # 정리 작업이 다시 지우지만, 계속 실패하면 개인정보가 담긴 사진이 남으니 기록은 남김
        logger.warning("page file delete failed: scan_id=%s error=%s", scan_id, type(e).__name__)


# ---------------------------------------------------------------------------
# 정리 작업
# ---------------------------------------------------------------------------
@dataclass
class CleanupAction:
    scan_id: int
    expire: bool  # 3시간 지난 미확정 문서 → expired로 바꾸고 지움
    delete_files: bool


def select_cleanup_actions(docs: list[ScanDoc], now: datetime) -> list[CleanupAction]:
    actions = []
    for d in docs:
        open_status = d.status in (DocumentStatus.UPLOADED, DocumentStatus.OCR_DONE, DocumentStatus.OCR_FAILED)
        if open_status and now >= d.image_delete_due_at:
            actions.append(CleanupAction(d.scan_id, expire=True, delete_files=True))
        elif d.status in (DocumentStatus.CONFIRMED, DocumentStatus.EXPIRED) and d.pages_left:
            actions.append(CleanupAction(d.scan_id, expire=False, delete_files=True))
    return actions


async def run_cleanup(deps: Deps, candidates: list[ScanDoc]) -> None:
    for a in select_cleanup_actions(candidates, deps.now()):
        if a.expire:
            async with deps.repo.transaction() as conn:
                doc = await deps.repo.get(a.scan_id, for_update=True, conn=conn)
                if doc.status in (DocumentStatus.CONFIRMED, DocumentStatus.EXPIRED):
                    continue  # 그사이 확정·취소됨
                await deps.repo.expire(a.scan_id, conn=conn)
        await _delete_files_quietly(deps, a.scan_id)
