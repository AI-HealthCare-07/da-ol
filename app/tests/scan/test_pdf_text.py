import ctypes
import io
import threading

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
import pytest

import app.services.scan_service as sp
from app.services import pdf_text
from app.services.pdf_text import Char, group_lines, is_readable, read_pdf_page_text
from app.services.scan_upload import UploadedFile, prepare_pages
from app.tests.scan.test_scan_upload import pdf_bytes


def ch(text: str, left: float, bottom: float, height: float = 10.0, width: float = 10.0) -> Char:
    """글자 하나. PDF 좌표라 y는 위로 갈수록 큽니다."""
    return Char(text, left, bottom, left + width, bottom + height)


def test_group_lines_puts_chars_of_similar_height_on_one_line():
    # 같은 줄: 세로 중심이 조금 흔들려도(높이 절반 이내) 한 줄, 글자 크기가 달라도 한 줄
    chars = [ch("A", 0, 100), ch("B", 10, 102), ch("C", 20, 98, height=14)]

    lines = group_lines(chars)
    assert len(lines) == 1
    assert sorted("".join(lines[0])) == ["A", "B", "C"]  # 줄 안 순서는 다음 항목(왼쪽→오른쪽)에서 확인


def test_group_lines_orders_lines_top_to_bottom():
    # 아래 줄 글자를 먼저 넣어도, y가 큰(위쪽) 줄이 먼저 나옴
    chars = [ch("C", 0, 50), ch("D", 10, 50), ch("A", 0, 100), ch("B", 10, 100), ch("E", 0, 0)]

    assert group_lines(chars) == [["AB"], ["CD"], ["E"]]


def test_group_lines_splits_lines_farther_than_half_height():
    # 세로 중심 차이가 높이 절반(5)을 넘으면 다른 줄
    chars = [ch("A", 0, 100), ch("B", 10, 94)]

    assert group_lines(chars) == [["A"], ["B"]]


def test_group_lines_empty():
    assert group_lines([]) == []


def test_group_lines_orders_chars_left_to_right():
    chars = [ch("C", 20, 100), ch("A", 0, 100), ch("B", 10, 100)]

    assert group_lines(chars) == [["ABC"]]


def test_group_lines_splits_words_at_space_chars():
    # 공백 글자는 단어 경계로만 쓰고 단어에 넣지 않음
    chars = [ch("A", 0, 100), ch("B", 10, 100), ch(" ", 20, 100), ch("C", 23, 100), ch("D", 33, 100)]

    assert group_lines(chars) == [["AB", "CD"]]


def test_group_lines_splits_words_at_wide_gap():
    # 앞 글자와 가로 간격이 글자 높이 절반(5)을 넘으면 단어 경계: 표의 칸 사이
    chars = [ch("A", 0, 100), ch("B", 12, 100), ch("C", 28, 100), ch("D", 44, 100)]

    # A–B 간격 2(같은 단어), B–C 6·C–D 6(경계)
    assert group_lines(chars) == [["AB", "C", "D"]]


def test_group_lines_splits_words_at_line_break_chars():
    # pdfium이 넣는 줄바꿈 글자(크기 0 상자)는 단어 경계로만 쓰고 줄을 따로 만들지 않음
    chars = [ch("A", 0, 100), Char("\r", 0, 0, 0, 0), Char("\n", 0, 0, 0, 0), ch("B", 10, 100)]

    assert group_lines(chars) == [["A", "B"]]


def test_group_lines_normalizes_full_width_digits_and_dash_variants():
    # 사무용 프로그램 PDF는 전각 숫자·여러 줄표(－ ‐ −)를 씀. 가리기 규칙은 ASCII만 보므로 단어를 만들 때 맞춤
    text = "９００１０１－1234567 010‐1234−5678"
    chars = [ch(t, i * 10, 100) if t != " " else ch(" ", i * 10, 100) for i, t in enumerate(text)]

    assert group_lines(chars) == [["900101-1234567", "010-1234-5678"]]


def test_group_lines_composes_decomposed_hangul():
    # 맥에서 만든 PDF는 한글이 자모로 나뉘어(NFD) 나올 수 있음: ᄒ ᅩ ᆼ → 홍
    text = "\u1112\u1169\u11bc\u1100\u1175\u11af\u1103\u1169\u11bc"
    chars = [ch(t, i * 10, 100) for i, t in enumerate(text)]

    assert group_lines(chars) == [["홍길동"]]


