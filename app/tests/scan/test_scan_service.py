"""scan_service.py 테스트. CLOVA·LLM·DB는 가짜로 바꿔 끼워 파이프라인을 끝까지 실행합니다.
비동기 함수는 run()(asyncio.run)으로 실행해서 별도 플러그인 없이 돌아갑니다.
프로젝트에 pytest-asyncio가 있으면 async def 테스트로 바꿔도 됩니다."""

import asyncio
import json
import logging
import time
from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import TypeAdapter

import app.services.scan_service as sp
from app.core.exceptions import ErrorCode
from app.core.queue import enqueue_scan
from app.dtos.scan import (
    DocType,
    DocumentStatus,
    FailReason,
    ScanEditRequest,
    ScanOcrDoneResponse,
    ScanStatusResponse,
    ScanStep,
)
from app.repositories.scan_contracts import ScanStateError
from app.tests.scan.fakes import (
    GOOD_LLM,
    NOW,
    FakeCatalog,
    FakeFiles,
    FakeInstructions,
    FakeOcr,
    W,
    confirm_body,
    created,
    edit,
    fill_meals_passthrough,
    make_deps,
    new_doc,
    page1_lines,
    parsed_after_job,
    run,
)


# ---------------------------------------------------------------------------
# 가리기
# ---------------------------------------------------------------------------
def test_mask_line_across_words_keeps_confidence():
    line = sp.make_line(1, 0, [W("성명", 0.99), W("홍길동", 0.6), W("010-1234-5678", 0.9)])
    masked = sp.mask_line(line)
    assert [w.text for w in masked.words] == ["성명", "[이름]", "[연락처]"]
    assert [w.confidence for w in masked.words] == [0.99, 0.6, 0.9]
    assert masked.text == "성명 [이름] [연락처]"


def test_mask_line_span_over_several_words():
    line = sp.make_line(1, 0, [W("900101", 0.9), W("-", 0.9), W("1234567", 0.9), W("약", 0.9)])
    assert sp.mask_line(line).text == "[주민번호] 약"


# ---------------------------------------------------------------------------
# 읽기 작업 끝까지
# ---------------------------------------------------------------------------
def page1_words() -> list[list[str]]:
    """page1_lines()와 같은 글자를 전자 PDF에서 바로 읽은 모양(줄마다 단어 목록)."""
    return [[w.text for w in ln.words] for ln in page1_lines()]


def test_job_reads_text_pdf_page_without_ocr():
    # 전자 PDF 바로 읽기(REQ-OCR-002 2차): 바로 읽을 수 있는 PDF 페이지는 OCR을 부르지 않음
    deps = make_deps()
    deps.repo.pdf = {1: (b"pdf-a", 1)}
    calls = []

    def read_pdf_text(pdf: bytes, page_index: int):
        calls.append((pdf, page_index))
        return page1_words()

    deps.read_pdf_text = read_pdf_text
    run(sp.run_scan_job(deps, 42))

    assert deps.ocr.calls == 0
    assert calls == [(b"pdf-a", 0)]  # source_page_no 1 → 0부터 센 쪽 번호
    doc = deps.repo.doc
    assert doc.status == DocumentStatus.OCR_DONE

    # 바로 읽은 줄도 가린 뒤에 저장·LLM으로 감
    sent = "\n".join(deps.llm.seen[0])
    assert "홍길동" not in sent and "900101" not in sent and "[이름]" in sent
    assert sent.splitlines()[0].startswith("[p1-l0]")
    assert "홍길동" not in json.dumps(deps.repo.lines, ensure_ascii=False)

    # PDF 글자는 확신도 1.0이라 '확인 필요'가 붙지 않음
    first = doc.parsed_result["drugs"][0]
    assert first["times_per_day"] == {"value": 3, "confidence": 1.0, "needs_check": False}


def test_job_mixes_direct_pdf_pages_and_ocr_pages_in_page_order(monkeypatch):
    # 1 사진(OCR) · 2 바로 읽는 PDF · 3 바로 못 읽는 PDF(OCR) · 4 글자 읽기 시간 초과 PDF(OCR)
    monkeypatch.setattr(sp, "PDF_TEXT_TIMEOUT_SEC", 0.05)
    deps = make_deps()
    deps.repo.pages = [(1, b"img-1"), (2, b"img-2"), (3, b"img-3"), (4, b"img-4")]
    deps.repo.pdf = {2: (b"pdf-a", 1), 3: (b"pdf-a", 2), 4: (b"pdf-b", 1)}
    seen_images = []
    ocr_read = deps.ocr.read_page

    async def read_page(image):
        seen_images.append(image)
        return await ocr_read(image)

    deps.ocr.read_page = read_page

    def read_pdf_text(pdf: bytes, page_index: int):
        if pdf == b"pdf-b":
            time.sleep(0.5)  # 시간 초과
        return page1_words() if page_index == 0 else None

    deps.read_pdf_text = read_pdf_text
    run(sp.run_scan_job(deps, 42))

    assert deps.repo.doc.status == DocumentStatus.OCR_DONE
    assert seen_images == [b"img-1", b"img-3", b"img-4"]
    pages = [d["page_no"] for d in deps.repo.lines]
    assert pages == sorted(pages) and set(pages) == {1, 2, 3, 4}
    # 2쪽만 PDF 글자(확신도 1.0), 나머지는 OCR 확신도
    direct = {d["page_no"] for d in deps.repo.lines if all(c == 1.0 for _, c in d["words"])}
    assert direct == {2}
    assert deps.repo.pdf_text_pages == [2]  # document_pages.text_source = pdf_text


