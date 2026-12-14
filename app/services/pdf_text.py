"""
전자 PDF 바로 읽기 (REQ-OCR-002 2차) — 담당: AI A 채민
설계: docs/superpowers/specs/2026-12-14-ocr-002-text-pdf-design.md

글자가 들어 있는 PDF 페이지는 CLOVA OCR 없이 PDF 글자를 줄·단어로 묶어 돌려줍니다.
scan_service를 가져오지 않습니다(순환 방지). OcrLine은 scan_service가 만듭니다.
"""

from __future__ import annotations

import threading
import unicodedata
from typing import NamedTuple

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

# pdfium(PDF 라이브러리)은 스레드에 안전하지 않습니다. 업로드 그리기(scan_upload.prepare_pages, 스레드 풀)와
# 글자 읽기(read_pdf_page_text, 작업 스레드)가 한 프로세스 안에서 겹치지 않게 같은 잠금을 씁니다.
PDFIUM_LOCK = threading.Lock()
# 글자 읽기가 잠금을 기다리는 최대 시간(초). 큰 PDF 업로드가 그리는 중이면 기다리지 않고 그 페이지는 OCR로.
# 작업 쪽 시간 제한(scan_service.PDF_TEXT_TIMEOUT_SEC = 10)보다 짧아야, 시간 초과로 버려진 스레드가 잠금을 늦게 잡지 않음
PDFIUM_LOCK_WAIT_SEC = 5

# 세로 중심 차이가 두 글자 중 큰 높이의 이 비율 이하면 같은 줄
SAME_LINE_RATIO = 0.5
# 앞 글자와 가로 간격이 글자 높이의 이 비율보다 넓으면 단어 경계
WORD_GAP_RATIO = 0.5

# 바로 읽기 기준(is_readable). 하나라도 못 넘으면 그 페이지는 OCR로 읽습니다.
MIN_TEXT_CHARS = 20  # 공백 뺀 글자 수
MIN_HANGUL_SHARE = 0.3  # 숫자·공백 뺀 글자 중 한글 음절 비율
MAX_BROKEN_SHARE = 0.05  # 공백 뺀 글자 중 깨진 글자 비율(이 값 이상이면 불가)
MAX_SINGLE_SYLLABLE_WORD_SHARE = 0.5  # 한글 단어 중 한 글자짜리 비율(자간 벌린 PDF, 이 값 이상이면 불가)


class Char(NamedTuple):
    """PDF 글자 하나와 상자. PDF 좌표라 y는 위로 갈수록 큽니다."""

    text: str
    left: float
    bottom: float
    right: float
    top: float

    @property
    def cy(self) -> float:
        return (self.bottom + self.top) / 2

    @property
    def height(self) -> float:
        return self.top - self.bottom


