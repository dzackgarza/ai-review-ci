"""The local hook reports which outgoing source it did and did not parse."""

import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_development_tiers import git

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("mode", ["staged", "push"])
@pytest.mark.parametrize("interface", ["script", "cli"])
def test_hook_reports_checked_and_unexamined_candidates(tmp_path: Path, mode: str, interface: str) -> None:
    git(tmp_path, "init", "-q")
    profile = shlex.quote(str(ROOT / "justfiles/python.just"))
    (tmp_path / "justfile").write_text(f"test-commit:\n    @just -f {profile} -d . test-commit\n")
    git(tmp_path, "add", "justfile")
    for name, content in {
        "good.py": "value = 3\n",
        "bad.ts": "export const x: =\n",
        "bad.rs": "fn main(\n",
    }.items():
        (tmp_path / name).write_text(content)
        git(tmp_path, "add", "--", name)
    if mode == "push":
        git(tmp_path, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "candidate")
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
    assert "Not checked (unsupported syntax): bad.ts" in result.stdout
    assert "Behavioral tests were not run" in result.stdout
