"""sage-docker-update refuses a home whose Sage volumes do not exist, before it reaches the container runtime."""

import os
from pathlib import Path
import subprocess

import pytest

from tests import sage_runtime


pytestmark = pytest.mark.host_boundary
ROOT = Path(__file__).resolve().parents[1]


def test_update_refuses_a_home_without_the_sage_volumes(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "gitclones").mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    state = sage_runtime.install(bin_dir, tmp_path / "runtime")
    launcher = home / "sage-docker-update"
    launcher.symlink_to(ROOT / "scripts" / "sage-docker")
    tree = home / ".local" / "share" / "docker" / "volumes" / "sage-tree" / "_data"

    result = subprocess.run(
        [str(launcher)], text=True, capture_output=True, check=False, timeout=60,
        env=dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}"),
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr == f"Missing Sage workspace {tree}/.git\n"
    assert sage_runtime.calls(state) == []
    assert not (home / ".local" / "share").exists()
    assert list((home / "gitclones").iterdir()) == []
