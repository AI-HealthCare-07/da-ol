"""마이그레이션 보호 훅(scripts/ci/check_migrations.py) 테스트. 임시 git 저장소에서 돌립니다."""

import os
import subprocess
from pathlib import Path

import pytest

from scripts.ci.check_migrations import MIGRATIONS_DIR, find_changed_migrations, main

INIT = f"{MIGRATIONS_DIR}/0_init.py"
DEV_NEW = f"{MIGRATIONS_DIR}/1_dev.py"
MINE = f"{MIGRATIONS_DIR}/1_mine.py"


def git(*args: str) -> None:
    subprocess.run(["git", *args], check=True, capture_output=True)


def write(path: str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")
    git("add", path)


def commit() -> None:
    git("commit", "-m", "test")


@pytest.fixture(autouse=True)
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """dev에 0번만 있을 때 갈라진 feature 브랜치. 그 뒤 dev에는 1번이 추가돼 있습니다."""
    # 푸시 훅 안에서 돌 때 git이 넣어 둔 GIT_DIR 등이 남아 있으면 임시 저장소가 아니라 진짜 레포를 건드림
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    git("init", "-b", "dev")
    for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
        git("config", key, value)
    git("config", "core.hooksPath", str(tmp_path / "no-hooks"))
    write(INIT, "init\n")
    commit()
    git("branch", "feature")
    write(DEV_NEW, "dev\n")
    commit()
    git("update-ref", "refs/remotes/origin/dev", "dev")
    git("switch", "feature")


def test_new_file_on_branch_behind_dev_passes() -> None:
    write(MINE, "mine\n")
    assert find_changed_migrations() == []


def test_regenerating_my_unmerged_file_passes() -> None:
    write(MINE, "mine\n")
    commit()
    git("mv", MINE, f"{MIGRATIONS_DIR}/2_mine.py")
    assert find_changed_migrations() == []


def test_edit_is_blocked_even_after_it_was_committed(capsys: pytest.CaptureFixture[str]) -> None:
    write(INIT, "changed\n")
    assert main() == 1
    assert INIT in capsys.readouterr().err
    commit()  # 훅을 건너뛴 커밋이 있어도 다음 커밋에서 다시 걸림
    assert find_changed_migrations() == [INIT]


def test_delete_and_rename_are_blocked() -> None:
    git("rm", INIT)
    assert find_changed_migrations() == [INIT]
    git("reset", "--hard")
    git("mv", INIT, f"{MIGRATIONS_DIR}/0_renamed.py")
    assert find_changed_migrations() == [INIT]


def test_merging_dev_passes_but_editing_its_file_is_blocked() -> None:
    git("merge", "--no-ff", "--no-commit", "dev")
    assert find_changed_migrations() == []
    write(DEV_NEW, "changed\n")
    assert find_changed_migrations() == [DEV_NEW]


def test_deleting_dev_file_while_merging_is_blocked() -> None:
    git("merge", "--no-ff", "--no-commit", "dev")
    git("rm", "-f", DEV_NEW)
    assert find_changed_migrations() == [DEV_NEW]


def test_missing_origin_dev_is_blocked(capsys: pytest.CaptureFixture[str]) -> None:
    git("update-ref", "-d", "refs/remotes/origin/dev")
    assert main() == 1
    assert "git fetch origin dev" in capsys.readouterr().err
