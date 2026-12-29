"""생활습관 근거 자료(공공누리 제1유형)를 수집해 `rag_documents`·`rag_chunks` 단일 행 구조로 저장합니다.

- 자료 목록: `scripts/rag/rag_sources.csv`(`11/27` 정책브리핑 공공누리 제 1유형 전수 조사 결과). `A`등급만 사용(`12/10` 결정, `REQ-GUIDE-003` 비고).
    - `A`: 정부 부처·청 발표 2020년 이후 자료, `B`: 2019년 이전 자료 또는 정책 브리핑 기자 해설 기사, `약`: 약 설명 자료(약 질문은 `drugs` 사용)
- 담당자 연락처 행과 보도자료 헤더(배포일·담당과)는 제외합니다.
- 문단을 연결해 조각(`chunk`) 하나를 약 `500`자 단위로 구성합니다. `[ … ]`·`붙임` 행은 해당 조각 `section` 값으로 구성합니다(`.`·`!`·`?`로 끝나는 문장은 본문).
- DB·API 키 없이 실행됩니다. 출력은 JSON Lines(1행 = 1문서) 형식입니다.

실행 (저장소 경로 기준, 경로는 로컬 환경 기준. macOS·Windows 모두 `/` 사용):
  uv run python -m scripts.rag.build_rag_rows --out ../data/processed/rag_rows_20261210.jsonl
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import time
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import httpx

SOURCES_FILE = Path(__file__).with_name("rag_sources.csv")
BASE_URL = "https://www.korea.kr"
HEADERS = {"User-Agent": "Mozilla/5.0 (da-ol rag loader)"}
REQUEST_GAP_SEC = 0.3  # 정책브리핑 서버 부담 완화용 요청 간격

CHUNK_SIZE = 500  # 조각 목표 길이(글자)
CHUNK_MAX = 800  # 문단 하나가 이보다 길면 문장 단위로 나눔

PHONE = re.compile(r"(?<!\d)0\d{1,3}\s?[-)]\s?\d{3,4}\s?-\s?\d{4}")  # 지역번호(0으로 시작) 전화번호
SECTION_LINE = re.compile(r"^(\[.+\]|<.+>|【.+】|붙\s?임\s*\d*.*)$")
BODY_START = re.compile(r"^[□○]")
SKIP_LINE = re.compile(r"^[=\-_─━·.\s]+$")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
CONTACT_START = re.compile(r"^담당 ?부서$")  # 보도자료 끝 담당 부서·책임자·담당자 표 시작


class ParagraphParser(HTMLParser):
    """`<p>` 태그 본문 문자열만 추출합니다. `style`·`script` 내부 텍스트는 제외합니다."""

    def __init__(self) -> None:
        super().__init__()
        self.paragraphs: list[str] = []
        self._current: list[str] | None = None
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("style", "script"):
            self._skip += 1
        elif tag == "p":
            self._current = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script"):
            self._skip -= 1
        elif tag == "p" and self._current is not None:
            text = re.sub(r"\s+", " ", html.unescape("".join(self._current))).strip()
            if text:
                self.paragraphs.append(text)
            self._current = None

    def handle_data(self, data: str) -> None:
        if self._skip == 0 and self._current is not None:
            self._current.append(data)


def paragraphs_of(page_html: str) -> list[str]:
    parser = ParagraphParser()
    parser.feed(page_html)
    return parser.paragraphs


def clean_paragraphs(paragraphs: list[str]) -> list[str]:
    """보도자료 헤더(첫 `□`·`○` 문단 이전), 담당 부서 표, 연락처·구분선 행을 제외합니다. 헤더가 없는 정책뉴스는 원문 그대로 유지합니다."""
    start = next((i for i, p in enumerate(paragraphs) if BODY_START.match(p)), 0)
    kept: list[str] = []
    in_contact = False  # '담당 부서' 표 안 (다음 제목·본문 문단 전까지, 표 안 `<총괄>`·`<협조>` 줄 제외)
    for p in paragraphs[start:]:
        if CONTACT_START.match(p):
            in_contact = True
            continue
        if in_contact and not p.startswith("<") and (SECTION_LINE.match(p) or BODY_START.match(p)):
            in_contact = False
        if in_contact or PHONE.search(p) or SKIP_LINE.match(p):
            continue
        kept.append(p)
    return kept


def split_long(paragraph: str) -> list[str]:
    """CHUNK_MAX보다 긴 문단을 문장 경계에서 나눕니다."""
    if len(paragraph) <= CHUNK_MAX:
        return [paragraph]
    parts: list[str] = []
    current = ""
    for sentence in SENTENCE_END.split(paragraph):
        if current and len(current) + len(sentence) + 1 > CHUNK_SIZE:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current)
    return parts


def make_chunks(paragraphs: list[str]) -> list[dict]:
    """문단을 연결해 약 `CHUNK_SIZE` 글자 단위의 조각으로 구성합니다. `section` 변경 시 새 조각으로 시작합니다."""
    chunks: list[dict] = []
    section: str | None = None
    lines: list[str] = []

    def flush() -> None:
        if lines:
            chunks.append({"chunk_no": len(chunks) + 1, "section": section, "content": "\n".join(lines)})
            lines.clear()

    for paragraph in paragraphs:
        # `.`·`!`·`?`로 끝나는 행은 `붙임`으로 시작해도 본문(`붙임 자료와 같이 …습니다.` 본문 누락 방지, #262 리뷰)
        if SECTION_LINE.match(paragraph) and not paragraph.endswith((".", "!", "?")):
            flush()
            section = paragraph[:200]
            continue
        for part in split_long(paragraph):
            if lines and sum(len(line) for line in lines) + len(part) > CHUNK_SIZE:
                flush()
            lines.append(part)
    flush()
    return chunks


def fetch(client: httpx.Client, url: str) -> str:
    time.sleep(REQUEST_GAP_SEC)
    response = client.get(url)
    response.raise_for_status()
    return response.text


def fetch_press_release(client: httpx.Client, page_html: str) -> list[str]:
    """보도자료 문서 뷰어의 쪽(`{파일}.files/{번호}.html`)을 차례로 받아 문단을 모읍니다."""
    found = re.search(r"rs=(/docViewer/result/[^\"&]+)", page_html)
    if found is None:
        return []
    result_path = found.group(1)
    base = f"{BASE_URL}{result_path}/{result_path.rsplit('/', 1)[1]}"
    page_count = int(re.search(r"<filespage_cnt>(\d+)", fetch(client, f"{base}.xml")).group(1))
    paragraphs: list[str] = []
    for page_no in range(page_count):
        paragraphs += paragraphs_of(fetch(client, f"{base}.files/{page_no}.html"))
    return paragraphs


def fetch_policy_news(page_html: str) -> list[str]:
    """정책뉴스 쪽의 본문(`view_cont`) 문단을 씁니다."""
    start = page_html.find('class="view_cont"')
    end = page_html.find('class="article_footer"', start)
    return paragraphs_of(page_html[start:end]) if start >= 0 else []


def to_document(source: dict, paragraphs: list[str]) -> dict:
    """자료 목록 한 줄과 본문 문단으로 rag_documents 한 줄(조각 포함)을 만듭니다."""
    return {
        "source_type": "guideline",
        "title": source["제목"][:300],
        "publisher": source["기관"][:100] or None,
        "published_at": date(*map(int, source["발표일"].split("."))).isoformat(),
        "source_url": source["링크"],
        "chunks": make_chunks(clean_paragraphs(paragraphs)),
    }


def read_sources(path: Path, grade: str) -> list[dict]:
    with path.open(encoding="utf-8-sig") as f:
        return [row for row in csv.DictReader(f) if row["등급"] == grade]


def build(sources: list[dict], out: Path) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    saved = skipped = chunk_count = 0
    with (
        httpx.Client(headers=HEADERS, timeout=20.0, follow_redirects=True) as client,
        out.open("w", encoding="utf-8") as f,
    ):
        for source in sources:
            url = source["링크"]
            if not url.startswith(BASE_URL):
                print(f"건너뜀(정책브리핑 아님): {url}")
                skipped += 1
                continue
            page_html = fetch(client, url)
            if "pressReleaseView" in url:
                paragraphs = fetch_press_release(client, page_html)
            else:
                paragraphs = fetch_policy_news(page_html)
            document = to_document(source, paragraphs)
            if not document["chunks"]:
                print(f"건너뜀(본문 없음): {url}")
                skipped += 1
                continue
            f.write(json.dumps(document, ensure_ascii=False) + "\n")
            saved += 1
            chunk_count += len(document["chunks"])
            print(f"{saved}. {document['title'][:40]} — 조각 {len(document['chunks'])}개")
    print(f"완료: 문서 {saved}개, 조각 {chunk_count}개, 건너뜀 {skipped}개 → {out}")
    return 0 if saved else 1


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True, type=Path, help="저장할 JSON Lines 파일 경로(본인 컴퓨터 경로)")
    p.add_argument("--sources", type=Path, default=SOURCES_FILE, help="자료 목록 CSV")
    p.add_argument("--grade", default="A", help="쓸 등급 (기본 A)")
    args = p.parse_args()
    return build(read_sources(args.sources, args.grade), args.out.expanduser())


if __name__ == "__main__":
    sys.exit(main())
