"""컨테이너 메모리와 FastAPI 컨테이너 안 프로세스별 메모리(RSS)를 약 1초 간격으로 CSV에 남깁니다 (#66).

실행 (저장소 루트에서, 측정이 끝나면 <out_dir>/stop 파일을 만들면 멈춤)
  python scripts/memory/sampler.py <out_dir> [컨테이너 이름, 기본 fastapi-measure]

결과
  <out_dir>/docker_stats.csv   시각,컨테이너,메모리,CPU
  <out_dir>/fastapi_procs.csv  시각|pid|RSS(kB)|명령줄
"""

import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROC_CMD = (
    'for p in /proc/[0-9]*; do r=$(grep VmRSS $p/status 2>/dev/null | tr -s " " | cut -d" " -f2); '
    'c=$(tr "\\0" " " < $p/cmdline 2>/dev/null | cut -c1-80); [ -n "$r" ] && echo "${p#/proc/}|$r|$c"; done'
)


def main() -> None:
    out = Path(sys.argv[1])
    container = sys.argv[2] if len(sys.argv) > 2 else "fastapi-measure"
    out.mkdir(parents=True, exist_ok=True)
    with (
        (out / "docker_stats.csv").open("a", encoding="utf-8") as stats_f,
        (out / "fastapi_procs.csv").open("a", encoding="utf-8") as proc_f,
    ):
        while not (out / "stop").exists():
            ts = datetime.now().strftime("%H:%M:%S")
            r = subprocess.run(
                ["docker", "stats", "--no-stream", "--format", "{{.Name}},{{.MemUsage}},{{.CPUPerc}}"],
                capture_output=True,
                text=True,
            )
            for line in r.stdout.strip().splitlines():
                stats_f.write(f"{ts},{line}\n")
            r = subprocess.run(["docker", "exec", container, "sh", "-c", PROC_CMD], capture_output=True, text=True)
            for line in r.stdout.strip().splitlines():
                if "/proc/" not in line:  # 이 측정 명령 자신은 뺌
                    proc_f.write(f"{ts}|{line}\n")
            stats_f.flush()
            proc_f.flush()
            time.sleep(0.5)


if __name__ == "__main__":
    main()
