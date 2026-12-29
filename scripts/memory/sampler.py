"""컨테이너 메모리와 컨테이너 안 프로세스별 메모리(RSS)를 약 1초 간격으로 CSV에 남깁니다 (#66).

실행 (저장소 루트에서, 측정이 끝나면 <out_dir>/stop 파일을 만들면 멈춤)
  python scripts/memory/sampler.py <out_dir> [프로세스를 볼 컨테이너 이름 ..., 기본 fastapi-measure]
  워커까지 볼 때: python scripts/memory/sampler.py <out_dir> fastapi-measure worker-measure

결과
  <out_dir>/docker_stats.csv     시각,컨테이너,메모리,CPU (떠 있는 컨테이너 모두: db·redis 포함)
  <out_dir>/<이름>_procs.csv     시각|pid|RSS(kB)|명령줄 (이름은 컨테이너 이름에서 -measure를 뺀 것, 예: fastapi_procs.csv)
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


def procs_file_name(container: str) -> str:
    """fastapi-measure → fastapi_procs.csv (이전 측정과 같은 파일 이름)"""
    return f"{container.removesuffix('-measure')}_procs.csv"


def main() -> None:
    out = Path(sys.argv[1])
    containers = sys.argv[2:] or ["fastapi-measure"]
    out.mkdir(parents=True, exist_ok=True)
    stats_f = (out / "docker_stats.csv").open("a", encoding="utf-8")
    proc_fs = {c: (out / procs_file_name(c)).open("a", encoding="utf-8") for c in containers}
    try:
        while not (out / "stop").exists():
            ts = datetime.now().strftime("%H:%M:%S")
            r = subprocess.run(
                ["docker", "stats", "--no-stream", "--format", "{{.Name}},{{.MemUsage}},{{.CPUPerc}}"],
                capture_output=True,
                text=True,
            )
            for line in r.stdout.strip().splitlines():
                stats_f.write(f"{ts},{line}\n")
            stats_f.flush()
            for container, proc_f in proc_fs.items():
                r = subprocess.run(["docker", "exec", container, "sh", "-c", PROC_CMD], capture_output=True, text=True)
                for line in r.stdout.strip().splitlines():
                    if "/proc/" not in line:  # 이 측정 명령 자신은 뺌
                        proc_f.write(f"{ts}|{line}\n")
                proc_f.flush()
            time.sleep(0.5)
    finally:
        stats_f.close()
        for f in proc_fs.values():
            f.close()


if __name__ == "__main__":
    main()
