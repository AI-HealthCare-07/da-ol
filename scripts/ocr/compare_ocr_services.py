"""테스트 처방 13건으로 OCR 서비스를 칸별로 비교합니다 (#68). 담당: AI A 채민

비교 대상
  clova  : CLOVA OCR General (지금 쓰는 것, 운영진 제공 키)
  haiku  : Claude Haiku 5.5에 이미지를 넣어 글자만 옮겨 적게 함 (멘토님 1주차 권고: CLOVA vs 멀티모달)
  paddle : PaddleOCR 한국어 모델 (로컬·무료, 이미지가 밖으로 나가지 않음)

채점 방법 (OCR 단계만, Structurer·약 매칭 없음)
  정답은 docs/test-prescriptions/README.md의 raw_text(처방전에 인쇄된 그대로)에서 칸을 나눠 만듭니다.
  - 문서 칸: 병원명, 처방일 (처방일은 2026-11-20 / 2026년 11월 20일 모두 정답)
  - 약 칸: 약 이름(용량 포함), 1회 용량, 1일 횟수, 총 일수, 복용 조건
  OCR 글자를 모두 이어 붙이고 공백·가운뎃점을 지운 뒤, 약 이름이 나온 곳부터 다음 약 이름 전까지에서
  나머지 칸을 찾습니다. 서비스끼리 같은 규칙으로 채점하므로 공정하지만, "글자가 있느냐"만 보므로
  표의 어느 칸에 들어갔는지는 보지 않습니다.

실행 (저장소 루트에서, .env에 CLOVA_OCR_URL·CLOVA_OCR_SECRET·ANTHROPIC_API_KEY)
  uv run --group app python scripts/ocr/compare_ocr_services.py --engines clova haiku
  # paddle은 케이스마다 새 프로세스로(한 프로세스에서 13건을 돌리면 case11~13이 실패, run_paddle 주석)
  for n in $(seq 1 13); do uv run --group app --with paddleocr --with paddlepaddle \
      python scripts/ocr/compare_ocr_services.py --engines paddle --cases $n --out <위 실행과 같은 폴더>; done
  uv run --group app python scripts/ocr/compare_ocr_services.py --score-only --out <폴더>   # 다시 채점만

  --with로 받은 패키지는 임시 환경에만 설치돼서 uv.lock은 바뀌지 않아요.
  결과는 저장소 밖 ../daol_ocr_runs/compare_날짜시각/에 저장해요(엔진별 caseNN.json + summary.md).

개인정보: 테스트 처방은 모두 가상 데이터예요. 저장하는 줄은 mask_lines()를 거친 뒤의 글자예요.
**실제 처방전 사진으로는 돌리지 마세요.** 특히 haiku는 가리기 전 원본 이미지를 LLM에 보냅니다
(ARCHITECTURE D10에서 VLM을 고르지 않은 이유). 비교 실험이라서만 허용해요.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from itertools import accumulate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# ruff: noqa: E402
from app.services.scan_service import OcrLine, OcrWord, make_line, mask_lines

README = ROOT / "docs" / "test-prescriptions" / "README.md"
IMAGES = ROOT / "docs" / "test-prescriptions"
CASES = list(range(1, 14))

HAIKU_MODEL = "claude-haiku-5-5"
HAIKU_PRICE_PER_MTOK = (0.10, 0.50)  # 입력, 출력 (USD, 10만 토큰 이하 프롬프트 기준)
HAIKU_MAX_EDGE = 1568  # 긴 변이 이보다 크면 줄여서 보냄(case11 사진 2752px, 8MB → 요청 한도 안으로)
HAIKU_PROMPT = (
    "이 이미지는 처방전이나 약봉투입니다. 보이는 글자를 위에서 아래로, 같은 높이에 있는 글자는 한 줄로 "
    "왼쪽부터 그대로 옮겨 적어 주세요.\n"
    "- 보이는 글자만 적고, 고치거나 추측하거나 빠진 글자를 채우지 마세요.\n"
    "- 읽을 수 없는 글자는 □로 적으세요.\n"
    "- 설명·머리말·마크다운 없이 옮겨 적은 글자만 출력하세요."
)

CLOVA_PRICE_NOTE = "General 기본 1,000건 무료 후 건당 약 3원(운영진 제공 키)"  # 문서에 그대로 옮김


# ---------------------------------------------------------------------------
# 정답 만들기
# ---------------------------------------------------------------------------
@dataclass
class GoldDrug:
    name: str
    dose: str
    times: str | None  # "3회" / 필요시 약은 None
    days: str
    instruction: str


@dataclass
class GoldCase:
    hospital: str | None = None
    date: str | None = None  # YYYY-MM-DD
    drugs: list[GoldDrug] = field(default_factory=list)


def _drug_from_raw(raw_text: str, drug_name: str) -> GoldDrug:
    rest = raw_text[len(drug_name) :].split() if raw_text.startswith(drug_name) else raw_text.split()[1:]
    dose, times, days, *instr = rest
    return GoldDrug(drug_name, dose, None if times == "-" else times, days, " ".join(instr))


def load_gold(readme: Path = README) -> dict[int, GoldCase]:
    text = readme.read_text(encoding="utf-8")
    parts = re.split(r"\n## Case (\d+)", text)
    gold: dict[int, GoldCase] = {}
    for i in range(1, len(parts), 2):
        n, body = int(parts[i]), parts[i + 1]
        case = GoldCase()
        m = re.search(r"```json\n(.*?)```", body, re.S)
        if m:
            data = json.loads(m.group(1))
            case.hospital, case.date = data.get("hospital_name"), data.get("prescribed_date")
            case.drugs = [_drug_from_raw(d["raw_text"], d["drug_name"]) for d in data.get("drugs", [])]
        else:  # Case 13처럼 확정 Body가 없는 경우: 약 목록 요약 줄에서 읽음
            for row in re.findall(
                r"^\s+\d+\. `([^`]+)` \| 1회 용량: `([^`]+)` \| 1일 횟수: `([^`]+)` "
                r"\| 총 일수: `([^`]+)` \| (?:복용 조건|용법): `([^`]+)`",
                body,
                re.M,
            ):
                name, dose, times, days, instr = row
                case.drugs.append(GoldDrug(name, dose, None if times == "null" else times, days, instr))
        gold[n] = case
    return gold


# ---------------------------------------------------------------------------
# 채점
# ---------------------------------------------------------------------------
_DROP = re.compile(r"[\s·•∙・ㆍ]")
# 정답(확정 Body)은 정리된 값이라 인쇄된 글자와 다른 경우: 인쇄된 글자로 채점하고, 약 줄 대신 문서 전체에서 찾음.
# case11 약봉투는 복약안내 칸에 "식사 후 30분"이 약 표 아래 한 번만 인쇄돼 있음.
PRINTED_INSTRUCTION: dict[int, str] = {11: "식사 후 30분"}
FIELDS = ["병원명", "처방일", "약 이름", "1회 용량", "1일 횟수", "총 일수", "복용 조건"]


def norm(s: str) -> str:
    return _DROP.sub("", s).lower()


def _date_found(date: str, text: str) -> bool:
    y, m, d = date.split("-")
    return re.search(rf"{y}\D{{1,3}}0?{int(m)}\D{{1,3}}0?{int(d)}(?!\d)", text) is not None


def _line_no(line_ends: list[int], pos: int) -> int:
    return next((j for j, end in enumerate(line_ends) if end > pos), len(line_ends) - 1)


def _line_end(line_ends: list[int], pos: int) -> int:
    """pos가 있는 줄의 끝 위치(공백 지운 글자 기준)."""
    return line_ends[_line_no(line_ends, pos)]


def _next_line_end(line_ends: list[int], pos: int) -> int:
    """pos가 있는 줄의 다음 줄 끝 위치. 다음 줄이 없으면 그 줄 끝."""
    return line_ends[min(_line_no(line_ends, pos) + 1, len(line_ends) - 1)]


def score_case(gold: GoldCase, lines: list[str], printed_instruction: str | None = None) -> dict[str, list[bool]]:
    """칸 이름 → [맞음 여부...] (약 칸은 약 개수만큼)."""
    joined = norm(" ".join(lines))
    raw_joined = " ".join(lines)
    out: dict[str, list[bool]] = {f: [] for f in FIELDS}
    if gold.hospital:
        out["병원명"].append(norm(gold.hospital) in joined)
    if gold.date:
        out["처방일"].append(_date_found(gold.date, raw_joined))

    # 약 위치는 기본 이름(첫 단어, 예: 아모잘탄정)으로 찾고, 함량(5/50mg)은 그 약 구간 안에 있으면 맞음으로 봅니다.
    # 표 칸 안에서 함량이 다음 줄로 넘어가도(아모잘탄정 | 1정 ... / 5/50mg) 글자는 맞게 읽은 것이라서요.
    # 구간은 다음 약 이름 전까지이면서 줄 단위로도 자릅니다(아래). 문서 끝까지 보면 표 아래 다른 줄의
    # "1정 1회 30일"까지 맞음으로 셀 수 있어서예요(#161 리뷰).
    bases = [norm(d.name.split()[0]) for d in gold.drugs]
    starts = [joined.find(b) for b in bases]
    line_ends = list(accumulate(len(norm(line)) for line in lines))
    for i, d in enumerate(gold.drugs):
        start = starts[i]
        if start < 0:  # 이름을 못 찾으면 나머지 칸은 찾을 곳이 없어 틀림으로 셈
            out["약 이름"].append(False)
            for f, v in (
                ("1회 용량", d.dose),
                ("1일 횟수", d.times),
                ("총 일수", d.days),
                ("복용 조건", d.instruction),
            ):
                if v:
                    out[f].append(False)
            continue
        later = [s for s in starts[i + 1 :] if s > start]
        stop = min(later) if later else len(joined)
        begin = start + len(bases[i])
        # 1회 용량·1일 횟수·총 일수는 표의 같은 행이라 약 이름이 있는 줄에서만 찾고,
        # 칸 안에서 줄이 넘어갈 수 있는 함량·복용 조건만 다음 한 줄까지 봅니다.
        row = joined[begin : min(stop, _line_end(line_ends, start))]
        wide = joined[begin : min(stop, _next_line_end(line_ends, start))]
        out["약 이름"].append(all(norm(tok) in wide for tok in d.name.split()[1:]))
        out["1회 용량"].append(norm(d.dose) in row)
        if d.times:
            out["1일 횟수"].append(norm(d.times) in row)
        out["총 일수"].append(norm(d.days) in row)
        if printed_instruction:
            out["복용 조건"].append(norm(printed_instruction) in joined)
        elif d.instruction:
            out["복용 조건"].append(norm(d.instruction) in wide)
    return out


# ---------------------------------------------------------------------------
# 엔진
# ---------------------------------------------------------------------------
@dataclass
class EngineResult:
    lines: list[OcrLine]
    seconds: float
    cost_usd: float | None = None
    note: str = ""


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def lines_from_text(text: str) -> list[OcrLine]:
    """줄글(멀티모달 출력)을 OcrLine으로. 신뢰도가 없어 1.0으로 둡니다."""
    rows = [r.strip() for r in text.splitlines() if r.strip()]
    return [make_line(1, i, [OcrWord(w, 1.0) for w in r.split()]) for i, r in enumerate(rows)]


def group_boxes(items: list[tuple[str, float, float, float, float]]) -> list[OcrLine]:
    """(글자, 신뢰도, 가운데 x, 가운데 y, 높이) 상자를 같은 높이끼리 한 줄로 묶습니다."""
    rows: list[list[tuple[str, float, float, float, float]]] = []
    for it in sorted(items, key=lambda t: t[3]):
        if rows and abs(it[3] - rows[-1][-1][3]) <= 0.5 * max(it[4], rows[-1][-1][4]):
            rows[-1].append(it)
        else:
            rows.append([it])
    return [make_line(1, i, [OcrWord(t, c) for t, c, *_ in sorted(r, key=lambda t: t[2])]) for i, r in enumerate(rows)]


async def run_clova(image: bytes) -> EngineResult:
    import httpx

    from app.services.clova_ocr import ClovaOcrClient

    url, secret = os.environ["CLOVA_OCR_URL"], os.environ["CLOVA_OCR_SECRET"]
    async with httpx.AsyncClient(timeout=30) as http:
        client = ClovaOcrClient(url, secret, http_client=http)
        t0 = time.perf_counter()
        lines = await client.read_page(image)
        return EngineResult(lines, time.perf_counter() - t0)


def _haiku_image(image: bytes) -> tuple[str, str]:
    from PIL import Image

    img = Image.open(io.BytesIO(image))
    if max(img.size) <= HAIKU_MAX_EDGE and len(image) < 4_000_000:
        return "image/png", base64.standard_b64encode(image).decode()
    img = img.convert("RGB")
    img.thumbnail((HAIKU_MAX_EDGE, HAIKU_MAX_EDGE))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return "image/jpeg", base64.standard_b64encode(buf.getvalue()).decode()


_haiku_client = None


async def run_haiku(image: bytes) -> EngineResult:
    global _haiku_client
    import anthropic

    if _haiku_client is None:
        _haiku_client = anthropic.AsyncAnthropic()
    media_type, data = _haiku_image(image)
    t0 = time.perf_counter()
    resp = await _haiku_client.messages.create(
        model=HAIKU_MODEL,
        max_tokens=4096,
        output_config={"effort": "low"},
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}},
                    {"type": "text", "text": HAIKU_PROMPT},
                ],
            }
        ],
    )
    seconds = time.perf_counter() - t0
    if resp.stop_reason == "refusal":
        raise RuntimeError("Haiku가 답하지 않음(refusal)")
    text = "".join(b.text for b in resp.content if b.type == "text")
    u = resp.usage
    cost = (u.input_tokens * HAIKU_PRICE_PER_MTOK[0] + u.output_tokens * HAIKU_PRICE_PER_MTOK[1]) / 1_000_000
    note = f"입력 {u.input_tokens} / 출력 {u.output_tokens} 토큰" + (
        ", 이미지 축소" if media_type == "image/jpeg" else ""
    )
    return EngineResult(lines_from_text(text), seconds, cost, note)


_paddle = None


def _paddle_items(result) -> list[tuple[str, float, float, float, float]]:
    items = []
    for page in result or []:
        if isinstance(page, dict) or hasattr(page, "get"):  # PaddleOCR 3.x
            texts, scores = page.get("rec_texts", []), page.get("rec_scores", [])
            polys = page.get("rec_polys", page.get("dt_polys", []))
            for t, s, p in zip(texts, scores, polys, strict=False):
                ys, xs = [pt[1] for pt in p], [pt[0] for pt in p]
                items.append((t, float(s), sum(xs) / len(xs), sum(ys) / len(ys), max(ys) - min(ys)))
        else:  # PaddleOCR 2.x: [[box, (text, score)], ...]
            for box, (t, s) in page or []:
                ys, xs = [pt[1] for pt in box], [pt[0] for pt in box]
                items.append((t, float(s), sum(xs) / len(xs), sum(ys) / len(ys), max(ys) - min(ys)))
    return items


async def run_paddle(image: bytes) -> EngineResult:
    global _paddle
    import numpy as np
    from PIL import Image

    if _paddle is None:
        from paddleocr import PaddleOCR

        try:  # 3.x
            _paddle = PaddleOCR(
                lang="korean",
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                # 3.x CPU oneDNN 경로의 NotImplementedError(ConvertPirAttribute...) 회피. 이 옵션을 켠 채 측정했어요.
                # 13건을 한 프로세스에서 돌리면 case11~13이 같은 오류로 실패하고, 케이스마다 새 프로세스로 돌리면
                # case11(2752px 약봉투 사진)만 실패함(#161 리뷰). 그래서 paddle은 케이스마다 따로 실행(맨 위 설명)
                enable_mkldnn=False,
            )
        except TypeError:  # 2.x
            _paddle = PaddleOCR(lang="korean", show_log=False)
    arr = np.array(Image.open(io.BytesIO(image)).convert("RGB"))[:, :, ::-1]  # BGR
    t0 = time.perf_counter()
    result = await asyncio.to_thread(_paddle.predict if hasattr(_paddle, "predict") else _paddle.ocr, arr)
    return EngineResult(group_boxes(_paddle_items(result)), time.perf_counter() - t0, 0.0, "로컬 CPU")


ENGINES = {"clova": run_clova, "haiku": run_haiku, "paddle": run_paddle}


# ---------------------------------------------------------------------------
# 실행·요약
# ---------------------------------------------------------------------------
async def run_engine(name: str, out: Path, cases: list[int]) -> None:
    folder = out / name
    folder.mkdir(parents=True, exist_ok=True)
    fn = ENGINES[name]
    for n in cases:
        image = (IMAGES / f"case{n:02d}.png").read_bytes()
        try:
            r = await fn(image)
        except Exception as e:  # noqa: BLE001 (비교 스크립트: 한 건 실패해도 나머지는 계속)
            payload = {"case": n, "error": f"{type(e).__name__}: {e}"}
            print(f"  {name} case{n:02d}: ❌ {payload['error']}")
        else:
            masked = mask_lines(r.lines)
            payload = {
                "case": n,
                "seconds": round(r.seconds, 2),
                "cost_usd": r.cost_usd,
                "note": r.note,
                "lines": [x.text for x in masked],
                "min_confidence": [round(min((w.confidence for w in x.words), default=0.0), 3) for x in masked],
            }
            print(f"  {name} case{n:02d}: 줄 {len(masked)}개, {r.seconds:.1f}초")
        (folder / f"case{n:02d}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", "utf-8")
        await asyncio.sleep(0.3)


@dataclass
class EngineScore:
    totals: dict[str, list[bool]] = field(default_factory=lambda: {f: [] for f in FIELDS})
    per_case: dict[int, str] = field(default_factory=dict)
    meta: dict[str, float] = field(default_factory=lambda: {"sec": 0.0, "cost": 0.0, "n": 0, "err": 0})
    misses: list[str] = field(default_factory=list)


def collect_engine(folder: Path, gold: dict[int, GoldCase]) -> EngineScore:
    s = EngineScore()
    for n in sorted(gold):
        path = folder / f"case{n:02d}.json"
        if not path.exists():
            continue
        data = json.loads(path.read_text("utf-8"))
        if "error" in data:
            s.meta["err"] += 1
            s.per_case[n] = "❌"
            continue
        s.meta["n"] += 1
        s.meta["sec"] += data["seconds"]
        s.meta["cost"] += data.get("cost_usd") or 0.0
        sc = score_case(gold[n], data["lines"], PRINTED_INSTRUCTION.get(n))
        ok = all(all(v) for v in sc.values())
        s.per_case[n] = "✅" if ok else f"{sum(sum(v) for v in sc.values())}/{sum(len(v) for v in sc.values())}"
        for f, v in sc.items():
            s.totals[f] += v
            if not all(v):
                s.misses.append(f"case{n:02d} {f}")
    return s


def summarize(out: Path) -> str:
    gold = load_gold()
    engines = [e for e in ENGINES if (out / e).is_dir()]
    rows = [
        "# OCR 서비스 칸별 비교 (테스트 처방 13건, OCR 단계만)",
        "",
        f"- 채점: {datetime.now():%Y-%m-%d %H:%M}, 결과 폴더 `{out.name}`",
        "- 칸 찾기 규칙은 `scripts/ocr/compare_ocr_services.py` 맨 위 설명 참고",
        "",
        "## 칸별 정확도 (맞은 칸 / 전체 칸)",
        "",
        "| 칸 | " + " | ".join(engines) + " |",
        "| --- |" + " --- |" * len(engines),
    ]
    collected = {e: collect_engine(out / e, gold) for e in engines}
    totals = {e: c.totals for e, c in collected.items()}
    per_case = {e: c.per_case for e, c in collected.items()}
    meta = {e: c.meta for e, c in collected.items()}
    misses = {e: c.misses for e, c in collected.items()}
    for f in FIELDS:
        cells = []
        for e in engines:
            v = totals[e][f]
            cells.append(f"{sum(v)}/{len(v)} ({sum(v) / len(v):.0%})" if v else "-")
        rows.append(f"| {f} | " + " | ".join(cells) + " |")
    all_cells = []
    for e in engines:
        v = [x for f in FIELDS for x in totals[e][f]]
        all_cells.append(f"**{sum(v)}/{len(v)} ({sum(v) / len(v):.1%})**" if v else "-")
    rows.append("| **전체** | " + " | ".join(all_cells) + " |")

    rows += [
        "",
        "## 케이스별 (✅ = 모든 칸 맞음)",
        "",
        "| 케이스 | " + " | ".join(engines) + " |",
        "| --- |" + " --- |" * len(engines),
    ]
    for n in sorted(gold):
        rows.append(f"| case{n:02d} | " + " | ".join(per_case[e].get(n, "-") for e in engines) + " |")

    rows += ["", "## 속도·비용", "", "| 엔진 | 성공 | 평균 시간(초) | 13건 비용 |", "| --- | --- | --- | --- |"]
    for e in engines:
        m = meta[e]
        avg = m["sec"] / m["n"] if m["n"] else 0
        cost = CLOVA_PRICE_NOTE if e == "clova" else f"${m['cost']:.4f}"
        rows.append(f"| {e} | {int(m['n'])}/{int(m['n'] + m['err'])} | {avg:.2f} | {cost} |")

    rows += ["", "## 틀린 칸", ""]
    for e in engines:
        if not meta[e]["n"]:
            rows.append(f"- **{e}**: 실행 실패(케이스 json의 error 참고)")
            continue
        rows.append(f"- **{e}**: " + (", ".join(misses[e]) or "없음"))
    text = "\n".join(rows) + "\n"
    (out / "summary.md").write_text(text, encoding="utf-8")
    return text


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engines", nargs="*", default=[], choices=list(ENGINES))
    parser.add_argument("--cases", type=int, nargs="*", default=CASES)
    parser.add_argument("--out", type=Path, default=None, help="결과 폴더(기본: ../daol_ocr_runs/compare_날짜시각)")
    parser.add_argument("--score-only", action="store_true", help="실행 없이 폴더의 결과만 다시 채점")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    out = args.out or ROOT.parent / "daol_ocr_runs" / f"compare_{datetime.now():%Y%m%d_%H%M}"
    out.mkdir(parents=True, exist_ok=True)
    print(f"결과 폴더: {out}")
    if not args.score_only:
        for e in args.engines:
            await run_engine(e, out, args.cases)
    print(summarize(out))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
