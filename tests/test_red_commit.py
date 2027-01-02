"""Real Git hooks and native runners prove the staged red-commit contract."""

import pathlib
import shlex
import subprocess
import sys

import pytest

from ai_review_ci.red_commit import _publish
from tests.test_hooks import write_open_run

ROOT = pathlib.Path(__file__).resolve().parents[1]
_GATE_JUSTFILE = f"test-commit:\n    @just -f {shlex.quote(str(ROOT / 'justfiles/python.just'))} -d . test-commit\n"
_RED_SOURCE = "def add(left, right):\n    return left - right\n\ndef test_addition():\n    assert add(2, 3) == 5\n"


def _git(repo: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@e.x", "-C", str(repo), *args],
        text=True, capture_output=True, check=True,
    )


@pytest.fixture
def repo(tmp_path: pathlib.Path) -> pathlib.Path:
    repo = tmp_path / "downstream"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "T")
    _git(repo, "config", "user.email", "t@e.x")
    (repo / "justfile").write_text(_GATE_JUSTFILE)
    write_open_run(repo)
    (repo / ".gitignore").write_text(".venv/\n__pycache__/\n.pytest_cache/\n")
    hooks = repo / ".git/hooks"
    (hooks / "pre-commit").symlink_to(ROOT / "repo-hooks/pre-commit")
    _git(repo, "config", "core.hooksPath", str(hooks))
    _git(repo, "add", "justfile", ".gitignore")
    _git(repo, "commit", "-qm", "init")
    return repo


def _red_commit(repo: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    command = []
    if "--test-command" not in args:
        command = ["--test-command", shlex.join([sys.executable, "-m", "pytest", "-q", "test_red.py", "--junitxml=red-proof.xml"])]
    return subprocess.run(
        [sys.executable, "-m", "ai_review_ci.cli", "red-commit", "--target", str(repo), *command, *args],
        text=True, capture_output=True, check=False,
    )


def _stage_test(repo: pathlib.Path, source: str = _RED_SOURCE) -> None:
    (repo / "test_red.py").write_text(source)
    _git(repo, "add", "test_red.py")


def test_development_hook_allows_red_proof_without_policy_gate(repo: pathlib.Path) -> None:
    _stage_test(repo)
    failure = subprocess.run([sys.executable, "-m", "pytest", "-q", "test_red.py"], cwd=repo, capture_output=True)
    assert failure.returncode == 1
    _git(repo, "commit", "-m", "ordinary red proof")
    assert _git(repo, "show", "HEAD:test_red.py").stdout == _RED_SOURCE


@pytest.mark.parametrize("source", [
    "def test_green():\n    assert 2 + 3 == 5\n",
    "value = 5\n",
    "def test_broken(:\n",
    "import pytest\n@pytest.fixture\ndef resource():\n    raise RuntimeError('resource unavailable')\ndef test_red(resource):\n    assert resource == 5\n",
])
def test_green_empty_or_runner_errors_cannot_authorize_commit(repo: pathlib.Path, source: str) -> None:
    _stage_test(repo, source)
    head = _git(repo, "rev-parse", "HEAD").stdout
    index = _git(repo, "write-tree").stdout
    result = _red_commit(repo, "--issue", "222", "-m", "invalid proof")
    assert result.returncode == 1, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == head
    assert _git(repo, "write-tree").stdout == index


@pytest.mark.parametrize("source", ["import {", "export const value = 5;\n"])
def test_bun_exit_one_without_failing_testcase_cannot_authorize_commit(repo: pathlib.Path, source: str) -> None:
    (repo / "test_red.test.ts").write_text(source)
    _git(repo, "add", "test_red.test.ts")
    head = _git(repo, "rev-parse", "HEAD").stdout
    command = "bun test ./test_red.test.ts --reporter=junit --reporter-outfile=red-proof.xml"
    result = _red_commit(repo, "--issue", "222", "-m", "broken invocation", "--test-command", command)
    assert result.returncode == 1, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == head


@pytest.mark.parametrize("stale", [False, True])
def test_missing_or_stale_native_report_cannot_authorize_commit(repo: pathlib.Path, stale: bool) -> None:
    _stage_test(repo)
    if stale:
        previous = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "test_red.py", "--junitxml=red-proof.xml"],
            cwd=repo, capture_output=True,
        )
        assert previous.returncode == 1
        _git(repo, "add", "red-proof.xml")
    head = _git(repo, "rev-parse", "HEAD").stdout
    command = shlex.join([sys.executable, "-m", "pytest", "-q", "test_red.py"])
    result = _red_commit(repo, "--issue", "222", "-m", "no fresh report", "--test-command", command)
    assert result.returncode == 1, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == head