# 여러 줄표를 ASCII '-'로. 가리기 규칙(주민번호·연락처)은 ASCII '-'만 보기 때문(NFR-004)
_DASHES = str.maketrans(dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d", "-"))


def normalize_word(word: str) -> str:
    """PDF 글자를 OCR 글자와 같은 모양으로: 전각 숫자·기호는 NFKC로, 나뉜 한글 자모는 합치고, 줄표는 '-'.

    글자 하나씩이 아니라 단어 단위로 해야 자모(ᄒ ᅩ ᆼ)가 합쳐집니다.
    """
    return unicodedata.normalize("NFKC", word).translate(_DASHES)


def _is_hangul(ch: str) -> bool:
    return "가" <= ch <= "힣"


# Latin-1 보충 영역이지만 처방전에 흔한 기호(· × ° ±). 깨진 글자로 세지 않음
_COMMON_LATIN1 = frozenset("\u00b7\u00d7\u00b0\u00b1")


def _is_broken(ch: str) -> bool:
    """글꼴 매핑이 없는 PDF에서 흔히 나오는 깨진 글자: 대체 문자, Latin-1 보충(흔한 기호 빼고), 사용자 정의 영역, 제어 문자."""
    code = ord(ch)
    if ch in _COMMON_LATIN1:
        return False
    return code == 0xFFFD or 0x80 <= code <= 0xFF or 0xE000 <= code <= 0xF8FF or code < 0x20 or code == 0x7F


def is_readable(lines: list[list[str]]) -> bool:
    """PDF에서 뽑은 글자를 믿고 쓸 만한지 판단합니다. 애매하면 False(그 페이지는 OCR)."""
    words = [w for line in lines for w in line]
    chars = [ch for w in words for ch in w if not ch.isspace()]
    if len(chars) < MIN_TEXT_CHARS:
        return False
    if sum(_is_broken(ch) for ch in chars) / len(chars) >= MAX_BROKEN_SHARE:
        return False
    letters = [ch for ch in chars if not ch.isdigit()]
    if not letters or sum(_is_hangul(ch) for ch in letters) / len(letters) < MIN_HANGUL_SHARE:
        return False
    hangul_words = [w for w in words if any(_is_hangul(ch) for ch in w)]
    single = sum(len(w) == 1 for w in hangul_words)
    return single / len(hangul_words) < MAX_SINGLE_SYLLABLE_WORD_SHARE


def _is_break(c: Char) -> bool:
    """공백·줄바꿈 글자, 크기 0 상자는 단어 경계로만 씁니다."""
    return not c.text or c.text.isspace() or c.right <= c.left or c.top <= c.bottom


def group_lines(chars: list[Char]) -> list[list[str]]:
    """세로 중심이 가까운 글자를 한 줄로, 줄 안은 왼쪽부터 놓고 단어로 나눕니다. 줄은 위(y 큰 쪽)부터.

    단어 경계: 원래 순서에서 바로 앞이 공백·줄바꿈이었던 글자, 또는 앞 글자와 가로 간격이 글자 높이의
    WORD_GAP_RATIO보다 넓은 글자(표의 칸 사이).
    """
    # (글자, 원래 순서에서 앞에 경계가 있었는지)
    marked: list[tuple[Char, bool]] = []
    pending_break = False
    for c in chars:
        if _is_break(c):
            pending_break = True
            continue
        marked.append((c, pending_break))
        pending_break = False

    lines: list[list[tuple[Char, bool]]] = []
    for item in sorted(marked, key=lambda m: -m[0].cy):
        c = item[0]
        if lines:
            ref = lines[-1][0][0]
            if abs(c.cy - ref.cy) <= max(c.height, ref.height) * SAME_LINE_RATIO:
                lines[-1].append(item)
                continue
        lines.append([item])

    result: list[list[str]] = []
    for line in lines:
        line.sort(key=lambda m: m[0].left)
        words: list[str] = []
        prev: Char | None = None
        for c, break_before in line:
            gap_break = prev is not None and c.left - prev.right > max(c.height, prev.height) * WORD_GAP_RATIO
            if prev is None or break_before or gap_break:
                words.append(c.text)
            else:
                words[-1] += c.text
            prev = c
        result.append([normalize_word(w) for w in words])
    return result


class HiddenTextError(Exception):
    """화면에 안 보이는 글자(렌더 모드 3)가 있는 페이지. 스캔본 위에 얹은 OCR 글자층이라 믿지 않습니다."""


def _page_chars(page: pdfium.PdfPage) -> list[Char]:
    """페이지 글자를 원래 순서대로. pdfium이 만들어 넣은 글자(공백·줄바꿈)는 경계용 빈 글자로 둡니다.

    글자는 FPDFText_GetUnicode로 하나씩 읽습니다(get_text_range(i, 1)은 글자 번호와 어긋날 수 있음).
    숨은 글자가 하나라도 있으면 HiddenTextError(부른 쪽에서 None으로 바꿈).
    """
    textpage = page.get_textpage()
    try:
        chars: list[Char] = []
        for i in range(textpage.count_chars()):
            if pdfium_c.FPDFText_IsGenerated(textpage.raw, i) == 1:
                chars.append(Char("", 0, 0, 0, 0))
                continue
            obj = pdfium_c.FPDFText_GetTextObject(textpage.raw, i)
            if obj and pdfium_c.FPDFTextObj_GetTextRenderMode(obj) == pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE:
                raise HiddenTextError
            code = pdfium_c.FPDFText_GetUnicode(textpage.raw, i)
            if 0xD800 <= code <= 0xDFFF:  # 짝 없는 서로게이트는 DB에 저장할 수 없어 경계로만
                chars.append(Char("", 0, 0, 0, 0))
                continue
            text = chr(code)  # 정규화는 단어를 만든 뒤(normalize_word)
            # loose=True: 글꼴 높이 기준 상자. 꼭 맞는 상자는 '_'·','처럼 기준선 아래 글자가 다른 줄로 떨어질 수 있음
            left, bottom, right, top = textpage.get_charbox(i, loose=True)
            chars.append(Char(text, left, bottom, right, top))
        return chars
    finally:
        textpage.close()


def read_pdf_page_text(pdf: bytes, page_index: int) -> list[list[str]] | None:
    """PDF 한 쪽의 글자를 줄·단어로 돌려줍니다. 바로 읽기 기준을 못 넘으면 None(그 페이지는 OCR).

    page_index는 0부터(document_pages.source_page_no - 1).
    돌린 페이지(줄 묶기가 틀어짐), 숨은 글자층이 있는 페이지, 읽다가 난 모든 오류도 None입니다. 오류 내용에 글자가 섞일 수 있어
    로그를 남기지 않습니다(NFR-004). 그 페이지는 OCR이 다시 읽으므로 작업 전체가 실패하지 않습니다.
    """
    if not PDFIUM_LOCK.acquire(timeout=PDFIUM_LOCK_WAIT_SEC):
        return None
    try:
        doc = pdfium.PdfDocument(pdf)
        try:
            page = doc[page_index]
            try:
                if page.get_rotation() != 0:
                    return None
                lines = group_lines(_page_chars(page))
            finally:
                page.close()
        finally:
            doc.close()
    except Exception:  # 오류 종류와 상관없이 OCR로 넘김
        return None
    finally:
        PDFIUM_LOCK.release()
    return lines if is_readable(lines) else None
