"""`POST /prescriptions`를 여러 건 동시에 요청하고, 복약 가이드 생성이 완료될 때까지 대기합니다(#162).

처방 1건당 실제 Claude를 1회 호출하며, 약 정보는 로컬 DB에서 이름으로 조회해 반영합니다(`GET /drugs`).
시드 회원 계정으로만 실행하고, 측정 완료 후 생성된 처방 데이터는 정리해도 무방합니다.

실행 (저장소 루트 기준):
  uv run python scripts/memory/load_prescriptions.py <out_dir> <구간 이름> <토큰 파일> <동시 건수>
  토큰 파일: `scripts/issue_dev_token.py`로 발급한 액세스 토큰 한 줄

결과: 구간 이름, 시작·끝 시각, 건별 결과를 `<out_dir>/phases.csv`에 추가 기록합니다(`load_scans.py`와 동일한 파일).
"""

import asyncio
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
TIMEOUT_SEC = 60  # 가이드는 30초 안에 끝나야 해서(7-1), 두 배를 기다려도 안 끝나면 멈춤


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
    t0 = time.perf_counter()
    r = await client.post(f"{BASE}/prescriptions", headers=headers, json=body)
    if r.status_code != 201:
        return f"{no}: create {r.status_code}"
    prescription_id = r.json()["prescription_id"]
    status = "generating"
    while status in IN_PROGRESS and time.perf_counter() - t0 < TIMEOUT_SEC:
        await asyncio.sleep(1)
        detail = (await client.get(f"{BASE}/prescriptions/{prescription_id}", headers=headers)).json()
        status = detail["guide"]["medication_status"]
    total = time.perf_counter() - t0
    return f"{no}: prescription {prescription_id} medication={status} total={total:.1f}s"


async def main() -> None:
    out, label, token_file, count = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), int(sys.argv[4])
    headers = {"Authorization": f"Bearer {token_file.read_text().strip()}"}
    async with httpx.AsyncClient(timeout=120) as client:
        drugs = [drug_body(await find_drug(client, headers, q)) for q in DRUG_QUERIES]
        body = {"drugs": drugs}
        start = datetime.now().strftime("%H:%M:%S")
        results = await asyncio.gather(*(one(client, headers, body, no) for no in range(1, count + 1)))
        end = datetime.now().strftime("%H:%M:%S")
    out.mkdir(parents=True, exist_ok=True)
    with (out / "phases.csv").open("a", encoding="utf-8") as f:
        f.write(f"{label},{start},{end}\n")
        f.writelines(f"  {line}\n" for line in results)
    print(label, start, end, *results, sep="\n")


if __name__ == "__main__":
    asyncio.run(main())