def test_job_logs_only_count_of_direct_pdf_pages(caplog):
    deps = make_deps()
    deps.repo.pages = [(1, b"img-1"), (2, b"img-2")]
    deps.repo.pdf = {1: (b"pdf-a", 1), 2: (b"pdf-a", 2)}
    deps.read_pdf_text = lambda pdf, page_index: page1_words()
    with caplog.at_level(logging.INFO, logger=sp.__name__):
        run(sp.run_scan_job(deps, 42))

    assert deps.ocr.calls == 0
    assert "text pdf pages read directly: scan_id=42 count=2" in caplog.text
    # 처방 글자는 로그에 남지 않음(NFR-004)
    assert "가상" not in caplog.text and "홍길동" not in caplog.text


def test_job_without_direct_pdf_pages_does_not_log_count(caplog):
    deps = make_deps()  # 사진 1장만
    with caplog.at_level(logging.INFO, logger=sp.__name__):
        run(sp.run_scan_job(deps, 42))

    assert "text pdf pages read directly" not in caplog.text
    assert deps.repo.pdf_text_pages is None  # 바로 읽은 페이지가 없으면 부르지 않음(모두 기본값 ocr)


def test_job_success_end_to_end():
    deps = make_deps()
    run(sp.run_scan_job(deps, 42))
    doc = deps.repo.doc
    assert doc.status == DocumentStatus.OCR_DONE and doc.step is None

    # LLM에는 가린 줄만 갔음
    sent = "\n".join(deps.llm.seen[0])
    assert "홍길동" not in sent and "900101" not in sent and "[이름]" in sent
    assert sent.splitlines()[0].startswith("[p1-l0]")

    # 원문 줄 순서대로 정렬, line_no 다시 매김
    drugs = doc.parsed_result["drugs"]
    assert [d["drug_name"]["value"] for d in drugs] == ["가상정5mg", "가상캡슐"]
    assert [d["line_no"] for d in drugs] == [1, 2]

    first = drugs[0]
    assert first["times_per_day"] == {"value": 3, "confidence": 0.72, "needs_check": True}  # 0.8 미만
    assert first["total_days"]["confidence"] == 0.94  # 약 이름 속 '5mg'이 아니라 일수 칸의 5
    assert first["dose_per_time"]["min"] == 1 and first["dose_per_time"]["needs_check"] is False
    assert first["match"]["status"] == "exact" and first["is_oral"] is True
    assert first["dosage"]["needs_confirm"] is False
    assert drugs[1]["dosage"]["needs_confirm"] is True  # 복용 조건 없음 → 확인 필요

    # 날짜는 2026.11.20 → 2026-11-20 으로 형태가 바뀌어도 숫자가 같으면 원문 신뢰도
    assert doc.parsed_result["prescribed_date"] == {"value": "2026-11-20", "confidence": 0.93, "needs_check": False}

    # GET 응답이 계약과 맞음
    resp = run(sp.get_scan(deps, 42, 7, fill_default_meals=fill_meals_passthrough))
    assert isinstance(resp, ScanOcrDoneResponse)
    TypeAdapter(ScanStatusResponse).validate_python(resp.model_dump(mode="json"))


def test_changed_value_has_no_confidence():
    llm = json.loads(json.dumps(GOOD_LLM))
    llm["drugs"][1]["drug_name"] = "가상정 5mg"  # 띄어쓰기만 다르면 같은 값으로 봄
    llm["drugs"][0]["drug_name"] = "가상캡슐250"  # 원문에 없는 글자 → OCR 줄에 없는 약이라 빠짐(#102)
    deps = make_deps([llm])
    run(sp.run_scan_job(deps, 42))
    by_name = {d["line_no"]: d["drug_name"] for d in deps.repo.doc.parsed_result["drugs"]}
    assert by_name[1]["confidence"] == 0.91
    assert list(by_name) == [1]


@pytest.mark.parametrize("fail_times, status", [(2, DocumentStatus.OCR_DONE), (3, DocumentStatus.OCR_FAILED)])
def test_ocr_retry_twice(fail_times, status):
    deps = make_deps(ocr=FakeOcr(fail_times=fail_times))
    run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.status == status
    if status == DocumentStatus.OCR_FAILED:
        assert deps.repo.doc.fail_reason == FailReason.OCR_ERROR


def test_llm_retry_once_then_structure_error():
    assert_reason(make_deps(["not json", "```json\n{bad}\n```"]), FailReason.STRUCTURE_ERROR)
    deps = make_deps(["not json", GOOD_LLM])
    run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.status == DocumentStatus.OCR_DONE


def test_no_drug_found():
    assert_reason(make_deps([{"hospital_name": None, "drugs": []}]), FailReason.NO_DRUG_FOUND)


def test_no_text():
    class Blank(FakeOcr):
        async def read_page(self, image):
            return [sp.make_line(0, 0, [W("흐림", 0.2)])]

    assert_reason(make_deps(ocr=Blank()), FailReason.NO_TEXT)


def test_timeout_during_job():
    deps = make_deps(doc=new_doc(processing_started_at=NOW - timedelta(seconds=91)))
    assert_reason(deps, FailReason.TIMEOUT)


