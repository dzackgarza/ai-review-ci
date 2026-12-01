"""Staged proof execution cannot mutate the caller's checkout or index."""

import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_red_commit import ROOT, _GATE_JUSTFILE, _RED_SOURCE, _git, _red_commit, _stage_test
from tests.test_red_commit import repo as repo_fixture

repo = repo_fixture


def _stage_mutating_proof(repo: Path, *, fails: bool = False) -> None:
    _stage_test(
        repo,
        "from pathlib import Path\nimport subprocess\n"
        "def test_mutating_proof():\n"
        "    Path('source.txt').write_text('formatted source\\n')\n"
        "    subprocess.run(['git', 'add', 'source.txt'], check=True)\n"
        "    Path('formatter-output').touch()\n"
        f"    assert 2 + 3 == {6 if fails else 5}\n",
    )
    (repo / "source.txt").write_text("staged source\n")
    _git(repo, "add", "source.txt")
    (repo / "source.txt").write_text("unstaged source\n")
    (repo / "untracked.txt").write_text("untracked source\n")


def _state(repo: Path) -> tuple[str, str, str, str, str, bytes, bytes, bool]:
    return (
        _git(repo, "rev-parse", "HEAD").stdout,
        _git(repo, "status", "--porcelain=v1").stdout,
        _git(repo, "diff", "--cached", "--binary").stdout,
        _git(repo, "diff", "--binary").stdout,
        _git(repo, "worktree", "list", "--porcelain").stdout,
        (repo / "source.txt").read_bytes(),
        (repo / "untracked.txt").read_bytes(),
        (repo / "formatter-output").exists(),
    )


def test_passing_mutating_proof_leaves_original_checkout_and_index_intact(repo: Path) -> None:
    _stage_mutating_proof(repo)
    before = _state(repo)
    result = _red_commit(repo, "--issue", "444", "-m", "green")
    assert result.returncode == 1, result.stdout + result.stderr
    assert _state(repo) == before


@pytest.mark.parametrize("fails", [False, True])
def test_exempt_fork_does_not_execute_mutating_proof(repo: Path, fails: bool) -> None:
    _git(repo, "remote", "add", "origin", "https://github.com/dzackgarza/fork.git")
    _git(repo, "config", "ai-review-ci.upstream-owner", "upstream")
    _stage_mutating_proof(repo, fails=fails)
    (repo / "justfile").write_text("unrelated:\n    @true\n")
    _git(repo, "add", "justfile")
    before = _state(repo)
    result = _red_commit(repo, "--issue", "444", "-m", "exempt")
    assert result.returncode == 1, result.stdout + result.stderr
    assert _state(repo) == before


@pytest.mark.parametrize("fork", [False, True])
def test_mutating_red_proof_commits_only_original_staged_tree(repo: Path, fork: bool) -> None:
    if fork:
        _git(repo, "remote", "add", "origin", "https://github.com/dzackgarza/fork.git")
        _git(repo, "config", "ai-review-ci.upstream-owner", "upstream")
    _stage_mutating_proof(repo, fails=True)
    staged = _git(repo, "write-tree").stdout
    result = _red_commit(repo, "--issue", "444", "-m", "isolated red proof")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD^{tree}").stdout == staged
    assert (repo / "source.txt").read_text() == "unstaged source\n"
    assert (repo / "untracked.txt").read_text() == "untracked source\n"
    assert not (repo / "formatter-output").exists()
    assert _git(repo, "worktree", "list", "--porcelain").stdout.count("worktree ") == 1


def test_unstaged_red_proof_does_not_authorize_green_index(repo: Path) -> None:
    green = "def test_addition():\n    assert 2 + 3 == 5\n"
    _stage_test(repo, green)
    (repo / "test_red.py").write_text(_RED_SOURCE)
    head = _git(repo, "rev-parse", "HEAD").stdout
    result = _red_commit(repo, "--issue", "444", "-m", "unstaged red")
    assert result.returncode == 1, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == head
    assert _git(repo, "show", ":test_red.py").stdout == green
    assert (repo / "test_red.py").read_text() == _RED_SOURCE


def test_initial_red_commit_uses_empty_baseline_without_leaving_worktree(repo: Path) -> None:
    _git(repo, "switch", "--orphan", "initial-red")
    (repo / "justfile").write_text(_GATE_JUSTFILE)
    _stage_test(repo)
    _git(repo, "add", "justfile")
    result = _red_commit(repo, "--issue", "444", "-m", "initial red")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(repo, "rev-list", "--count", "HEAD").stdout.strip() == "1"
    assert _git(repo, "show", "HEAD:test_red.py").stdout == _RED_SOURCE
    assert _git(repo, "worktree", "list", "--porcelain").stdout.count("worktree ") == 1


@pytest.mark.parametrize("missing", ["recipe", "hook"])
def test_missing_gate_cannot_create_a_red_commit(repo: Path, missing: str) -> None:
    _stage_mutating_proof(repo, fails=True)
    if missing == "recipe":
        (repo / "justfile").write_text("unrelated:\n    @true\n")
        _git(repo, "add", "justfile")
    else:
        _git(repo, "config", "core.hooksPath", ".git/empty-hooks")
    before = _state(repo)
    result = _red_commit(repo, "--issue", "444", "-m", "no gate")
    assert result.returncode == 1, result.stdout + result.stderr
    assert _state(repo) == before


def test_unavailable_ignored_runtime_cannot_authorize_candidate(repo: Path) -> None:
    (repo / ".venv").symlink_to(Path(sys.prefix), target_is_directory=True)
    _stage_test(repo)
    head = _git(repo, "rev-parse", "HEAD").stdout
    index = _git(repo, "write-tree").stdout
    command = "./.venv/bin/python -m pytest -q test_red.py --junitxml=red-proof.xml"
    result = _red_commit(repo, "--issue", "444", "-m", "missing isolated runtime", "--test-command", command)
    assert result.returncode == 1, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == head
    assert _git(repo, "write-tree").stdout == index
    assert (repo / ".venv").is_symlink()
    assert _git(repo, "worktree", "list", "--porcelain").stdout.count("worktree ") == 1


@pytest.mark.parametrize("status", [126, 127])
def test_unavailable_command_status_cannot_authorize_commit(repo: Path, status: int) -> None:
    _stage_test(repo)
    head = _git(repo, "rev-parse", "HEAD").stdout
    command = shlex.join(["sh", "-c", f"exit {status}"])
    result = _red_commit(repo, "--issue", "444", "-m", "unavailable", "--test-command", command)
    assert result.returncode == 1, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == head
