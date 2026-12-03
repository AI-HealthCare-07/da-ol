"""POST /scans를 파일마다 한 건씩 동시에 보내고, 읽기가 끝날 때까지 기다립니다 (#66).

실제 CLOVA OCR·Claude를 부릅니다. 테스트 처방(가상 데이터)만 쓰고, 실제 처방전으로는 돌리지 마세요.
시드 회원은 하루 20건까지 올릴 수 있습니다.

실행 (저장소 루트에서)
  uv run python scripts/memory/load_scans.py <out_dir> <구간 이름> <토큰 파일> <파일1> [파일2 ...]
  토큰 파일: scripts/issue_dev_token.py로 받은 액세스 토큰 한 줄

결과: 구간 이름·시작·끝 시각과 건별 결과를 <out_dir>/phases.csv에 덧붙입니다.
"""

import asyncio
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

BASE = "http://localhost:8000/api/v1"
MIME = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


async def one(client: httpx.AsyncClient, headers: dict[str, str], path: Path) -> str:
    t0 = time.perf_counter()
    r = await client.post(
        f"{BASE}/scans",
        headers=headers,
        files={"files": (path.name, path.read_bytes(), MIME.get(path.suffix, "image/png"))},
        data={"doc_type": "prescription"},
    )
    if r.status_code != 202:
        return f"{path.name}: upload {r.status_code}"
    upload_sec = time.perf_counter() - t0
    scan_id = r.json()["scan_id"]
    while True:
        await asyncio.sleep(1)
        s = (await client.get(f"{BASE}/scans/{scan_id}", headers=headers)).json()
        if s.get("status") != "uploaded":
            break
    total = time.perf_counter() - t0
    return f"{path.name}: scan {scan_id} {s.get('status')} upload={upload_sec:.1f}s total={total:.1f}s"


async def main() -> None:
    out, label, token_file = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    files = [Path(p) for p in sys.argv[4:]]
    headers = {"Authorization": f"Bearer {token_file.read_text().strip()}"}
    start = datetime.now().strftime("%H:%M:%S")
    async with httpx.AsyncClient(timeout=120) as client:
        results = await asyncio.gather(*(one(client, headers, f) for f in files))
    end = datetime.now().strftime("%H:%M:%S")
    out.mkdir(parents=True, exist_ok=True)
    with (out / "phases.csv").open("a", encoding="utf-8") as f:
        f.write(f"{label},{start},{end}\n")
        f.writelines(f"  {line}\n" for line in results)
    print(label, start, end, *results, sep="\n")


if __name__ == "__main__":
    asyncio.run(main())