def test_cancel_during_job_discards_result():
    deps = make_deps()
    deps.repo.expire_after_reads = 2  # 읽기 도중 취소됨
    run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.status == DocumentStatus.EXPIRED
    assert deps.repo.doc.parsed_result is None


# ---------------------------------------------------------------------------
# 읽기 전 PDF 그리기 (NFR-002: 업로드 요청이 아니라 읽기 작업에서 그림)
# ---------------------------------------------------------------------------
def test_job_draws_pdf_pages_before_reading():
    deps = make_deps()
    ocr_calls_when_drawn = []
    deps.files.on_draw = lambda: ocr_calls_when_drawn.append(deps.ocr.calls)
    run(sp.run_scan_job(deps, 42))
    assert deps.files.drawn == [42] and ocr_calls_when_drawn == [0]  # OCR보다 먼저
    assert deps.repo.doc.status == DocumentStatus.OCR_DONE


def test_job_from_saved_lines_does_not_draw_again():
    # 문서 종류 다시 고르기는 저장된 줄에서 시작. 그리기·OCR을 다시 하지 않음(12/14 채민)
    deps = make_deps()
    deps.repo.lines = [{"page_no": 1, "line_idx": 0, "words": [["가상정5mg", 0.95]]}]
    run(sp.run_scan_job(deps, 42, from_saved_lines=True))
    assert deps.files.drawn == [] and deps.ocr.calls == 0


def test_job_checks_cancel_before_drawing():
    deps = make_deps(doc=new_doc(status=DocumentStatus.EXPIRED))  # 큐에서 기다리는 사이 취소됨
    run(sp.run_scan_job(deps, 42))
    assert deps.files.drawn == [] and deps.ocr.calls == 0


def test_job_queued_over_90_seconds_times_out_before_drawing():
    # 90초는 업로드 시각부터. 워커에서 다시 재지 않음(12/14 설아)
    deps = make_deps(doc=new_doc(processing_started_at=NOW - timedelta(seconds=91)))
    assert_reason(deps, FailReason.TIMEOUT)
    assert deps.files.drawn == []


def test_job_broken_pdf_drawing_is_ocr_error_without_retry(caplog):
    deps = make_deps()

    def broken():
        raise sp.ScanFailed(FailReason.OCR_ERROR) from ValueError("가상정비밀약")

    deps.files.on_draw = broken
    with caplog.at_level(logging.INFO, logger=sp.__name__):
        assert_reason(deps, FailReason.OCR_ERROR)
    assert deps.files.drawn == [42] and deps.ocr.calls == 0  # 다시 그리지 않고 OCR도 안 부름
    assert "pdf page draw failed: scan_id=42 error=ValueError" in caplog.text
    assert "가상정비밀약" not in caplog.text


def test_job_original_deleted_by_cancel_ends_quietly(caplog):
    # 읽는 중 취소(DELETE)로 원본이 지워졌으면 에러 없이 끝(12/14 채민)
    deps = make_deps()

    def cancelled_and_gone():
        deps.repo.doc = replace(deps.repo.doc, status=DocumentStatus.EXPIRED)
        raise FileNotFoundError

    deps.files.on_draw = cancelled_and_gone
    with caplog.at_level(logging.WARNING, logger=sp.__name__):
        run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.status == DocumentStatus.EXPIRED and deps.repo.doc.fail_reason is None
    assert deps.ocr.calls == 0 and caplog.text == ""
    # PDF가 여럿이면 앞 파일 그림이 취소 뒤에 저장됐을 수 있어 다시 지움(#271 채민 리뷰)
    assert deps.files.deleted == [42]


def test_job_original_missing_without_cancel_is_ocr_error():
    deps = make_deps()

    def gone():
        raise FileNotFoundError

    deps.files.on_draw = gone
    assert_reason(deps, FailReason.OCR_ERROR)
    assert deps.ocr.calls == 0


def test_job_cancelled_while_drawing_deletes_drawn_pages():
    # 취소가 파일을 먼저 지운 뒤 그림이 생기면 정리 작업도 다시 찾지 못해서, 그린 쪽에서 다시 지움
    deps = make_deps()
    deps.files.on_draw = lambda: setattr(deps.repo, "doc", replace(deps.repo.doc, status=DocumentStatus.EXPIRED))
    run(sp.run_scan_job(deps, 42))
    assert deps.files.deleted == [42] and deps.ocr.calls == 0
    assert deps.repo.doc.status == DocumentStatus.EXPIRED


def assert_reason(deps, reason):
    run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.status == DocumentStatus.OCR_FAILED
    assert deps.repo.doc.fail_reason == reason


# ---------------------------------------------------------------------------
# GET 시간 초과, 문서 종류 다시 고르기
# ---------------------------------------------------------------------------
def test_get_marks_timeout_when_job_stalled():
    deps = make_deps(doc=new_doc(processing_started_at=NOW - timedelta(seconds=120)))
    resp = run(sp.get_scan(deps, 42, 7, fill_default_meals=fill_meals_passthrough))
    assert resp.status == DocumentStatus.OCR_FAILED and resp.fail_reason == FailReason.TIMEOUT
    assert resp.message.startswith("인식에 실패했어요")


