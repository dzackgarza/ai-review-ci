"""A prepared editable environment must import the staged src-layout package."""

import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_red_commit import ROOT, _git, _red_commit, _stage_test
from tests.test_red_commit import repo as repo_fixture

repo = repo_fixture


def test_editable_src_layout_proof_uses_staged_package(repo: Path) -> None:
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(repo / ".venv")], check=True, capture_output=True)
    python = repo / ".venv/bin/python"
    packages = Path(subprocess.check_output(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True,
    ).strip())
    (packages / "prepared.pth").write_text(f"{Path(pytest.__file__).resolve().parents[1]}\n{repo / 'src'}\n")
    source = repo / "src/calculation.py"
    source.parent.mkdir()
    red = "def add(left, right):\n    return left - right\n"
    green = "def add(left, right):\n    return left + right\n"
    source.write_text(red)
    _stage_test(repo, "from calculation import add\n\ndef test_addition():\n    assert add(2, 3) == 5\n")
    _git(repo, "add", "src/calculation.py")
    source.write_text(green)
    control = subprocess.run(
        [str(python), "-m", "pytest", "-q", "test_red.py", "--junitxml=.git/source.xml"],
        cwd=repo, capture_output=True, text=True,
    )
    assert control.returncode == 0, control.stdout + control.stderr
    command = shlex.join(["python3", str(ROOT / "scripts/test-focus.py"), "--runner", "pytest", "--file", "test_red.py"])
    result = _red_commit(repo, "--issue", "222", "-m", "staged src proof", "--test-command", command)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(repo, "show", "HEAD:src/calculation.py").stdout == red
    assert source.read_text() == green
