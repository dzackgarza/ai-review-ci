"""Pushes of several clones to one repository, with the turn that the pre-push hook takes."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / "scripts" / "push_turn.py"
HOOK = f"""#!/bin/sh
set -e
refs=$(mktemp)
cat > "$refs"
python3 {PROGRAM} --refs "$refs" run "$1" sh "$CHECK"
"""


def environment(**more: str) -> dict[str, str]:
    kept = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    return kept | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "PUSH_TURN_RENEWAL": "0.5",
        **more,
    }


def git(clone: Path, *words: str, **more: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *words], cwd=clone, env=environment(**more), capture_output=True, text=True)


class Clones:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.origin = base / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        self.log = base / "log"
        self.check = base / "check"
        self.check.write_text(f'echo "$NAME starts" >> {self.log}\nsleep "$LASTS"\necho "$NAME ends" >> {self.log}\nexit "$CODE"\n')
        self.first = self.clone("first")
        self.commit(self.first, "base")
        assert git(self.first, "push", "-q", "--no-verify", "origin", "HEAD:main").returncode == 0
        self.second = self.clone("second")

    def clone(self, name: str) -> Path:
        path = self.base / name
        subprocess.run(["git", "clone", "-q", str(self.origin), str(path)], check=True, capture_output=True)
        hook = path / ".git/hooks/pre-push"
        hook.write_text(HOOK)
        hook.chmod(0o755)
        return path

    def commit(self, clone: Path, name: str) -> None:
        (clone / name).write_text(name)
        assert git(clone, "add", name).returncode == 0
        assert git(clone, "commit", "-q", "-m", name).returncode == 0

    def open(self) -> None:
        done = subprocess.run([sys.executable, str(PROGRAM), "open", "origin"], cwd=self.first, env=environment(), check=False)
        assert done.returncode == 0

    def push(self, clone: Path, lasts: str = "0", code: str = "0", branch: str = "main") -> subprocess.Popen[str]:
        settings = environment(NAME=clone.name, LASTS=lasts, CODE=code, CHECK=str(self.check))
        return subprocess.Popen(
            ["git", "push", "origin", f"HEAD:{branch}"], cwd=clone, env=settings, stderr=subprocess.PIPE, text=True, start_new_session=True
        )

    def lines(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def until(self, line: str) -> None:
        end = time.monotonic() + 30
        while line not in self.lines():
            assert time.monotonic() < end, f"no line {line!r} in {self.lines()}"
            time.sleep(0.05)

    def turn(self) -> dict:
        return json.loads(git(self.origin, "show", "-s", "--format=%b", "push-turn").stdout)

    def landed(self) -> list[str]:
        return git(self.origin, "log", "--format=%s", "main").stdout.split()


@pytest.fixture
def clones(tmp_path: Path) -> Clones:
    return Clones(tmp_path)


def test_a_waiting_push_runs_no_check_and_lands_at_its_next_try(clones: Clones) -> None:
    clones.open()
    clones.commit(clones.first, "one")
    clones.commit(clones.second, "two")
    early = clones.push(clones.first, lasts="3")
    clones.until("first starts")
    late = clones.push(clones.second)
    told = late.communicate(timeout=60)[1]
    assert early.wait(timeout=60) == 0
    assert late.returncode != 0
    assert "git pull --rebase origin main" in told
    assert "second starts" not in clones.lines()
    third = clones.clone("third")
    clones.commit(third, "three")
    rival = clones.push(third)
    assert git(clones.second, "pull", "-q", "--rebase", "origin", "main").returncode == 0
    assert clones.push(clones.second).wait(timeout=60) == 0
    assert rival.wait(timeout=60) != 0
    assert clones.landed() == ["two", "one", "base"]


def test_a_failed_check_gives_the_turn_back(clones: Clones) -> None:
    clones.open()
    clones.commit(clones.first, "one")
    clones.commit(clones.second, "two")
    assert clones.push(clones.first, code="1").wait(timeout=60) != 0
    assert clones.turn()["holder"] == ""
    assert clones.push(clones.second).wait(timeout=60) == 0
    assert clones.landed() == ["two", "base"]


def test_the_turn_of_a_killed_push_ends_by_itself(clones: Clones) -> None:
    clones.open()
    clones.commit(clones.first, "one")
    clones.commit(clones.second, "two")
    gone = clones.push(clones.first, lasts="60")
    clones.until("first starts")
    os.killpg(gone.pid, signal.SIGKILL)
    gone.communicate(timeout=60)
    assert clones.turn()["holder"]
    assert clones.push(clones.second).wait(timeout=60) == 0
    assert clones.landed() == ["two", "base"]


def test_a_stopped_wait_counts_at_the_next_try(clones: Clones) -> None:
    clones.open()
    clones.commit(clones.first, "one")
    clones.commit(clones.second, "two")
    gone = clones.push(clones.first, lasts="60")
    clones.until("first starts")
    os.killpg(gone.pid, signal.SIGKILL)
    gone.communicate(timeout=60)
    waits = clones.push(clones.second)
    assert "waits for its turn" in waits.stderr.readline()
    os.killpg(waits.pid, signal.SIGKILL)
    waits.communicate(timeout=60)
    time.sleep(3)
    again = clones.push(clones.second)
    told = again.communicate(timeout=60)[1]
    assert again.returncode == 0, told
    assert "waits for its turn" not in told
    assert clones.landed() == ["two", "base"]


def test_a_long_check_keeps_its_turn(clones: Clones) -> None:
    clones.open()
    clones.commit(clones.first, "one")
    clones.commit(clones.second, "two")
    long = clones.push(clones.first, lasts="6")
    clones.until("first starts")
    late = clones.push(clones.second)
    late.communicate(timeout=60)
    assert long.wait(timeout=60) == 0
    assert clones.lines() == ["first starts", "first ends"]
    assert clones.landed() == ["one", "base"]


def test_a_clone_at_the_same_path_on_a_host_of_the_same_name_is_another_clone(clones: Clones) -> None:
    clones.open()
    clones.commit(clones.first, "one")
    first = clones.push(clones.first, lasts="3")
    clones.until("first starts")
    clones.first.rename(clones.base / "container")
    again = clones.clone("first")
    clones.commit(again, "two")
    second = clones.push(again)
    assert first.wait() == 0
    second.wait()
    assert clones.lines()[:2] == ["first starts", "first ends"]


def test_no_turn_for_another_branch_or_without_the_branch_of_turns(clones: Clones) -> None:
    clones.commit(clones.first, "one")
    assert clones.push(clones.first).wait(timeout=60) == 0
    assert git(clones.origin, "rev-parse", "--verify", "-q", "push-turn").returncode != 0
    clones.open()
    before = git(clones.origin, "rev-parse", "push-turn").stdout
    clones.commit(clones.first, "two")
    assert clones.push(clones.first, branch="work/two").wait(timeout=60) == 0
    assert git(clones.origin, "rev-parse", "push-turn").stdout == before
    assert clones.lines() == ["first starts", "first ends"] * 2


def test_a_conflict_in_a_generated_file_takes_the_upstream_side(clones: Clones) -> None:
    driver = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "merge.generated.driver", "GIT_CONFIG_VALUE_0": "git merge-file --ours %A %O %B"}
    install = (ROOT / "justfile").read_text()
    assert f'merge.generated.driver "{driver["GIT_CONFIG_VALUE_0"]}"' in install
    (clones.first / ".gitattributes").write_text("made merge=generated\n")
    (clones.first / "made").write_text("a 0\n\n\n\nb 0\n")
    git(clones.first, "add", ".")
    git(clones.first, "commit", "-q", "-m", "made")
    git(clones.first, "push", "-q", "--no-verify", "origin", "HEAD:main")
    git(clones.second, "pull", "-q", "--rebase", "origin", "main")
    (clones.first / "made").write_text("a 1\n\n\n\nb 0\n")
    (clones.second / "made").write_text("a 2\n\n\n\nb 2\n")
    for clone in (clones.first, clones.second):
        git(clone, "commit", "-q", "-am", clone.name)
    git(clones.first, "push", "-q", "--no-verify", "origin", "HEAD:main")
    done = git(clones.second, "pull", "-q", "--rebase", "origin", "main", **driver)
    assert done.returncode == 0, done.stderr
    assert (clones.second / "made").read_text() == "a 1\n\n\n\nb 2\n"