@pytest.mark.parametrize(
    "status, reason, ok",
    [
        (DocumentStatus.OCR_DONE, None, True),
        (DocumentStatus.OCR_FAILED, FailReason.NO_DRUG_FOUND, True),
        (DocumentStatus.OCR_FAILED, FailReason.STRUCTURE_ERROR, True),
        (DocumentStatus.OCR_FAILED, FailReason.NO_TEXT, False),
        (DocumentStatus.UPLOADED, None, False),
    ],
)
def test_can_repick(status, reason, ok):
    assert sp.can_repick_doc_type(new_doc(status=status, fail_reason=reason)) is ok


def test_repick_reuses_masked_lines_without_ocr():
    deps = make_deps(llm_responses=(GOOD_LLM, GOOD_LLM))
    run(sp.run_scan_job(deps, 42))
    ocr_calls = deps.ocr.calls
    scheduled = []
    resp = run(
        sp.repick_doc_type(
            deps, 42, 7, DocType.PILL_ENVELOPE, schedule=lambda fn, *a, **k: scheduled.append((fn, a, k))
        )
    )
    assert resp.step == ScanStep.STRUCTURING and resp.doc_type == DocType.PILL_ENVELOPE
    assert deps.repo.doc.status == DocumentStatus.UPLOADED and deps.repo.doc.step == ScanStep.STRUCTURING
    assert scheduled == [(enqueue_scan, (42,), {"from_saved_lines": True})]  # 워커가 저장된 줄에서 다시 읽음
    run(sp.run_scan_job(deps, 42, from_saved_lines=True))
    assert deps.ocr.calls == ocr_calls  # OCR 다시 안 부름
    assert deps.repo.doc.status == DocumentStatus.OCR_DONE
    assert deps.repo.doc.doc_type == DocType.PILL_ENVELOPE
    assert "홍길동" not in json.dumps(deps.repo.lines, ensure_ascii=False)  # 저장된 줄도 가린 값


def _repick(deps, user_id=7):
    scheduled = []
    coro = sp.repick_doc_type(
        deps, 42, user_id, DocType.PILL_ENVELOPE, schedule=lambda fn, *a, **k: scheduled.append((fn, a, k))
    )
    return coro, scheduled


@pytest.mark.parametrize(
    "status, code",
    [
        (DocumentStatus.UPLOADED, ErrorCode.DOCUMENT_NOT_READY),
        (DocumentStatus.CONFIRMED, ErrorCode.DOCUMENT_ALREADY_CONFIRMED),
        (DocumentStatus.EXPIRED, ErrorCode.DOCUMENT_EXPIRED),
    ],
)
def test_repick_state_errors(status, code):
    deps = make_deps(doc=new_doc(status=status))
    coro, scheduled = _repick(deps)
    with pytest.raises(ScanStateError) as e:
        run(coro)
    assert e.value.code == code and scheduled == []
    assert deps.repo.doc.status == status  # 바뀌지 않음


def test_repick_other_user_not_found():
    deps = make_deps(doc=new_doc(status=DocumentStatus.OCR_DONE, parsed_result={}))
    coro, scheduled = _repick(deps, user_id=999)
    with pytest.raises(ScanStateError) as e:
        run(coro)
    assert e.value.code == ErrorCode.NOT_FOUND and scheduled == []
    assert deps.repo.doc.status == DocumentStatus.OCR_DONE


def test_repick_unretryable_failure_is_validation_error():
    deps = make_deps(doc=new_doc(status=DocumentStatus.OCR_FAILED, fail_reason=FailReason.NO_TEXT))
    coro, scheduled = _repick(deps)
    with pytest.raises(sp.ScanValidationError):
        run(coro)
    assert scheduled == []


# ---------------------------------------------------------------------------
# PATCH 고친 값
# ---------------------------------------------------------------------------
def test_edit_marks_user_fields():
    r = edit({"prescribed_date": "2026-11-19", "drugs": [{"line_no": 1, "times_per_day": 2}]})
    assert r["edited"] is True
    assert r["prescribed_date"] == {"value": "2026-11-19", "confidence": None, "needs_check": False}
    d = r["drugs"][0]
    assert d["times_per_day"] == {"value": 2, "confidence": None, "needs_check": False}
    assert len(d["dosage"]["doses"]) == 2  # 횟수에 맞춰 회차 다시 만듦


def test_edit_dose_text_reparsed():
    d = edit({"drugs": [{"line_no": 2, "dose_per_time": {"text": "1/2정"}}]})["drugs"][1]
    assert (d["dose_per_time"]["min"], d["dose_per_time"]["unit"], d["dose_per_time"]["needs_check"]) == (
        0.5,
        "정",
        False,
    )


def test_edit_dose_marks_edited():
    # 고친 용량은 edited: true. 읽을 수 있으면 needs_check: false (명세서 6-2)
    d = edit({"drugs": [{"line_no": 2, "dose_per_time": {"text": "1/2정"}}]})["drugs"][1]
    assert d["dose_per_time"]["edited"] is True and d["dose_per_time"]["needs_check"] is False


def test_edit_dose_unparsed_keeps_needs_check():
    # 6-2 예외: 고친 용량을 읽을 수 없으면(parsed: false) needs_check: true 유지
    d = edit({"drugs": [{"line_no": 2, "dose_per_time": {"text": "적당량"}}]})["drugs"][1]
    dose = d["dose_per_time"]
    assert (dose["parsed"], dose["needs_check"], dose["edited"], dose["confidence"]) == (False, True, True, None)


