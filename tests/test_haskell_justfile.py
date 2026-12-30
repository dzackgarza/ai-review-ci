"""Focused regression for the Haskell Justfile's local gate boundary."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ai_review_ci.haskell_toolchain import REQUIRED
from tests.test_development_tiers import git

ROOT = Path(__file__).resolve().parents[1]
JUSTFILE = ROOT / "justfiles" / "haskell.just"
FIXTURE = ROOT / "tests" / "fixtures" / "haskell-qc"
TOOL = """#!/bin/sh
case "$*" in
    --version | --numeric-version | check | "-e (1 + 1 :: Int)" | "field base import-dirs") echo "Universal Ctags" ;;
    *) echo "$0 $*" >>"$FORBIDDEN_TOOL_LOG"; exit 97 ;;
esac
"""


def test_haskell_hooks_check_only_the_git_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hook may ask a tool whether it works; a build, a test run or a lint belongs to CI."""
    caller = tmp_path / "caller with spaces"
    shutil.copytree(FIXTURE, caller)
    git(caller, "init", "-q")
    git(caller, "config", "core.hooksPath", "/dev/null")
    git(caller, "config", "user.name", "Fixture")
    git(caller, "config", "user.email", "fixture@example.invalid")
    tools = tmp_path / "tools"
    tools.mkdir()
    invoked = tmp_path / "unexpected-tool"
    for tool in ("cabal", *REQUIRED):
        path = tools / tool
        path.write_text(TOOL)
        path.chmod(0o755)
    monkeypatch.setenv("FORBIDDEN_TOOL_LOG", str(invoked))
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("AI_REVIEW_CI_PRE_PUSH_REMOTE", raising=False)

    def gate(recipe: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["just", "-f", str(JUSTFILE), "-d", ".", recipe],
            cwd=caller, capture_output=True, text=True, check=False,
        )

    config = caller / "fixture.toml"
    config.write_text("valid = true\n")
    git(caller, "add", ".")
    config.write_text("broken =\n")
    result = gate("test-commit")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Checked: fixture.toml" in result.stdout
    git(caller, "commit", "-qm", "valid candidate")
    result = gate("test-push")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Checked: fixture.toml" in result.stdout
    assert "Not checked (unsupported syntax): app/Main.hs" in result.stdout

    git(caller, "add", "fixture.toml")
    config.write_text("valid = true\n")
    result = gate("test-commit")
    assert result.returncode == 1
    assert "fixture.toml" in result.stderr
    git(caller, "commit", "-qm", "invalid candidate")
    result = gate("test-push")
    assert result.returncode == 1
    assert "fixture.toml" in result.stderr
    assert not invoked.exists()
