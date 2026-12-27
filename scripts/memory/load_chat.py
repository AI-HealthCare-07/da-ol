"""챗봇 질문(`POST /chat/sessions/{id}/messages`)을 N건 동시에 보내고 답변(SSE)이 끝날 때까지 기다립니다.

실제 Claude·임베딩을 부릅니다. 5주차 멘토링의 '챗봇 100명 동시 호출' 측정용입니다(docs/memory_measurement.md 6장).

- 409(`ANSWER_IN_PROGRESS`)는 같은 대화방에서만 나서, 질문마다 대화방을 새로 만든 뒤 한꺼번에 보냅니다.
- 하루 질문 한도가 회원당 50회(`chat_quota.py`)라서 토큰 하나에 50건을 넘기지 않습니다. 데모 회원은 받지 않습니다.
- 토큰은 환경변수로만 받고, 화면·파일에 쓰지 않습니다.

실행 (저장소 루트에서)
  read -s DAOL_TOKEN_1 && export DAOL_TOKEN_1      # 토큰을 붙여 넣고 Enter (화면에 안 보이는 게 정상)
  read -s DAOL_TOKEN_2 && export DAOL_TOKEN_2      # 계정이 둘 이상이면 이어서
  export DAOL_HOST=https://daol.site               # 생략하면 http://localhost:8000
  uv run python scripts/memory/load_chat.py run <out_dir> <구간 이름> --n 100
  → 보내기가 끝나면 멈춥니다. 서버에서 집계를 뽑은 뒤 Enter를 누르면 이번에 만든 대화방을 지웁니다.
  uv run python scripts/memory/load_chat.py cleanup <out_dir>   # 그때 못 지웠으면(토큰 만료 등) 새 토큰으로 다시

결과 (<out_dir>)
  sessions.csv       토큰 번호, 회원 번호, 대화방 번호 (지우기에 씀)
  chat_results.csv   건별 HTTP 상태, 첫 글자·전체 시간(초), 받은 이벤트
  phases.csv         구간 이름·시작·끝 시각과 요약 (load_scans.py와 같은 파일)
"""

import argparse
import asyncio
import csv
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import httpx

PER_TOKEN_LIMIT = 50  # 회원당 하루 질문 한도 (chat_quota.DAILY_CHAT_LIMIT)
ANSWER_LIMIT_SEC = 60  # 명세 7-6: 60초 안에 끝나지 않은 답변은 실패로 봄 (chat_service.ANSWER_LOCK_SECONDS)
# 응급·범위 밖에 걸리지 않고 LLM까지 가는 일반 질문 (chat_guard로 확인)
QUESTIONS = (
    "지금 먹는 약이랑 커피 같이 마셔도 괜찮아요?",
    "식후에 먹는 약은 밥 먹고 얼마 뒤에 먹으면 돼요?",
    "저녁에 술 한 잔 마셔도 괜찮을까요?",
    "운동하기 전에 약 먹어도 돼요?",
    "약 먹고 졸리면 어떻게 해야 해요?",
)
SESSIONS_FILE = "sessions.csv"


def api_base() -> str:
    return os.environ.get("DAOL_HOST", "http://localhost:8000").rstrip("/") + "/api/v1"


def load_tokens() -> list[str]:
    """DAOL_TOKEN_1, DAOL_TOKEN_2, ... 를 빈 번호가 나올 때까지 읽습니다."""
    tokens = []
    while value := os.environ.get(f"DAOL_TOKEN_{len(tokens) + 1}", "").strip():
        tokens.append(value.removeprefix("Bearer ").strip())
    if not tokens:
        sys.exit("DAOL_TOKEN_1이 없어요. read -s DAOL_TOKEN_1 && export DAOL_TOKEN_1 로 넣어 주세요")
    return tokens


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def check_tokens(client: httpx.AsyncClient, tokens: list[str]) -> list[int]:
    """토큰마다 GET /users/me로 만료·데모·추가 정보 입력 여부를 보고 회원 번호를 돌려줍니다."""
    user_ids = []
    for no, token in enumerate(tokens, 1):
        try:
            r = await client.get(f"{api_base()}/users/me", headers=auth(token))
        except httpx.HTTPError as e:
            sys.exit(
                f"{api_base()}에 연결하지 못했어요({type(e).__name__}). 서버가 떠 있는지, DAOL_HOST가 맞는지 봐 주세요"
            )
        if r.status_code != 200:
            sys.exit(f"DAOL_TOKEN_{no}: /users/me {r.status_code} (401이면 만료라 새로 받아 주세요)")
        me = r.json()
        if me["is_demo"]:
            sys.exit(f"DAOL_TOKEN_{no}: 데모 회원이에요. 하루 10회 한도라 측정에 쓰지 않아요")
        if not me["is_profile_completed"]:
            sys.exit(f"DAOL_TOKEN_{no}: 추가 정보 입력 전이라 챗봇이 403이에요")
        user_ids.append(me["user_id"])
    if len(set(user_ids)) != len(user_ids):
        sys.exit(f"같은 회원의 토큰이 두 번 들어갔어요(회원 {user_ids}). 계정마다 다른 토큰을 넣어 주세요")
    return user_ids


