import os
import subprocess
from pathlib import Path

import pytest

from tests.qc_native_workspace import native_dependency_workspace, write_package
from tests.test_justfiles import ROOT, run_just


@pytest.mark.parametrize("recipe", ["_pytest", "test-gh-boundary", "_pytest_with_coverage"])
def test_python_qc_uses_locked_workspace_dependencies(tmp_path: Path, recipe: str) -> None:
    project = tmp_path / "consumer"
    lock = native_dependency_workspace(project)
    tests = project / "tests"
    tests.mkdir()
    (tests / "test_workspace.py").write_text(
        "from importlib.metadata import version\n"
        "from importlib.util import find_spec\n"
        "import pytest\n"
        "from qc_child import VALUE\n"
        "from qc_local_proof import VALUE as SOURCE\n"
        "from qc_native_root import VALUE as ROOT\n\n"
        "@pytest.mark.gh_boundary\n"
        "def test_workspace_resolution():\n"
        "    assert VALUE == SOURCE == ROOT == 'locked local source'\n"
        "    assert version('qc-child') == version('qc-local-proof') == '1.2'\n"
        "    assert find_spec('qc_forbidden') is None\n"
    )
    result = run_just(
        ROOT / "justfiles" / "python.just", project, recipe,
        env=os.environ | {"UV_LOCKED": "1", "XDG_CACHE_HOME": str(tmp_path / "cache")},
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "1 passed" in output
    assert (project / "uv.lock").read_bytes() == lock
    if recipe == "_pytest_with_coverage":
        assert "Coverage XML report:" in output
        assert len(list((tmp_path / "cache").glob("quality-control/coverage/*/coverage.xml"))) == 1

def test_central_tool_cannot_replace_locked_dependency(tmp_path: Path) -> None:
    project = tmp_path / "consumer"
    lock = native_dependency_workspace(project)
    tool = tmp_path / "tool"
    write_package(tool, "qc-conflicting-tool", 'dependencies = ["qc-child==1.3"]\n')
    result = subprocess.run(
        ["bash", str(ROOT / "tool-artifacts/scripts/qc-python-environment.sh"), "project", str(tool)],
        cwd=project,
        env=os.environ | {"UV_LOCKED": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0, result.stdout + result.stderr
    assert "qc-child" in result.stderr and "1.3" in result.stderr, result.stderr
    assert (project / "uv.lock").read_bytes() == lock
    selected = subprocess.check_output(
        [
            str(project / ".venv/bin/python"), "-c",
            "from importlib.metadata import version; from importlib.util import find_spec; "
            "assert find_spec('qc_conflicting_tool') is None; print(version('qc-child'))",
        ],
        cwd=project,
        text=True,
    )
    assert selected.strip() == "1.2"
