"""Fixture-caller acceptance for the shared timing contract (ai feature 000 T001, QC T001).

The contract lives in dzackgarza/ai ``specs/000-feedback-loop/spec.md`` ("Storage,
retention, coverage and owners") and the Spec Kit runbook's "Timing history". Its
consequences for this repository:

* every measured operation records its own start before execution, its measured
  monotonic interval and its native result, under one run with parent/child identity;
* each record carries the source revision, dirty input identity, tool/environment
  versions, operation input and selected environment names as presence plus value
  fingerprint, never raw values;
* pending observations live in the caller's Git common directory or ignored worktree
  stores; ordinary publication moves finalized records into tracked
  ``records/timing/``; the one positional reader invoked at ``records/timing/`` shows
  local pending runs and published history once each;
* a run still in progress is pending, a run whose owner is gone without a finish is
  incomplete, and only an observed interruption is interrupted.

``MATRIX`` names, for every current profile tier, focused runner and preparation
recipe, the QC task that owns its producer. ``test_matrix_covers_every_current_entry``
keeps it complete. The counterexamples below reproduce the actual missing behavior on
fixture callers; each is a strict xfail citing #573 until its owner task lands.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.test_hook_timing import git_env, init_repo
from tests.test_hook_timing import run_git as hook_git

ROOT = Path(__file__).resolve().parents[1]
READER = ROOT / "tool-artifacts/scripts/pytest_history.py"
FOCUS = ROOT / "scripts/test-focus.py"
PLUGINS = ROOT / "tool-artifacts/pytest_plugins"

MATRIX: dict[tuple[str, str], str] = {
    **{("python", recipe): "T003" for recipe in ("ambient", "setup", "test-commit", "test-push", "test-ci", "test-gh-boundary")},
    **{("bun-python", recipe): "T003" for recipe in ("ambient", "test-commit", "test-push", "test-ci")},
    **{
        ("sage", recipe): "T003"
        for recipe in (
            "ambient",
            "default",
            "setup",
            "test-commit",
            "test-push",
            "test-ci",
            "test-file",
            "sage-pytest-focus",
            "sage-pytest-history",
        )
    },
    **{("bun", recipe): "T004" for recipe in ("ambient", "app-boot", "test-commit", "test-push", "test-ci")},
    **{("rust", recipe): "T005" for recipe in ("ambient", "default", "test-commit", "test-push", "test-ci")},
    **{("lean", recipe): "T006" for recipe in ("default", "check-file", "test-commit", "test-push", "test-ci", "lean-qc", "lean-no-sorry", "lean-semgrep", "lean-axiom-audit")},
    **{("haskell", recipe): "T007" for recipe in ("prepare", "test-commit", "test-push", "test-ci")},
    **{("docs-and-configs", recipe): "T007" for recipe in ("test-commit", "test-push", "test-ci")},
    **{("qc-tooling", recipe): "T007" for recipe in ("ambient", "test-commit", "test-push", "test-ci")},
    **{("runner", recipe): "T007" for recipe in ("setup-infra", "setup-opencode", "setup-profile", "run-itree-worker")},
    **{
        ("ai-review-ci", recipe): "T007"
        for recipe in (
            "ambient",
            "check",
            "check-skill-links",
            "default",
            "install",
            "install-global-hooks",
            "install-labels",
            "install-qc",
            "install-qc-scaffold",
            "install-repo-hooks",
            "install-sage-launchers",
            "install-skills",
            "measure-lean-tiers",
            "test-ci",
            "test-commit",
            "test-gh-boundary",
            "test-host-boundary",
            "test-push",
        )
    },
    ("ai-review-ci", "test-file"): "T008",
    **{("focused", runner): "T008" for runner in ("pytest", "bun", "mocha", "vitest", "playwright", "node-script", "lean")},
    **{("hook", hook): "T008" for hook in ("pre-commit", "pre-push")},
    ("native", "libtest"): "T012",
    **{
        (profile, recipe): "T007"
        for profile in ("docs-and-configs", "ai-review-ci")
        for recipe in ("clean-agent-temps", "graphify-check", "graphify-refresh", "graphify-setup")
    },
}

JUSTFILES = {
    **{
        profile: ROOT / "justfiles" / f"{profile}.just"
        for profile in (
            "python",
            "bun-python",
            "sage",
            "bun",
            "rust",
            "lean",
            "haskell",
            "docs-and-configs",
            "qc-tooling",
        )
    },
    "runner": ROOT / "ci/runner.just",
    "ai-review-ci": ROOT / "justfile",
}

RED = pytest.mark.xfail(reason="shared timing history is not implemented yet (#573)", strict=True, raises=AssertionError)


def public_recipes(justfile: Path) -> set[str]:
    dump = subprocess.run(
        ["just", "--justfile", str(justfile), "--dump", "--dump-format", "json"],
        capture_output=True,
        text=True,
        check=True,
    )
    return {name for name in json.loads(dump.stdout)["recipes"] if not name.startswith("_")}


def git(cwd: Path, *args: str) -> str:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "core.hooksPath=/dev/null"]
    result = subprocess.run(["git", *identity, *args], cwd=cwd, env=git_env(), capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stdout}{result.stderr}")
    return result.stdout.strip()


def commit_all(cwd: Path, message: str) -> str:
    git(cwd, "add", ".")
    git(cwd, "commit", "-q", "-m", message)
    return git(cwd, "rev-parse", "HEAD")


def require_command(name: str) -> None:
    """A missing runtime is unprepared input, not the counterexample, so it must not read as xfail."""
    if shutil.which(name) is None:
        raise RuntimeError(f"{name} is not prepared on PATH")


def read_history(caller: Path, *substrings: str, history: str | Path = "records/timing/") -> subprocess.CompletedProcess[str]:
    """The contract's reader: ``pytest_history.py HISTORY_DIR [SUBSTRING...]`` at the caller.

    It shows the pending runs of the caller and the runs in ``history``, such as a copy of the archive.
    """
    return subprocess.run(
        [sys.executable, str(READER), str(history), *substrings],
        cwd=caller,
        capture_output=True,
        text=True,
        timeout=60,
    )


def committed_caller(path: Path) -> tuple[Path, str]:
    (path / "tests").mkdir(parents=True)
    (path / "tests/test_selected.py").write_text("def test_selected():\n    assert 5 == 5\n")
    git(path, "init", "-q")
    return path, commit_all(path, "Add the measured caller")


def test_matrix_covers_every_current_entry() -> None:
    for profile, justfile in JUSTFILES.items():
        listed = {recipe for owner_profile, recipe in MATRIX if owner_profile == profile}
        assert public_recipes(justfile) == listed, profile
    runners = re.search(r'"--runner", choices=\[([^\]]*)\]', (ROOT / "src/ai_review_ci/focused_test.py").read_text())
    assert runners is not None
    assert set(re.findall(r'"([^"]+)"', runners.group(1))) == {recipe for profile, recipe in MATRIX if profile == "focused"}
    hooks = {path.name for path in (ROOT / "repo-hooks").iterdir() if path.name in {"pre-commit", "pre-push"}}
    assert hooks == {recipe for profile, recipe in MATRIX if profile == "hook"}
    assert set(MATRIX.values()) <= {"T003", "T004", "T005", "T006", "T007", "T008", "T012"}


def test_two_focused_revisions_visible_before_publication(tmp_path: Path) -> None:
    caller, first = committed_caller(tmp_path / "caller")
    run = [sys.executable, str(FOCUS), "--runner", "pytest", "--python", sys.executable, "--file", "tests/test_selected.py"]
    assert subprocess.run(run, cwd=caller, capture_output=True, timeout=60).returncode == 0
    (caller / "tests/test_selected.py").write_text("def test_selected():\n    assert 6 == 6\n")
    second = commit_all(caller, "Change the measured input")
    assert subprocess.run(run, cwd=caller, capture_output=True, timeout=60).returncode == 0

    history = read_history(caller, "test_selected.py")

    assert history.returncode == 0, history.stdout + history.stderr
    assert first[:12] in history.stdout and second[:12] in history.stdout
    assert not (caller / "records").exists()


def test_running_capture_reads_as_pending_not_interrupted(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    release = tmp_path / "release"
    (caller / "tests/test_selected.py").write_text(
        f"import time\nfrom pathlib import Path\ndef test_selected():\n    while not Path({str(release)!r}).exists():\n        time.sleep(0.05)\n"
    )
    env = {**os.environ, "PYTHONPATH": str(PLUGINS)}
    history_dir = caller / ".ai-review-ci/python/pytest-history"
    process = subprocess.Popen(
        [sys.executable, "-m", "pytest", "-q", "-p", "qc_test_history", "--qc-history-dir", str(history_dir), "tests"],
        cwd=caller,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while not any('"start"' in path.read_text() for path in history_dir.glob("*.jsonl")):
            assert time.monotonic() < deadline, "the running capture never recorded its start"
            time.sleep(0.05)

        history = read_history(caller, "test_selected")

        assert history.returncode == 0, history.stdout + history.stderr
        assert "pending" in history.stdout
        assert "interrupted" not in history.stdout
    finally:
        release.write_text("")
        process.wait(timeout=30)


@RED
def test_hook_record_carries_source_context(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "repo")
    (repo / "module.py").write_text("x = 1\n")
    hook_git(["add", "module.py"], repo)
    head = hook_git(["rev-parse", "--verify", "--quiet", "HEAD"], repo, check=False).stdout.strip()

    result = hook_git(["commit", "-q", "-m", "add module"], repo, check=False)

    assert result.returncode == 0, result.stdout + result.stderr
    record = json.loads((repo / ".git/ai-review-ci/timing/hooks.jsonl").read_text().splitlines()[-1])
    assert "source" in record, f"hook record lacks revision/input context: {sorted(record)}"
    assert record["source"]["revision"] == (head or None)
    assert "run" in record and "parent" in record


@RED
def test_pytest_phases_and_fixture_reuse_are_separate(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    (caller / "tests/test_selected.py").write_text(
        "import time\nimport pytest\n"
        "@pytest.fixture(scope='module')\n"
        "def constructed():\n"
        "    time.sleep(0.2)\n"
        "    yield 2\n"
        "    time.sleep(0.1)\n"
        "def test_first(constructed):\n    assert constructed + 3 == 5\n"
        "def test_second(constructed):\n    assert constructed + 3 == 5\n"
    )
    history_dir = caller / ".ai-review-ci/python/pytest-history"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "qc_test_history", "--qc-history-dir", str(history_dir), "tests"],
        cwd=caller,
        env={**os.environ, "PYTHONPATH": str(PLUGINS)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    (history,) = history_dir.glob("*.jsonl")
    events = [json.loads(line) for line in history.read_text().splitlines()]
    phases = {(event.get("nodeid"), event.get("when")) for event in events if event.get("type") == "phase"}
    assert ("tests/test_selected.py::test_first", "setup") in phases, "setup, call and teardown are summed into one duration"
    fixtures = [event for event in events if event.get("type") == "fixture" and event.get("name") == "constructed"]
    assert [event.get("reused") for event in fixtures] == [False, True]


@pytest.mark.lean_boundary
@RED
def test_lake_build_records_constituent_jobs(tmp_path: Path) -> None:
    require_command("lake")
    caller = tmp_path / "caller"
    caller.mkdir()
    (caller / "lakefile.toml").write_text('name = "fixture"\ndefaultTargets = ["Fixture"]\n[[lean_lib]]\nname = "Fixture"\n')
    (caller / "Fixture.lean").write_text("def seven : Nat := 7\n#eval seven\n")
    subprocess.run(["lake", "update"], cwd=caller, check=True, capture_output=True, timeout=300)
    (caller / ".gitignore").write_text(".lake/\n")
    git(caller, "init", "-q")
    commit_all(caller, "Add the Lake fixture")

    result = subprocess.run(
        ["just", "--justfile", str(ROOT / "justfiles/lean.just"), "-d", str(caller), "_lean-build"],
        cwd=caller,
        capture_output=True,
        text=True,
        timeout=600,
    )

    if result.returncode != 0:
        raise RuntimeError("the native Lake build itself failed: " + result.stdout + result.stderr)
    history = read_history(caller, "Fixture")
    assert history.returncode == 0, "lake build left no timing record: " + history.stderr


@pytest.mark.sage_boundary
@RED
def test_sage_import_and_fixture_construction_are_distinct(tmp_path: Path) -> None:
    require_command("sage")
    caller, _ = committed_caller(tmp_path / "caller")
    (caller / "tests/test_selected.py").write_text(
        "import pytest\nfrom sage.all import ZZ\n@pytest.fixture\ndef x():\n    return ZZ(2)\ndef test_selected(x):\n    assert x + ZZ(3) == 5\n"
    )
    result = subprocess.run(
        ["just", "--justfile", str(ROOT / "justfiles/sage.just"), "-d", str(caller), "sage-pytest-focus", "tests/test_selected.py"],
        cwd=caller,
        env={**os.environ, "SAGE_BIN": shutil.which("sage") or ""},
        capture_output=True,
        text=True,
        timeout=600,
    )

    if result.returncode != 0:
        raise RuntimeError("the native Sage pytest run itself failed: " + result.stdout + result.stderr)
    (history,) = (caller / ".ai-review-ci/sage/pytest-history").glob("*.jsonl")
    kinds = {json.loads(line).get("type") for line in history.read_text().splitlines()}
    assert {"engine-import", "collection", "fixture"} <= kinds, f"only {sorted(kinds)} recorded"