async def ask(client: httpx.AsyncClient, token: str, session_id: int, question: str) -> dict:
    """질문 1건을 보내고 SSE를 끝까지 읽어 시간과 받은 이벤트를 돌려줍니다."""
    t0 = time.perf_counter()
    first: float | None = None
    events: list[str] = []
    http_status: int | None = None
    error = ""
    try:
        async with client.stream(
            "POST",
            f"{api_base()}/chat/sessions/{session_id}/messages",
            headers=auth(token),
            json={"content": question},
        ) as r:
            http_status = r.status_code
            if r.status_code != 200:
                body = await r.aread()
                try:
                    error = json.loads(body).get("code", "")  # 에러 형식 {"code", "message"} (명세 1-1)
                except ValueError:
                    error = body[:80].decode(errors="replace")
            else:
                async for line in r.aiter_lines():
                    if not line.startswith("event: "):
                        continue
                    event = line.removeprefix("event: ").strip()
                    if event == "delta":
                        if first is None:
                            first = time.perf_counter() - t0
                    else:
                        events.append(event)
    except httpx.HTTPError as e:
        error = type(e).__name__  # 메시지는 넣지 않음(주소·헤더가 섞이지 않게)
    return {
        "session_id": session_id,
        "http": http_status,
        "first_sec": round(first, 2) if first is not None else "",
        "total_sec": round(time.perf_counter() - t0, 2),
        "last_event": events[-1] if events else "",
        "events": " ".join(events),
        "error": error,
    }


def summarize(results: list[dict]) -> str:
    """phases.csv에 남길 한 줄 요약."""
    http = Counter(r["http"] for r in results)
    done = sum(r["last_event"] == "done" for r in results)
    error_event = sum(r["last_event"] == "error" for r in results)
    not_llm = sum(("out_of_scope" in r["events"]) or ("emergency" in r["events"]) for r in results)
    over = sum(r["total_sec"] > ANSWER_LIMIT_SEC for r in results)
    # 연결 실패 + 200으로 시작했지만 done·error 없이 끝난 것(답변 도중 끊김)
    exc = sum(r["http"] in (None, 200) and r["last_event"] not in ("done", "error") for r in results)
    other_http = sum(n for code, n in http.items() if code not in (200, 409, 429, None))
    totals = sorted(r["total_sec"] for r in results if r["last_event"] == "done")
    slowest = f"{totals[-1]:.1f}s" if totals else "-"
    return (
        f"n={len(results)} done={done} error_event={error_event} http409={http[409]} http429={http[429]} "
        f"http_other={other_http} conn_error={exc} over{ANSWER_LIMIT_SEC}s={over} "
        f"llm_skipped={not_llm} slowest_done={slowest}"
    )


async def create_sessions(
    client: httpx.AsyncClient, tokens: list[str], user_ids: list[int], n: int, out: Path
) -> list[tuple[int, int]]:
    """토큰을 돌아가며 대화방 n개를 만들고, 만드는 대로 sessions.csv에 남깁니다. (토큰 번호, 대화방) 목록을 돌려줍니다."""
    created: list[tuple[int, int]] = []
    with (out / SESSIONS_FILE).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["token_no", "user_id", "session_id"])
        for i in range(n):
            no = i % len(tokens) + 1
            r = await client.post(f"{api_base()}/chat/sessions", headers=auth(tokens[no - 1]))
            if r.status_code != 201:
                sys.exit(f"대화방 만들기 실패: DAOL_TOKEN_{no} {r.status_code}. 만든 것은 cleanup으로 지워 주세요")
            session_id = r.json()["session_id"]
            w.writerow([no, user_ids[no - 1], session_id])
            f.flush()
            created.append((no, session_id))
    return created


