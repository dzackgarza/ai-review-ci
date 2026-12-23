import os
import subprocess
from pathlib import Path

import pytest

from tests.test_justfiles import ROOT, run_just


def write_package(path: Path, name: str, extra_metadata: str = "") -> None:
    package = path / name.replace("-", "_")
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('VALUE: str = "locked local source"\n')
    (package / "py.typed").touch()
    (path / "pyproject.toml").write_text(
        f'[project]\nname = "{name}"\nversion = "1.2"\nrequires-python = ">=3.11"\n'
        + extra_metadata
        + '\n[build-system]\nrequires = ["setuptools"]\nbuild-backend = "setuptools.build_meta"\n'
    )


def native_dependency_workspace(project: Path) -> bytes:
    write_package(
        project,
        "qc-native-root",
        '\n[dependency-groups]\n'
        'base = ["qc-child[check]>=1,<2", "qc-forbidden; python_version < \'0\'"]\n'
        'dev = [{include-group = "base"}]\n'
        '\n[tool.uv.sources]\n'
        'qc-child = { workspace = true }\n'
        'qc-forbidden = { workspace = true }\n'
        'qc-local-proof = { path = "vendor/proof" }\n'
        '\n[tool.uv.workspace]\nmembers = ["packages/*"]\nexclude = ["packages/excluded"]\n'
        '\n[tool.setuptools]\npackages = ["qc_native_root"]\n'
        '\n[tool.pytest.ini_options]\nmarkers = ["gh_boundary: dependency boundary"]\n',
    )
    write_package(
        project / "packages" / "child",
        "qc-child",
        '\n[project.optional-dependencies]\ncheck = ["qc-local-proof==1.2"]\n',
    )
    write_package(project / "packages" / "forbidden", "qc-forbidden")
    write_package(project / "vendor" / "proof", "qc-local-proof")
    (project / "packages" / "excluded").mkdir()
    result = subprocess.run(
        ["uv", "lock", "--no-build"], cwd=project, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return (project / "uv.lock").read_bytes()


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
