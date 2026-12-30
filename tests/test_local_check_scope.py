"""The local hook reports which outgoing source it did and did not parse."""

import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from ai_review_ci import local_check
from tests.test_development_tiers import git

ROOT = Path(__file__).resolve().parents[1]


def test_lean_deadline_starts_after_previous_feedback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Earlier lint time must not reduce the Lean step's allowance; the tests run after Lean."""
    clock = [100.0]
    deadlines: list[float] = []
    monkeypatch.setattr(local_check, "commit_oid", lambda _: "base")
    monkeypatch.setattr(local_check, "diff_changes", lambda *args: [])
    monkeypatch.setattr(local_check.local_feedback, "budget", lambda: clock[0] + 60)

    def lint(*args: object) -> int:
        deadlines.append(args[-1])
        clock[0] += 25
        return 0

    def verify(*args: object) -> int:
        clock[0] += 20
        return 0

    def lean(*args: object) -> int:
        deadlines.append(args[-1])
        return 0

    monkeypatch.setattr(local_check.local_feedback, "lint", lint)
    monkeypatch.setattr(local_check.local_feedback, "verify", verify)
    monkeypatch.setattr(local_check.local_lean, "check", lean)
    with pytest.raises(SystemExit) as result:
        local_check.local_check(scope="push")
    assert result.value.code == 0
    assert deadlines == [160.0, 185.0]


@pytest.mark.parametrize("filename,body", [
    ("run", "#!/usr/bin/env python3\nif True print('bad')\n"),
    ("run", "#!/bin/sh\nif then\n"),
    ("run.sh", "#!/bin/sh\nif then\n"),
])
def test_extensionless_script_syntax_uses_staged_blob(
    tmp_path: Path, filename: str, body: str,
) -> None:
    git(tmp_path, "init", "-q")
    script = tmp_path / filename
    script.write_text(body)
    git(tmp_path, "add", filename)
    script.write_text("#!/bin/sh\nexit 0\n")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/local-check.py"), "staged"],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"Checked: {filename}" in result.stdout
    assert filename in result.stderr


def test_extensionless_python_enters_lint_with_original_filename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ai_review_ci import local_feedback
    from ai_review_ci.local_feedback import Change, Finding, Linter

    changes = [Change("runner", "runner", "index", None)]
    source = b"#!/usr/bin/env python3\nprint(undefined_name)\n"
    monkeypatch.setattr(local_feedback, "linters", lambda: [
        Linter((".py",), ["fake-linter"], lambda _: [
            Finding("new/runner.py", 2, "F821", "Undefined name")
        ])
    ])

    def fake_run(command: list[str], cwd: Path, deadline: float) -> tuple[int, str, str]:
        assert (cwd / "new" / "runner.py").read_bytes() == source
        return 0, "[]", ""

    monkeypatch.setattr(local_feedback, "run", fake_run)
    assert local_feedback.lint(changes, lambda path, version: source, 1000) == 1


@pytest.mark.parametrize("mode", ["staged", "push"])
@pytest.mark.parametrize("interface", ["script", "cli"])
def test_hook_reports_checked_and_unexamined_candidates(tmp_path: Path, mode: str, interface: str) -> None:
    git(tmp_path, "init", "-q")
    profile = shlex.quote(str(ROOT / "justfiles/python.just"))
    (tmp_path / "justfile").write_text(f"test-commit:\n    @just -f {profile} -d . test-commit\n")
    git(tmp_path, "add", "justfile")
    for name, content in {
        "good.py": "value = 3\n",
        "good.ts": "export const x = 1;\n",
        "bad.rs": "fn main(\n",
    }.items():
        (tmp_path / name).write_text(content)
        git(tmp_path, "add", "--", name)
    if mode == "push":
        git(tmp_path, "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "candidate")
    command = (
        [sys.executable, str(ROOT / "scripts/local-check.py"), mode] if interface == "script"
        else [sys.executable, "-m", "ai_review_ci.cli", "local-check", "--scope", mode]
    )
    result = subprocess.run(
        command,
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Checked: good.py" in result.stdout
    assert "Not checked (unsupported syntax): bad.rs" in result.stdout
    assert "good.ts" not in result.stdout
    assert "0 defect(s)" in result.stdout


@pytest.mark.parametrize("mode", ["staged", "push"])
def test_extensionless_shebang_uses_candidate_blob_not_worktree(tmp_path: Path, mode: str) -> None:
    git(tmp_path, "init", "-q")
    script = tmp_path / "command"
    script.write_text("#!/usr/bin/env python3\nvalue = 3\n")
    git(tmp_path, "add", "command")
    if mode == "push":
        git(tmp_path, "-c", "user.name=Test", "-c", "user.email=test@example.org",
            "-c", "core.hooksPath=/dev/null", "commit", "-qm", "candidate")
    script.write_text("#!/usr/bin/env python3\nvalue = (\n")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/local-check.py"), mode],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Checked: command" in result.stdout
    assert "0 syntax error(s)" in result.stdout
