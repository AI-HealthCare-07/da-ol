"""`POST /prescriptions`를 여러 건 동시에 요청하고, 복약·생활습관 가이드가 모두 끝날 때까지 대기합니다(#162).

처방 1건당 가이드 2개(복약·생활습관)를 워커가 만들며 실제 Claude를 부릅니다. 약 정보는 로컬 DB에서 이름으로 조회해 반영합니다(`GET /drugs`).
복약 가이드 캐시(NFR-013)는 약 순서가 같으면 Claude를 부르지 않으므로, 처방마다 약 순서를 바꿔 넣습니다(3-7).
시드 회원 계정으로만 실행하고, 측정 완료 후 생성된 처방 데이터는 정리해도 무방합니다.

실행 (저장소 루트 기준):
  uv run python scripts/memory/load_prescriptions.py <out_dir> <구간 이름> <토큰 파일> <동시 건수>
  토큰 파일: `scripts/issue_dev_token.py`로 발급한 액세스 토큰 한 줄

결과: 구간 이름, 시작·끝 시각, 건별 결과를 `<out_dir>/phases.csv`에 추가 기록합니다(`load_scans.py`와 동일한 파일).
"""

import asyncio
import itertools
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

BASE = "http://localhost:8000/api/v1"
# 처방 1건에 넣는 약 5개. 허가정보 원문이 긴 만성질환 약이라 가이드 1건 중 가장 무거운 경우
DRUG_QUERIES = ["노바스크정5", "리피토정10", "다이아벡스정500", "자누비아정100", "플라빅스정75"]
IN_PROGRESS = {"generating", "verifying"}  # 아직 만드는 중인 상태 (7-1)
TIMEOUT_SEC = 600  # 가이드는 큐에서 꺼낸 뒤 5분 제한(7-1, #328). 큐 대기까지 넉넉히 기다려도 안 끝나면 멈춤


async def find_drug(client: httpx.AsyncClient, headers: dict[str, str], query: str) -> dict[str, Any]:
    r = await client.get(f"{BASE}/drugs", headers=headers, params={"q": query, "limit": 1})
    r.raise_for_status()
    items = r.json()["items"]
    if not items:
        raise SystemExit(f"로컬 DB에서 약을 찾지 못했어요: {query}")
    return items[0]


def drug_body(item: dict[str, Any]) -> dict[str, Any]:
    """직접 입력한 약 1건에 대한 복약 가이드 생성 테스트(명세 4장 `POST /prescriptions`). 1일 1회 아침 식후 30분, 7일 복용 기준."""
    return {
        "drug_id": item["drug_id"],
        "drug_name": item["item_name"],
        "dose_per_time": {"min": 1, "max": 1, "unit": "정", "parsed": True},
        "times_per_day": 1,
        "total_days": 7,
        "dosage": {
            "parsed_by": "user",
            "doses": [{"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30}],
            "cycle": {"type": "daily", "start_date": date.today().isoformat()},
        },
    }


async def one(client: httpx.AsyncClient, headers: dict[str, str], body: dict[str, Any], no: int) -> str:
    """처방 1건을 넣고 두 가이드가 끝날 때까지 기다립니다. 끝난 시간은 처방을 넣은 때부터 셉니다(큐 대기 포함)."""
    t0 = time.perf_counter()
    r = await client.post(f"{BASE}/prescriptions", headers=headers, json=body)
    if r.status_code != 201:
        return f"{no}: create {r.status_code}"
    prescription_id = r.json()["prescription_id"]
    done: dict[str, float] = {}  # 가이드 종류 → 끝난 시각(초)
    statuses = {"medication": "generating", "lifestyle": "generating"}
    while time.perf_counter() - t0 < TIMEOUT_SEC:
        await asyncio.sleep(1)
        # 화면(D-2)이 부르는 7-1 API. 5분 지난 가이드를 DB에서도 failed로 바꿔서, 워커가 꺼내도 건너뜀.
        # GET /prescriptions/{id}는 보여 주는 값만 바꾸고 DB는 generating으로 둬서 워커가 그대로 만듦(#282 리뷰)
        guides = (await client.get(f"{BASE}/prescriptions/{prescription_id}/guides", headers=headers)).json()
        for kind in statuses:
            if kind in done:  # 끝난 뒤의 값으로 덮어쓰지 않음
                continue
            statuses[kind] = (guides.get(kind) or {}).get("status") or "none"
            if statuses[kind] not in IN_PROGRESS:
                done[kind] = time.perf_counter() - t0
        if len(done) == len(statuses):
            break
    parts = " ".join(
        f"{k}={statuses[k]}({done[k]:.1f}s)" if k in done else f"{k}={statuses[k]}(멈춤)" for k in statuses
    )
    return f"{no}: prescription {prescription_id} {parts}"


async def main() -> None:
    out, label, token_file, count = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), int(sys.argv[4])
    headers = {"Authorization": f"Bearer {token_file.read_text().strip()}"}
    async with httpx.AsyncClient(timeout=120) as client:
        drugs = [drug_body(await find_drug(client, headers, q)) for q in DRUG_QUERIES]
        # 약 순서 120가지 중 시작 위치. DAOL_OFFSET이 있으면 그 값, 없으면 시각으로 정함. 시각으로 정하면
        # 120초 간격 구간끼리 순서가 겹쳐 캐시에 걸려서(3-9 1차) 구간마다 DAOL_OFFSET을 겹치지 않게 줌.
        # 잰 뒤 워커 로그의 캐시 사용(guide cache hit)이 0건인지 확인(memory_measurement.md 7장)
        orders = list(itertools.permutations(drugs))
        offset = int(os.environ.get("DAOL_OFFSET") or time.time()) % len(orders)
        bodies = [{"drugs": list(orders[(offset + no) % len(orders)])} for no in range(count)]
        start = datetime.now().strftime("%H:%M:%S")
        results = await asyncio.gather(*(one(client, headers, body, no) for no, body in enumerate(bodies, start=1)))
        end = datetime.now().strftime("%H:%M:%S")
    out.mkdir(parents=True, exist_ok=True)
    with (out / "phases.csv").open("a", encoding="utf-8") as f:
        f.write(f"{label},{start},{end}\n")
        f.writelines(f"  {line}\n" for line in results)
    print(label, start, end, *results, sep="\n")


if __name__ == "__main__":
    asyncio.run(main())