def test_verified_red_test_cannot_bypass_syntax_hook(repo: pathlib.Path) -> None:
    _stage_test(repo)
    (repo / "broken.py").write_text("def broken(:\n")
    _git(repo, "add", "broken.py")
    head = _git(repo, "rev-parse", "HEAD").stdout
    result = _red_commit(repo, "--issue", "222", "-m", "red test with invalid syntax")
    assert result.returncode != 0, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == head
    assert _git(repo, "show", ":broken.py").stdout == "def broken(:\n"


def test_prepared_interpreter_runs_staged_source_instead_of_worktree(repo: pathlib.Path) -> None:
    (repo / ".venv").symlink_to(pathlib.Path(sys.prefix), target_is_directory=True)
    (repo / "calculation.py").write_text("def add(left, right):\n    return left - right\n")
    _stage_test(repo, "from calculation import add\n\ndef test_addition():\n    assert add(2, 3) == 5\n")
    _git(repo, "add", "calculation.py")
    (repo / "calculation.py").write_text("def add(left, right):\n    return left + right\n")
    command = shlex.join(["python3", str(ROOT / "scripts/test-focus.py"), "--runner", "pytest", "--file", "test_red.py"])
    result = _red_commit(repo, "--issue", "222", "-m", "staged proof", "--test-command", command)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(repo, "show", "HEAD:calculation.py").stdout == "def add(left, right):\n    return left - right\n"
    assert (repo / "calculation.py").read_text() == "def add(left, right):\n    return left + right\n"
    assert "Red-Proof: #222" in _git(repo, "log", "-1", "--pretty=%B").stdout


@pytest.mark.parametrize(("issue", "message"), [("0", "red proof"), ("222", "   ")])
def test_invalid_authorization_never_creates_a_commit(repo: pathlib.Path, issue: str, message: str) -> None:
    _stage_test(repo)
    before = _git(repo, "rev-parse", "HEAD").stdout
    result = _red_commit(repo, "--issue", issue, "-m", message)
    assert result.returncode == 1, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == before


def test_real_red_proof_commits_when_syntax_hook_passes(repo: pathlib.Path) -> None:
    profile = shlex.quote(str(ROOT / "justfiles" / "python.just"))
    (repo / "justfile").write_text(f"test-commit:\n    @just -f {profile} -d . test-commit\n")
    source = "def add(left, right):\n    return left - right\n\ndef test_addition():\n    assert add(2, 3) == 5\n"
    (repo / "test_red.py").write_text(source)
    _git(repo, "add", "justfile", "test_red.py")
    red = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "test_red.py", "--junitxml=.git/red.xml"],
        cwd=repo, capture_output=True, text=True,
    )
    assert red.returncode == 1, red.stdout + red.stderr
    syntax = subprocess.run(["just", "test-commit"], cwd=repo, capture_output=True, text=True)
    assert syntax.returncode == 0, syntax.stdout + syntax.stderr

    result = _red_commit(repo, "--issue", "222", "-m", "reproduce addition defect")

    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(repo, "show", "HEAD:test_red.py").stdout == source
    assert "Red-Proof: #222" in _git(repo, "log", "-1", "--pretty=%B").stdout


def test_publication_delivers_the_checked_tree_through_the_installed_push_hook(repo: pathlib.Path) -> None:
    origin = repo.parent / "origin.git"
    _git(repo, "init", "--bare", "-q", "-b", "main", str(origin))
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "-q", "origin", "HEAD:main")
    parent = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _stage_test(repo)
    tree = _git(repo, "write-tree").stdout.strip()
    _git(repo, "commit", "-qm", "Record the regression")
    hook = repo / ".git/hooks/pre-push"
    hook.write_text('#!/bin/sh\nprintf "%s" "$AI_REVIEW_CI_TEST_PYTHON" > .git/interpreter\n')
    hook.chmod(0o755)
    command = ["env", f"AI_REVIEW_CI_TEST_PYTHON={sys.executable}", "just", "test-file", "test_red.py"]
    published = _publish(repo, str(origin), parent, tree, command)
    assert _git(origin, "rev-parse", "main").stdout.strip() == published
    assert _git(origin, "rev-parse", "main^{tree}").stdout.strip() == tree
    assert (repo / ".git/interpreter").read_text() == sys.executable