def test_normalized_words_are_masked_like_ocr_words():
    # 바로 읽은 글자도 가리기 규칙에 걸리는지(NFR-004)
    text = "성명 \u1112\u1169\u11bc\u1100\u1175\u11af\u1103\u1169\u11bc ９００１０１－1234567 010－1234－5678"
    chars = [ch(t, i * 10, 100) for i, t in enumerate(text)]
    (words,) = group_lines(chars)
    line = sp.make_line(1, 0, [sp.OcrWord(w, 1.0) for w in words])

    assert sp.mask_line(line).text == "성명 [이름] [주민번호] [연락처]"


# 가상 처방전 한 쪽(실제 처방 아님). 공백 뺀 글자 34자, 한글 16자 / 숫자·공백 뺀 글자 20자
READABLE_PAGE = [["가상내과의원"], ["처방일", "2026-11-20"], ["가상정5mg", "1정", "3", "5", "식후30분"]]


def test_is_readable_accepts_korean_text_page():
    assert is_readable(READABLE_PAGE) is True


def test_is_readable_does_not_count_common_symbols_as_broken():
    # 처방전에 흔한 · × ° ± 는 Latin-1 영역이지만 깨진 글자가 아님
    assert is_readable([*READABLE_PAGE, ["1일·3회", "×2", "37.5°", "±1"]]) is True


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param([], id="empty"),
        pytest.param([["가상정5mg", "1정", "3"]], id="under-20-chars"),
        pytest.param(
            [["Virtual", "Clinic", "Prescription"], ["Tablet", "5mg", "가상정"]], id="hangul-under-30-percent"
        ),
        pytest.param([*READABLE_PAGE, ["ÃÃÃÃ"]], id="broken-chars-5-percent-or-more"),
        pytest.param([*READABLE_PAGE, ["\ufffd\ufffd"]], id="replacement-chars"),
        pytest.param(
            [["가", "상", "내", "과", "의", "원"], ["처", "방", "일"], ["가상정5mg", "1정", "식후30분"]],
            id="spaced-out-single-syllable-words",
        ),
    ],
)
def test_is_readable_rejects_pages_to_send_to_ocr(lines):
    assert is_readable(lines) is False


# ---------------------------------------------------------------------------
# read_pdf_page_text: 실제 PDF에서 글자 뽑기
# ---------------------------------------------------------------------------
def text_pdf(
    lines: list[str], *, font_size: float = 12, rotation: int = 0, hidden_lines: frozenset[int] = frozenset()
) -> bytes:
    """표준 글꼴(Helvetica)로 줄마다 글자를 넣은 1쪽 PDF. 한글은 Helvetica에 없어서 깨진 글자로 나옵니다."""
    pdf = pdfium.PdfDocument.new()
    page = pdf.new_page(595, 842)  # A4(pt)
    for i, line in enumerate(lines):
        obj = pdfium_c.FPDFPageObj_NewTextObj(pdf.raw, b"Helvetica", ctypes.c_float(font_size))
        text = (line + "\x00").encode("utf-16-le")
        pdfium_c.FPDFText_SetText(obj, ctypes.cast(ctypes.c_char_p(text), ctypes.POINTER(pdfium_c.FPDF_WCHAR)))
        pdfium_c.FPDFPageObj_Transform(obj, 1, 0, 0, 1, 50, 800 - i * font_size * 2)
        if i in hidden_lines:  # 렌더 모드 3: 화면에 안 보이는 글자(스캔본 위에 얹은 OCR 글자층)
            pdfium_c.FPDFTextObj_SetTextRenderMode(obj, pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE)
        pdfium_c.FPDFPage_InsertObject(page.raw, obj)
    page.gen_content()
    if rotation:
        page.set_rotation(rotation)
    buf = io.BytesIO()
    pdf.save(buf)
    page.close()
    pdf.close()
    return buf.getvalue()


def test_read_pdf_page_text_extracts_lines_and_words(monkeypatch):
    # 글자 뽑기 자체 확인: 판단(is_readable)만 통과시키고 영문 PDF를 읽음
    monkeypatch.setattr(pdf_text, "is_readable", lambda lines: True)
    data = text_pdf(["Virtual Clinic", "Tablet 5mg 3"])

    assert read_pdf_page_text(data, 0) == [["Virtual", "Clinic"], ["Tablet", "5mg", "3"]]