async def run(out: Path, label: str, n: int) -> None:
    tokens = load_tokens()
    if n > PER_TOKEN_LIMIT * len(tokens):
        sys.exit(f"토큰 {len(tokens)}개로는 {PER_TOKEN_LIMIT * len(tokens)}건까지예요(회원당 하루 {PER_TOKEN_LIMIT}회)")
    out.mkdir(parents=True, exist_ok=True)
    if (out / SESSIONS_FILE).exists():
        sys.exit(f"{out / SESSIONS_FILE}이 이미 있어요. 다른 폴더를 쓰거나 cleanup 뒤 옮겨 주세요")

    limits = httpx.Limits(max_connections=n + 10, max_keepalive_connections=n + 10)
    timeout = httpx.Timeout(10, read=300)  # nginx /api/ proxy_read_timeout 300s
    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        user_ids = await check_tokens(client, tokens)
        print(f"{api_base()} 회원 {user_ids}, 대화방 {n}개를 만들어요")
        created = await create_sessions(client, tokens, user_ids, n, out)

        print(f"{n}건을 동시에 보내요")
        start = datetime.now().strftime("%H:%M:%S")
        results = await asyncio.gather(
            *(
                ask(client, tokens[no - 1], session_id, QUESTIONS[i % len(QUESTIONS)])
                for i, (no, session_id) in enumerate(created)
            )
        )
        end = datetime.now().strftime("%H:%M:%S")

    fields = ["token_no", "session_id", "http", "first_sec", "total_sec", "last_event", "events", "error"]
    with (out / "chat_results.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for (no, _), r in zip(created, results, strict=True):
            w.writerow({"token_no": no, **r})
    summary = summarize(results)
    with (out / "phases.csv").open("a", encoding="utf-8") as f:
        f.write(f"{label},{start},{end}\n  {summary}\n")
    print(label, start, end, summary, sep="\n")

    try:
        input("\n서버에서 집계(stop chat)를 뽑은 뒤 Enter를 누르면 이번 대화방을 지워요 (Ctrl+C: 지우지 않고 끝냄) ")
    except (KeyboardInterrupt, EOFError):
        print(f"\n지우지 않았어요. 나중에: uv run python scripts/memory/load_chat.py cleanup {out}")
        return
    await cleanup(out)


async def cleanup(out: Path) -> None:
    """sessions.csv의 대화방을 지웁니다. 토큰 번호마다 run 때와 같은 회원인지 먼저 봅니다."""
    path = out / SESSIONS_FILE
    if not path.exists():
        sys.exit(f"{path}이 없어요")
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    tokens = load_tokens()
    async with httpx.AsyncClient(timeout=30) as client:
        user_ids = await check_tokens(client, tokens)
        for no in sorted({int(row["token_no"]) for row in rows}):
            expected = int(next(row["user_id"] for row in rows if int(row["token_no"]) == no))
            if no > len(tokens) or user_ids[no - 1] != expected:
                sys.exit(f"DAOL_TOKEN_{no}이 run 때 회원({expected})의 토큰이 아니에요. 같은 사람 토큰을 넣어 주세요")
        result: Counter[str] = Counter()
        for row in rows:
            token = tokens[int(row["token_no"]) - 1]
            r = await client.delete(f"{api_base()}/chat/sessions/{row['session_id']}", headers=auth(token))
            result[{204: "deleted", 404: "already_gone"}.get(r.status_code, f"http{r.status_code}")] += 1
    print("대화방 지우기:", dict(result))
    if any(key.startswith("http") for key in result):
        print("지우지 못한 게 있어요. 토큰을 새로 받아 cleanup을 다시 돌려 주세요")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="대화방 N개를 만들고 질문 N건을 동시에 보냄")
    p_run.add_argument("out_dir", type=Path)
    p_run.add_argument("label")
    p_run.add_argument("--n", type=int, default=100)
    p_clean = sub.add_parser("cleanup", help="sessions.csv의 대화방을 지움")
    p_clean.add_argument("out_dir", type=Path)
    args = parser.parse_args()
    if args.cmd == "run":
        asyncio.run(run(args.out_dir, args.label, args.n))
    else:
        asyncio.run(cleanup(args.out_dir))


if __name__ == "__main__":
    main()
