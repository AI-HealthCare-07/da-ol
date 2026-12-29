"""pre-commit 훅: dev에 이미 있는 마이그레이션 파일을 고치거나 지우거나 이름을 바꾸면 커밋을 막습니다.

실행: uv run python -m scripts.ci.check_migrations (.pre-commit-config.yaml의 migration-guard)
새 파일 추가와, 아직 dev에 없는 내 브랜치 파일을 다시 만드는 것은 막지 않습니다.
"""

import subprocess
import sys
from pathlib import Path

MIGRATIONS_DIR = "app/core/db/migrations/models"
BASE_REF = "origin/dev"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, encoding="utf-8").stdout


def list_blobs(*command: str) -> dict[str, str]:
    """git 목록 출력(`... <해시>\\t<경로>`)을 {경로: 파일 내용 해시}로 바꿉니다."""
    blobs = {}
    for line in git(*command, "--", f":(top){MIGRATIONS_DIR}").split("\0"):
        if line:
            info, path = line.split("\t", 1)
            blobs[path] = info
    return blobs


def tree_blobs(ref: str) -> dict[str, str]:
    # "<모드> blob <해시>"
    return {path: info.split()[2] for path, info in list_blobs("ls-tree", "-r", "-z", "--full-tree", ref).items()}


def staged_blobs() -> dict[str, str]:
    # "<모드> <해시> <단계>"
    return {path: info.split()[1] for path, info in list_blobs("ls-files", "-s", "-z", "--full-name").items()}


def find_changed_migrations() -> list[str]:
    dev = tree_blobs(BASE_REF)
    # 브랜치가 dev보다 뒤처져 있으면 아직 안 받은 파일이 '지운 파일'로 보이므로, 갈라진 지점의 파일만 있어야 하는 것으로 봄
    base = tree_blobs(git("merge-base", "HEAD", BASE_REF).strip())
    if Path(git("rev-parse", "--git-path", "MERGE_HEAD").strip()).exists():
        # 합치는 중이면 받아 온 쪽의 dev 파일도 있어야 함 (충돌을 '삭제'로 푸는 경우)
        base |= tree_blobs(git("merge-base", "MERGE_HEAD", BASE_REF).strip())
    staged = staged_blobs()

    changed = {path for path, blob in base.items() if staged.get(path) not in (blob, dev.get(path))}
    # dev를 합치면서 받은 파일(갈라진 지점에는 없던 것)도 dev와 내용이 같아야 함
    changed |= {path for path in dev.keys() - base.keys() if path in staged and staged[path] != dev[path]}
    return sorted(changed)


def main() -> int:
    try:
        changed = find_changed_migrations()
    except subprocess.CalledProcessError as e:
        print(
            f"[실패] {BASE_REF}와 비교할 수 없어 커밋을 멈춥니다. `git fetch origin dev` 뒤 다시 커밋해 주세요.\n{e.stderr}",
            file=sys.stderr,
        )
        return 1

    if not changed:
        return 0

    print("[실패] dev에 이미 있는 마이그레이션 파일이 바뀌어 커밋을 멈춥니다.", file=sys.stderr)
    for path in changed:
        print(f"  - {path}", file=sys.stderr)
    print(
        f"되돌리기: git restore --source={BASE_REF} --staged --worktree -- <위 파일>\n"
        "DB를 바꾸려면 새 파일로 만들어 주세요: uv run aerich migrate --name 설명",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