def test_ocr_dose_not_edited():
    # 고치지 않은 줄의 용량은 edited: false
    d = edit({"drugs": [{"line_no": 2, "times_per_day": 2}]})["drugs"][0]
    assert d["dose_per_time"].get("edited", False) is False


def test_edit_dosage_sets_user():
    d = edit(
        {
            "drugs": [
                {
                    "line_no": 2,
                    "dosage": {
                        "as_needed": False,
                        "doses": [
                            {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
                            {"dose_no": 2, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
                        ],
                    },
                }
            ]
        }
    )["drugs"][1]
    assert d["dosage"]["parsed_by"] == "user" and d["dosage"]["needs_confirm"] is False


def test_edit_drug_id_and_new_and_delete():
    r = edit(
        {
            "drugs": [
                {"line_no": 2, "drug_id": 2210},
                {"line_no": 1, "deleted": True},
                {
                    "drug_name": "가상시럽",
                    "drug_id": None,
                    "dose_per_time": {"text": "5mL"},
                    "times_per_day": 3,
                    "total_days": 3,
                },
            ]
        }
    )
    assert [d["line_no"] for d in r["drugs"]] == [2, 3]
    assert r["drugs"][0]["match"] == {"status": "exact", "drug_id": 2210, "candidates": []}
    new = r["drugs"][1]
    assert new["page_no"] is None and new["raw_text"] is None
    assert new["dose_per_time"]["unit"] == "mL"


@pytest.mark.parametrize(
    "body, path",
    [
        ({"drugs": [{"line_no": 99, "times_per_day": 1}]}, "drugs[0].line_no"),
        ({"drugs": [{"line_no": 1, "drug_id": 5555}]}, "drugs[0].drug_id"),
        (
            {
                "drugs": [
                    {
                        "line_no": 1,
                        "dosage": {
                            "doses": [{"dose_no": 1, "meal": None, "timing": "between_meals", "offset_min": None}]
                        },
                    }
                ]
            },
            "drugs[0].dosage.doses[0].timing",
        ),
    ],
)
def test_edit_validation_errors(body, path):
    with pytest.raises(sp.ScanValidationError) as e:
        edit(body)
    assert path in e.value.fields


# ---------------------------------------------------------------------------
# 확정·취소·정리
# ---------------------------------------------------------------------------
def test_confirm_deletes_files_after_commit_even_if_delete_fails():
    from fastapi import BackgroundTasks

    deps = make_deps(files=FakeFiles(fail=True))
    run(sp.run_scan_job(deps, 42))
    calls = []
    tasks = BackgroundTasks()

    async def fake_create(conn, user_id, data, **kw):
        calls.append((conn, kw["source"], kw["medical_document_id"], kw["background_tasks"]))
        return created()

    resp = run(sp.confirm_scan(deps, 42, 7, confirm_body(), fake_create, background_tasks=tasks))
    assert resp.prescription_id == 88
    assert calls == [("conn", "ocr", 42, tasks)]  # 트랜잭션 연결과 BackgroundTasks를 그대로 넘김
    assert deps.repo.doc.pages_left is True  # 삭제 실패 → 정리 작업 몫


def test_confirm_response_has_only_four_fields():
    from fastapi import BackgroundTasks

    deps = make_deps(files=FakeFiles())
    run(sp.run_scan_job(deps, 42))

    async def fake_create(conn, user_id, data, **kw):
        return created()

    resp = run(sp.confirm_scan(deps, 42, 7, confirm_body(), fake_create, background_tasks=BackgroundTasks()))
    assert set(resp.model_dump()) == {"scan_id", "status", "prescription_id", "conditions_to_confirm"}
    assert resp.status == DocumentStatus.CONFIRMED and resp.scan_id == 42
    assert resp.conditions_to_confirm[0].condition_id == 5
    assert deps.files.deleted == [42]


def test_confirm_validation_error_keeps_doc_and_files():
    from fastapi import BackgroundTasks

    from app.services.prescription_service import PrescriptionValidationError

    deps = make_deps(files=FakeFiles())
    run(sp.run_scan_job(deps, 42))
    fields = {"drugs[0].dose_per_time.text": "용량을 입력해 주세요"}

    async def fake_create(conn, user_id, data, **kw):
        raise PrescriptionValidationError(fields)

    with pytest.raises(PrescriptionValidationError) as e:
        run(sp.confirm_scan(deps, 42, 7, confirm_body(), fake_create, background_tasks=BackgroundTasks()))
    assert e.value.fields == fields
    assert deps.files.deleted == [] and deps.repo.doc.status == DocumentStatus.OCR_DONE


def test_cancel_is_idempotent():
    deps = make_deps()
    run(sp.cancel_scan(deps, 42, 7))
    assert deps.repo.doc.status == DocumentStatus.EXPIRED and deps.files.deleted == [42]
    run(sp.cancel_scan(deps, 42, 7))
    assert deps.files.deleted == [42]


def test_cleanup_selection():
    docs = [
        new_doc(scan_id=1, status=DocumentStatus.OCR_DONE, image_delete_due_at=NOW - timedelta(minutes=1)),
        new_doc(scan_id=2, status=DocumentStatus.OCR_DONE),
        new_doc(scan_id=3, status=DocumentStatus.CONFIRMED, pages_left=True),
        new_doc(scan_id=4, status=DocumentStatus.EXPIRED, pages_left=False),
    ]
    acts = {a.scan_id: a for a in sp.select_cleanup_actions(docs, NOW)}
    assert set(acts) == {1, 3}
    assert acts[1].expire is True and acts[3].expire is False


def test_confirm_rejects_not_ready_and_other_user():
    from fastapi import BackgroundTasks

    deps = make_deps()  # 아직 uploaded
    body, tasks = confirm_body(), BackgroundTasks()

    async def never(*a, **k):
        raise AssertionError("부르면 안 됨")

    with pytest.raises(ScanStateError) as e:
        run(sp.confirm_scan(deps, 42, 7, body, never, background_tasks=tasks))
    assert e.value.code == ErrorCode.DOCUMENT_NOT_READY
    with pytest.raises(ScanStateError) as e:
        run(sp.confirm_scan(deps, 42, 999, body, never, background_tasks=tasks))
    assert e.value.code == ErrorCode.NOT_FOUND


def test_ocr_call_timeout_counts_as_failure():
    class Slow(FakeOcr):
        async def read_page(self, image):
            await asyncio.sleep(1)

    sp_timeout, sp.OCR_TIMEOUT_SEC = sp.OCR_TIMEOUT_SEC, 0.01
    try:
        assert_reason(make_deps(ocr=Slow()), FailReason.OCR_ERROR)
    finally:
        sp.OCR_TIMEOUT_SEC = sp_timeout


def test_drug_matching_runs_concurrently():
    class CountingCatalog(FakeCatalog):
        running = peak = 0

        async def match(self, name):
            CountingCatalog.running += 1
            CountingCatalog.peak = max(CountingCatalog.peak, CountingCatalog.running)
            await asyncio.sleep(0.01)
            CountingCatalog.running -= 1
            return await super().match(name)

    deps = make_deps()
    deps.catalog = CountingCatalog()
    run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.status == DocumentStatus.OCR_DONE
    assert CountingCatalog.peak == 2  # 약 2개를 동시에 매칭


def test_cleanup_skips_doc_confirmed_in_between():
    deps = make_deps(doc=new_doc(status=DocumentStatus.OCR_DONE, image_delete_due_at=NOW - timedelta(minutes=1)))
    stale = deps.repo.doc
    deps.repo.doc = replace(stale, status=DocumentStatus.CONFIRMED)  # 목록을 뽑은 뒤 확정됨
    run(sp.run_cleanup(deps, [stale]))
    assert deps.repo.doc.status == DocumentStatus.CONFIRMED


def test_mask_lines_phone_split_over_two_lines():
    # 실제 CLOVA 응답 case12: '연락처: 010-' / '0000-0000' 이 두 줄로 나뉨
    lines = [
        sp.make_line(
            1,
            4,
            [W("주민등록번호:", 0.99), W("000101-3000000", 0.99), W("|", 0.99), W("연락처:", 0.99), W("010-", 0.99)],
        ),
        sp.make_line(1, 5, [W("0000-0000", 1.0)]),
        sp.make_line(1, 6, [W("의약품명", 0.99)]),
    ]
    masked = sp.mask_lines(lines)
    assert masked[0].text == "주민등록번호: [주민번호] | 연락처: [연락처]"
    assert masked[1].text == ""
    assert masked[2].text == "의약품명"
    assert [ln.line_idx for ln in masked] == [4, 5, 6]


def test_mask_lines_same_as_mask_line_when_not_split():
    lines = [
        sp.make_line(1, 0, [W("TEL:", 0.99), W("053-123-4567", 0.99)]),
        sp.make_line(1, 1, [W("세토펜정", 0.99), W("1정", 0.99), W("3회", 0.99), W("3일", 0.99)]),
    ]
    assert [ln.text for ln in sp.mask_lines(lines)] == [sp.mask_line(ln).text for ln in lines]


# ---------------------------------------------------------------------------
# 빠진 약 알림 (6-2, 이슈 #45)
# ---------------------------------------------------------------------------
def llm_without_gasang():
    llm = json.loads(json.dumps(GOOD_LLM))
    llm["drugs"] = [d for d in llm["drugs"] if d["line_ref"] != "p1-l3"]  # LLM이 가상정 줄을 빠뜨림
    return llm


def job_with_missing_drug():
    deps = make_deps([llm_without_gasang()])
    run(sp.run_scan_job(deps, 42))
    return deps


def test_no_alert_when_all_drugs_listed():
    deps = make_deps()
    run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.parsed_result["possibly_missing"] == []


def test_dropped_drug_is_alerted_and_in_response():
    deps = job_with_missing_drug()
    doc = deps.repo.doc
    assert doc.status == DocumentStatus.OCR_DONE
    assert [d["drug_name"]["value"] for d in doc.parsed_result["drugs"]] == ["가상캡슐"]
    assert doc.parsed_result["possibly_missing"] == [
        {
            "page_no": 1,
            "raw_text": "가상정5mg 1정 3 5 식후30분",
            "drug_name": "가상정5mg",
            "drug_id": 1203,
            "item_name": "가상정 5mg",
        }
    ]
    resp = run(sp.get_scan(deps, 42, 7, fill_default_meals=fill_meals_passthrough))
    assert [m.drug_id for m in resp.possibly_missing] == [1203]
    TypeAdapter(ScanStatusResponse).validate_python(resp.model_dump(mode="json"))


def test_adding_same_drug_clears_alert():
    parsed = job_with_missing_drug().repo.doc.parsed_result
    lookup = {1203: ("가상정 5mg", True), 2210: ("가상캡슐 250mg", True)}

    def patch(body):
        req = ScanEditRequest.model_validate(body)
        return sp.apply_edits(parsed, req, drug_lookup=lookup, instructions=FakeInstructions(), today=NOW.date())

    # 다른 약을 추가하면 알림은 그대로
    other = patch({"drugs": [{"drug_name": "가상캡슐 250mg", "drug_id": 2210}]})
    assert [m["drug_id"] for m in other["possibly_missing"]] == [1203]
    # [이 약 추가하기]로 같은 drug_id를 추가하면 알림이 사라짐
    added = patch({"drugs": [{"drug_name": "가상정5mg", "drug_id": 1203}]})
    assert added["possibly_missing"] == []
    # 있던 줄의 약을 그 약으로 바꿔도 사라짐
    changed = patch({"drugs": [{"line_no": 1, "drug_id": 1203}]})
    assert changed["possibly_missing"] == []


def test_missing_check_error_does_not_fail_scan():
    class NoNamesCatalog(FakeCatalog):
        async def get_many(self, drug_ids):
            raise RuntimeError("db down")

    deps = make_deps([llm_without_gasang()])
    deps.catalog = NoNamesCatalog()
    run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.status == DocumentStatus.OCR_DONE  # 보조 기능이라 인식 결과는 그대로
    assert deps.repo.doc.parsed_result["possibly_missing"] == []


def test_result_saved_before_alerts_reads_as_empty():
    # 이 기능 전에 저장된 parsed_result(possibly_missing 칸 없음)도 그대로 읽힘
    deps = make_deps()
    run(sp.run_scan_job(deps, 42))
    old = dict(deps.repo.doc.parsed_result)
    del old["possibly_missing"]
    deps.repo.doc = replace(deps.repo.doc, parsed_result=old)
    resp = run(sp.get_scan(deps, 42, 7, fill_default_meals=fill_meals_passthrough))
    assert resp.possibly_missing == []


# ---------------------------------------------------------------------------
# 소유·상태 확인
# ---------------------------------------------------------------------------
def test_get_other_users_doc_is_not_found_and_untouched():
    deps = make_deps(doc=new_doc(user_id=7, processing_started_at=NOW - timedelta(seconds=200)))
    with pytest.raises(ScanStateError) as e:
        run(sp.get_scan(deps, 42, 999, fill_default_meals=fill_meals_passthrough))
    assert e.value.code == ErrorCode.NOT_FOUND
    assert deps.repo.doc.status == DocumentStatus.UPLOADED  # 시간 초과 처리 안 함


@pytest.mark.parametrize(
    "status, code",
    [
        (DocumentStatus.UPLOADED, ErrorCode.DOCUMENT_NOT_READY),
        (DocumentStatus.OCR_FAILED, ErrorCode.DOCUMENT_NOT_READY),
        (DocumentStatus.CONFIRMED, ErrorCode.DOCUMENT_ALREADY_CONFIRMED),
        (DocumentStatus.EXPIRED, ErrorCode.DOCUMENT_EXPIRED),
    ],
)
def test_require_ocr_done(status, code):
    with pytest.raises(ScanStateError) as e:
        sp.require_ocr_done(new_doc(status=status))
    assert e.value.code == code


# ---------------------------------------------------------------------------
# PATCH 고친 값 저장 (회원·상태 확인)
# ---------------------------------------------------------------------------
def test_save_edits_saves_and_returns_edited():
    deps = make_deps(doc=new_doc(status=DocumentStatus.OCR_DONE, parsed_result=parsed_after_job()))
    resp = run(
        sp.save_edits(
            deps, 42, 7, ScanEditRequest(prescribed_date="2026-11-19"), fill_default_meals=fill_meals_passthrough
        )
    )
    assert resp.edited is True and deps.repo.doc.parsed_result["edited"] is True
    assert deps.repo.doc.parsed_result["prescribed_date"]["value"] == "2026-11-19"


@pytest.mark.parametrize(
    "status, code",
    [
        (DocumentStatus.EXPIRED, ErrorCode.DOCUMENT_EXPIRED),
        (DocumentStatus.CONFIRMED, ErrorCode.DOCUMENT_ALREADY_CONFIRMED),
        (DocumentStatus.UPLOADED, ErrorCode.DOCUMENT_NOT_READY),
    ],
)
def test_save_edits_rejects_closed_doc_without_saving(status, code):
    before = parsed_after_job()
    deps = make_deps(doc=new_doc(status=status, parsed_result=before))
    with pytest.raises(ScanStateError) as e:
        run(sp.save_edits(deps, 42, 7, ScanEditRequest(hospital_name="x"), fill_default_meals=fill_meals_passthrough))
    assert e.value.code == code and deps.repo.doc.parsed_result == before


def test_save_edits_other_user_not_found():
    before = parsed_after_job()
    deps = make_deps(doc=new_doc(status=DocumentStatus.OCR_DONE, parsed_result=before))
    with pytest.raises(ScanStateError) as e:
        run(sp.save_edits(deps, 42, 999, ScanEditRequest(hospital_name="x"), fill_default_meals=fill_meals_passthrough))
    assert e.value.code == ErrorCode.NOT_FOUND and deps.repo.doc.parsed_result == before


def test_save_edits_invalid_field_saves_nothing():
    before = parsed_after_job()
    deps = make_deps(doc=new_doc(status=DocumentStatus.OCR_DONE, parsed_result=before))
    req = ScanEditRequest.model_validate({"hospital_name": "x", "drugs": [{"line_no": 999}]})
    with pytest.raises(sp.ScanValidationError):
        run(sp.save_edits(deps, 42, 7, req, fill_default_meals=fill_meals_passthrough))
    assert deps.repo.doc.parsed_result == before


# ---------------------------------------------------------------------------
# OCR 줄에 없는 약 빼기 (#102, 명세 6장 POST /scans 비고)
# ---------------------------------------------------------------------------
def _doc(*drugs) -> sp.LlmDocument:
    return sp.LlmDocument(drugs=[sp.LlmDrug(line_ref=ref, drug_name=name) for ref, name in drugs])


def _lines(*texts) -> list[sp.OcrLine]:
    return [sp.make_line(1, i, [W(t, 0.9) for t in text.split()]) for i, text in enumerate(texts)]


def test_drop_unknown_line_ref():
    kept, dropped = sp.drop_drugs_not_in_lines(_doc(("p9-l99", "노바스크정")), _lines("노바스크정 5mg 1 1 30"))
    assert kept.drugs == [] and dropped == 1


def test_drop_name_not_in_line():
    kept, dropped = sp.drop_drugs_not_in_lines(_doc(("p1-l0", "아스피린정")), _lines("노바스크정 5mg 1 1 30"))
    assert kept.drugs == [] and dropped == 1


def test_keep_name_with_different_spacing():
    kept, dropped = sp.drop_drugs_not_in_lines(_doc(("p1-l0", "노바스크정")), _lines("노바스크 정 5mg 1 1 30"))
    assert [d.drug_name for d in kept.drugs] == ["노바스크정"] and dropped == 0


def test_keep_same_drug_on_two_lines():
    lines = _lines("무코스타정 1정 3 5", "무코스타정 1정 3 3")
    kept, dropped = sp.drop_drugs_not_in_lines(_doc(("p1-l0", "무코스타정"), ("p1-l1", "무코스타정")), lines)
    assert [d.line_ref for d in kept.drugs] == ["p1-l0", "p1-l1"] and dropped == 0


def test_drop_keeps_doc_fields():
    doc = sp.LlmDocument(hospital_name="가상내과의원", drugs=[sp.LlmDrug(line_ref="p9-l9", drug_name="x")])
    kept, _ = sp.drop_drugs_not_in_lines(doc, _lines("가상내과의원"))
    assert kept.hospital_name == "가상내과의원"


def test_job_all_dropped_is_no_drug_found():
    invented = {"drugs": [{"line_ref": "p1-l3", "drug_name": "지어낸정"}]}
    deps = make_deps([invented])
    run(sp.run_scan_job(deps, 42))
    assert deps.repo.doc.fail_reason == FailReason.NO_DRUG_FOUND


def test_job_passes_user_id():
    deps = make_deps()
    run(sp.run_scan_job(deps, 42))
    assert deps.llm.seen_user_ids == [deps.repo.doc.user_id]


def test_job_dropped_drug_line_can_be_missing_candidate():
    wrong_line = {
        "drugs": [
            {"line_ref": "p1-l4", "drug_name": "가상캡슐", "dose_text": "1캡슐", "times_per_day": 2, "total_days": 5},
            {"line_ref": "p1-l4", "drug_name": "가상정5mg"},  # 가리킨 줄에 없는 이름 → 빠짐
        ]
    }
    deps = make_deps([wrong_line])
    run(sp.run_scan_job(deps, 42))
    parsed = deps.repo.doc.parsed_result
    assert [d["drug_name"]["value"] for d in parsed["drugs"]] == ["가상캡슐"]
    assert [m["drug_id"] for m in parsed["possibly_missing"]] == [1203]


# ---------------------------------------------------------------------------
# LLM 단계 시간 예산 (#102 리뷰): 남은 작업 시간 안에 끝나지 않으면 timeout
# ---------------------------------------------------------------------------
class SlowLlm:
    def __init__(self, delay):
        self.delay, self.calls = delay, 0

    async def structure(self, numbered_lines, doc_type, *, user_id):
        self.calls += 1
        await asyncio.sleep(self.delay)
        return json.dumps(GOOD_LLM, ensure_ascii=False)


def test_llm_step_stops_at_remaining_job_time():
    almost_over = new_doc(processing_started_at=NOW - sp.JOB_TIMEOUT + timedelta(milliseconds=100))
    deps = replace(make_deps(doc=almost_over), llm=SlowLlm(delay=5))
    run(asyncio.wait_for(sp.run_scan_job(deps, 42), timeout=2))  # 5초를 다 기다리지 않음
    assert deps.repo.doc.fail_reason == FailReason.TIMEOUT
    assert deps.llm.calls == 1  # 시간이 다 되면 재요청하지 않음


def test_drop_empty_drug_name():
    kept, dropped = sp.drop_drugs_not_in_lines(_doc(("p1-l0", ""), ("p1-l0", " ")), _lines("노바스크정 5mg 1 1 30"))
    assert kept.drugs == [] and dropped == 2