def test_read_pdf_page_text_returns_none_for_english_only_pdf():
    data = text_pdf(["Virtual Internal Medicine Clinic", "Prescription date 2026-11-20", "Tablet 5mg 1 3 5"])

    assert read_pdf_page_text(data, 0) is None


def test_read_pdf_page_text_returns_none_for_garbled_korean_pdf():
    # 글꼴에 한글이 없어 깨져 나오는 PDF(글꼴 매핑 없는 한글 PDF와 같은 증상)
    data = text_pdf(["가상내과의원 처방전", "가상정5mg 1정 3회 5일 식후30분"])

    assert read_pdf_page_text(data, 0) is None


def test_read_pdf_page_text_returns_none_for_image_only_pdf():
    # 사진을 PDF로 만든 것처럼 글자층이 없는 페이지
    assert read_pdf_page_text(pdf_bytes(1), 0) is None


def test_read_pdf_page_text_returns_none_for_rotated_page(monkeypatch):
    # 돌린 페이지는 줄 묶기가 틀어지므로 글자가 있어도 OCR로
    monkeypatch.setattr(pdf_text, "is_readable", lambda lines: True)

    assert read_pdf_page_text(text_pdf(["Virtual Clinic"], rotation=90), 0) is None


@pytest.mark.parametrize(
    "data, page_index",
    [
        pytest.param(b"%PDF-1.7 broken", 0, id="broken-bytes"),
        pytest.param(b"", 0, id="empty-bytes"),
        pytest.param(pdf_bytes(1), 3, id="page-out-of-range"),
    ],
)
def test_read_pdf_page_text_returns_none_instead_of_raising(data, page_index):
    assert read_pdf_page_text(data, page_index) is None


@pytest.mark.parametrize(
    "hidden_lines",
    [pytest.param(frozenset({0, 1}), id="all-hidden"), pytest.param(frozenset({1}), id="partly-hidden")],
)
def test_read_pdf_page_text_returns_none_for_hidden_text_layer(monkeypatch, hidden_lines):
    # 스캔본 위 숨은 OCR 글자는 확신도를 알 수 없어(1.0으로 믿으면 '확인 필요' 표시를 건너뜀) 우리 OCR로 다시 읽음
    monkeypatch.setattr(pdf_text, "is_readable", lambda lines: True)
    data = text_pdf(["Virtual Clinic", "Tablet 5mg 3"], hidden_lines=hidden_lines)

    assert read_pdf_page_text(data, 0) is None


def test_text_reading_and_upload_rendering_share_pdfium_lock():
    # pdfium은 스레드에 안전하지 않아서, 업로드 그리기(스레드 풀)와 글자 읽기(작업 스레드)가 한 잠금을 씀
    from app.services.pdf_text import PDFIUM_LOCK

    text_data, image_pdf = text_pdf(["Virtual Clinic"]), pdf_bytes(1)
    threads = [
        threading.Thread(target=read_pdf_page_text, args=(text_data, 0)),
        threading.Thread(target=prepare_pages, args=([UploadedFile("x.pdf", image_pdf)],)),
    ]
    with PDFIUM_LOCK:
        for t in threads:
            t.start()
        for t in threads:
            t.join(0.3)
        assert all(t.is_alive() for t in threads)  # 잠금을 쥔 동안 둘 다 기다림
    for t in threads:
        t.join(5)
    assert not any(t.is_alive() for t in threads)


def test_read_pdf_page_text_gives_up_when_pdfium_lock_is_busy(monkeypatch):
    # 큰 PDF 업로드가 잠금을 오래 쥐면 글자 읽기는 기다리지 않고 None(그 페이지는 OCR)
    monkeypatch.setattr(pdf_text, "is_readable", lambda lines: True)
    monkeypatch.setattr(pdf_text, "PDFIUM_LOCK_WAIT_SEC", 0.05)
    data = text_pdf(["Virtual Clinic"])

    with pdf_text.PDFIUM_LOCK:
        assert read_pdf_page_text(data, 0) is None
    assert read_pdf_page_text(data, 0) == [["Virtual", "Clinic"]]  # 잠금이 풀리면 다시 읽힘
