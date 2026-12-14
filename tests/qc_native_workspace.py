"""Real native uv workspace used by Python and Sage QC boundary tests."""

import subprocess
from pathlib import Path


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


def native_dependency_workspace(project: Path, *, sage_runtime: bool = False) -> bytes:
    write_package(
        project,
        "qc-native-root",
        ('dependencies = ["qc-runtime==1.2"]\n' if sage_runtime else "")
        + '\n[dependency-groups]\n'
        'base = ["qc-child[check]>=1,<2", "qc-forbidden; python_version < \'0\'"]\n'
        'dev = [{include-group = "base"}]\n'
        '\n[tool.uv.sources]\n'
        'qc-child = { workspace = true }\n'
        'qc-forbidden = { workspace = true }\n'
        'qc-local-proof = { path = "vendor/proof" }\n'
        + ('qc-runtime = { path = "vendor/runtime" }\n' if sage_runtime else "")
        + '\n[tool.uv.workspace]\nmembers = ["packages/*"]\nexclude = ["packages/excluded"]\n'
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
    if sage_runtime:
        write_package(project / "vendor" / "runtime", "qc-runtime")
    (project / "packages" / "excluded").mkdir()
    result = subprocess.run(
        ["uv", "lock", "--no-build"], cwd=project, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return (project / "uv.lock").read_bytes()
