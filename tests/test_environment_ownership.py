"""An isolated checkout cannot redirect a shared installation to its temporary source."""

import os
from pathlib import Path
import subprocess

import pytest

from tests.justfile_copy import copy_with_imports


@pytest.mark.parametrize("recipe", ["_prepare-test", "install-global-hooks", "install-repo-hooks", "test-host-boundary"])
def test_temporary_checkout_cannot_change_the_owners_environment(tmp_path: Path, recipe: str) -> None:
    checkout = tmp_path / "temporary"
    checkout.mkdir()
    copy_with_imports(Path(__file__).resolve().parents[1] / "justfile", checkout / "justfile")
    shared = tmp_path / "shared"
    (shared / "bin").mkdir(parents=True)
    (checkout / ".venv").symlink_to(shared, target_is_directory=True)
    for tool in (shared / "bin/python", shared / "bin/uv"):
        tool.write_text("#!/bin/sh\ntouch .venv/changed\nexit 91\n")
        tool.chmod(0o755)
    env = dict(os.environ, PATH=f"{shared}/bin:{os.environ['PATH']}", GIT_GLOBAL_HOOKS_DIR=str(tmp_path / "hooks"))
    result = subprocess.run(["just", recipe], cwd=checkout, env=env, text=True, capture_output=True, timeout=30)
    assert not (shared / "changed").exists()
    assert result.returncode != 0
    assert "shared .venv" in result.stderr


def test_preparation_keeps_the_active_project_environment_separate(tmp_path: Path) -> None:
    copy_with_imports(Path(__file__).resolve().parents[1] / "justfile", tmp_path / "justfile")
    uv = tmp_path / "uv"
    uv.write_text('#!/bin/sh\nprintf "%s" "$UV_PROJECT_ENVIRONMENT" > sync-target\n')
    uv.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", UV_PROJECT_ENVIRONMENT=str(tmp_path / "other"))
    subprocess.run(["just", "_prepare-test"], cwd=tmp_path, env=env, check=True, timeout=30)
    assert (tmp_path / "sync-target").read_text() == str(tmp_path / ".venv")
