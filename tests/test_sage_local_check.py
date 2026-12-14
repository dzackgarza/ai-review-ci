"""Exercise the actual Sage preparser at the public Git syntax-gate boundary."""

import os
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree

import pytest

from tests.qc_native_workspace import native_dependency_workspace

SAGE_JUSTFILE = Path(__file__).resolve().parents[1] / "justfiles" / "sage.just"
VALID = "R.<x,y> = QQ[]\nraise RuntimeError('syntax check must not execute code')\n"
INVALID = "from sage.all import (\n    ZZ,\n"


def git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c",
         "user.email=test@example.com", "-c", "core.hooksPath=/dev/null", *args],
        env=env, text=True,
    ).strip()


@pytest.mark.sage_boundary
@pytest.mark.parametrize("mode", ["staged", "temporary-index", "outgoing"])
def test_sage_gate_checks_candidate_not_worktree(tmp_path: Path, mode: str) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "commit", "--allow-empty", "-qm", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    env = os.environ.copy()
    env.pop("AI_REVIEW_CI_PRE_PUSH_REMOTE", None)
    env.pop("GIT_INDEX_FILE", None)
    if mode == "temporary-index":
        env["GIT_INDEX_FILE"] = str(tmp_path / ".git" / "candidate-index")
        git(tmp_path, "read-tree", "HEAD", env=env)
    if mode == "outgoing":
        env["AI_REVIEW_CI_PRE_PUSH_REMOTE"] = "origin"
    tier = "test-push" if mode == "outgoing" else "test-commit"
    source = tmp_path / "witness with spaces.sage"
    other = tmp_path / "other.sage"
    other.write_text(VALID)

    def check(candidate: str, worktree: str) -> subprocess.CompletedProcess[str]:
        source.write_text(candidate)
        git(tmp_path, "add", source.name, other.name, env=env)
        refs = ""
        if mode == "outgoing":
            git(tmp_path, "commit", "-qm", "candidate", env=env)
            head = git(tmp_path, "rev-parse", "HEAD")
            refs = f"refs/heads/main {head} refs/heads/main {base}\n"
        source.write_text(worktree)
        return subprocess.run(
            ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", tier],
            cwd=tmp_path, env=env, input=refs, capture_output=True, text=True,
        )

    bad = check(INVALID, VALID)
    assert bad.returncode == 1, bad.stdout + bad.stderr
    assert source.name in bad.stderr
    assert "2 file(s) checked; 1 syntax error(s)" in bad.stdout
    assert "environment is unavailable" not in bad.stderr
    good = check(VALID, INVALID)
    assert good.returncode == 0, good.stdout + good.stderr
    assert "2 file(s) checked; 0 syntax error(s)" in good.stdout


@pytest.mark.sage_boundary
def test_sage_syntax_preparses_without_executing(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    source = tmp_path / "example.sage"
    source.write_text(VALID)
    git(tmp_path, "add", source.name)
    sage = shutil.which("sage")
    assert sage is not None
    env = os.environ | {"SAGE_BIN": sage}
    env.pop("SAGE_PYTHON_BIN", None)
    command = ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", "_sage-syntax"]
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    source.write_text("def broken(:\n")
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "SyntaxError" in result.stderr and source.name in result.stderr


def test_sage_gate_fails_if_configured_runtime_missing(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / "test.sage").write_text(VALID)
    git(tmp_path, "add", "test.sage")
    result = subprocess.run(
        ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", "test-commit"],
        cwd=tmp_path, env=os.environ | {"SAGE_BIN": str(tmp_path / "missing-sage")},
        capture_output=True, text=True,
    )
    assert result.returncode != 0, result.stdout
    assert "SAGE_BIN environment is unavailable" in result.stderr
    assert "0 file(s) checked; 0 syntax error(s); 1 file(s) not checked" in result.stdout


@pytest.mark.parametrize("tier", ["test-commit", "test-push"])
@pytest.mark.parametrize("launcher_status", [0, 1])
def test_sage_gate_distinguishes_unavailable_runtime_from_source_errors(
    tmp_path: Path, tier: str, launcher_status: int,
) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "commit", "--allow-empty", "-qm", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "valid.sage").write_text(VALID)
    (tmp_path / "valid.py").write_text("value = 1\n")
    git(tmp_path, "add", "valid.sage", "valid.py")
    launcher = tmp_path / "unavailable-sage"
    launcher.write_text(
        "#!/bin/sh\n"
        "echo 'editable Sage rebuild failed' >&2\n"
        f"exit {launcher_status}\n"
    )
    launcher.chmod(0o755)
    env = os.environ | {"SAGE_BIN": str(launcher)}
    env.pop("AI_REVIEW_CI_PRE_PUSH_REMOTE", None)
    refs = ""
    if tier == "test-push":
        git(tmp_path, "commit", "-qm", "candidate")
        head = git(tmp_path, "rev-parse", "HEAD")
        env["AI_REVIEW_CI_PRE_PUSH_REMOTE"] = "origin"
        refs = f"refs/heads/main {head} refs/heads/main {base}\n"
    result = subprocess.run(
        ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", tier],
        cwd=tmp_path, env=env, input=refs, capture_output=True, text=True,
    )
    assert result.returncode != 0, result.stdout + result.stderr
    assert "editable Sage rebuild failed" in result.stderr
    assert "SAGE_BIN environment is unavailable" in result.stderr
    assert "retry" in result.stderr.lower()
    assert "red-commit" not in result.stderr
    assert "Checked: valid.py" in result.stdout
    assert "Checked: valid.sage" not in result.stdout
    assert "Not checked (Sage runtime unavailable): valid.sage" in result.stdout
    assert "1 file(s) checked; 0 syntax error(s); 1 file(s) not checked" in result.stdout


@pytest.mark.sage_boundary
@pytest.mark.parametrize("mode", ["staged", "temporary-index", "outgoing"])
def test_native_grammar_highlight_data_is_not_executable_sage(tmp_path: Path, mode: str) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "commit", "--allow-empty", "-qm", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    env = os.environ.copy()
    env.pop("AI_REVIEW_CI_PRE_PUSH_REMOTE", None)
    env.pop("GIT_INDEX_FILE", None)
    if mode == "temporary-index":
        env["GIT_INDEX_FILE"] = str(tmp_path / ".git" / "candidate-index")
        git(tmp_path, "read-tree", "HEAD", env=env)
    if mode == "outgoing":
        env["AI_REVIEW_CI_PRE_PUSH_REMOTE"] = "origin"
    tier = "test-push" if mode == "outgoing" else "test-commit"
    manifest = tmp_path / "tree-sitter.json"
    valid_manifest = '{"grammars":[{"name":"sage","path":".","file-types":["sage"],"highlights":"queries/highlights.scm"}]}\n'
    invalid_manifest = '{"grammars":[]}\n'
    manifest.write_text(valid_manifest)
    fixture = tmp_path / "test/highlight/lazy_imports.sage"
    fixture.parent.mkdir(parents=True)
    fixture.write_text("lazy import lazy\n# <- keyword\n")
    grammar = tmp_path / "grammar.js"
    grammar.write_text('module.exports = grammar({name:"sage",rules:{source:$=>"lazy import lazy"}});\n')
    query = tmp_path / "queries/highlights.scm"
    query.parent.mkdir()
    query.write_text('(source) @keyword\n')
    source = tmp_path / "owned.sage"
    source.write_text(VALID)
    paths = [str(path.relative_to(tmp_path)) for path in (manifest, fixture, grammar, query, source)]

    def check(worktree_manifest: str) -> subprocess.CompletedProcess[str]:
        git(tmp_path, "add", *paths, env=env)
        refs = ""
        if mode == "outgoing":
            git(tmp_path, "commit", "-qm", "candidate", env=env)
            refs = f"refs/heads/main {git(tmp_path, 'rev-parse', 'HEAD')} refs/heads/main {base}\n"
        manifest.write_text(worktree_manifest)
        return subprocess.run(
            ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", tier],
            cwd=tmp_path, env=env, input=refs, capture_output=True, text=True,
        )

    result = check(invalid_manifest)
    assert result.returncode == 0, result.stdout + result.stderr
    manifest.write_text(valid_manifest)
    source.write_text(INVALID)
    result = check(invalid_manifest)
    assert result.returncode != 0
    assert source.name in result.stderr
    assert fixture.name not in result.stderr
    source.write_text(VALID)
    manifest.write_text(invalid_manifest)
    result = check(valid_manifest)
    assert result.returncode != 0
    assert fixture.name in result.stderr


@pytest.mark.sage_boundary
@pytest.mark.parametrize("layout", ["find", "named", "src", "root", "hatch", "package-dir"])
def test_sage_mypy_declared_package_layout(tmp_path: Path, layout: str) -> None:
    if layout == "find":
        alpha, beta = "components/a/alpha", "components/b/beta"
        metadata = '[tool.setuptools.packages.find]\nwhere = ["components/a", "components/b"]\n'
    elif layout == "named":
        alpha, beta = "lib/a", "lib/b"
        metadata = '[tool.setuptools]\npackages = ["alpha", "beta"]\npackage-dir = {alpha = "lib/a", beta = "lib/b"}\n'
    elif layout == "hatch":
        alpha, beta = "components/a/alpha", "components/b/beta"
        metadata = '[tool.hatch.build.targets.wheel]\npackages = ["components/a/alpha", "components/b/beta"]\n'
    elif layout == "package-dir":
        alpha, beta = "lib/alpha", "lib/beta"
        metadata = '[tool.setuptools]\npackages = ["alpha", "beta"]\npackage-dir = {"" = "lib"}\n'
    else:
        prefix = "src/" if layout == "src" else ""
        alpha, beta = prefix + "alpha", prefix + "beta"
        metadata = ""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "qc-layout"\nversion = "0.1.0"\nrequires-python = ">=3.14"\n' + metadata)
    for package in (alpha, beta):
        (tmp_path / package).mkdir(parents=True)
        (tmp_path / package / "__init__.sage").write_text("")
    (tmp_path / alpha / "names.sage").write_text('def name() -> str:\n    return "alpha"\n')
    (tmp_path / beta / "names.sage").write_text('from alpha.names import name\n\ndef qualified() -> str:\n    return name() + ".beta"\n')
    (tmp_path / beta / "consumer.py").write_text('from beta.names import qualified\n\nvalue: str = qualified()\n')
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "fixture")
    sage = shutil.which("sage")
    assert sage is not None
    env = os.environ | {"SAGE_BIN": sage, "QC_TIER": "ambient"}
    result = subprocess.run(
        ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", "_sage-mypy"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Success: no issues found" in result.stdout


@pytest.mark.sage_boundary
@pytest.mark.parametrize("mixed", [False, True], ids=["python-only", "mixed"])
def test_sage_mypy_excludes_imported_archive_diagnostics(tmp_path: Path, mixed: bool) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "qc-archive-proof"\nversion = "0.0.0"\n'
        '[tool.sage-mypy-category-plugin]\npackages = ["sage.categories.sets_cat"]\n'
    )
    archive = tmp_path / "computations" / "archives"
    archive.mkdir(parents=True)
    (archive.parent / "__init__.py").write_text("")
    (archive / "__init__.py").write_text("")
    historical = archive / "historical.py"
    archive_source = 'def historical() -> int:\n    return "archive debt"\n'
    historical.write_text(archive_source)
    historical_stub = archive / "interface.pyi"
    stub_source = 'archived_value: int = "archive stub debt"\n'
    historical_stub.write_text(stub_source)
    active = tmp_path / "active.py"
    active.write_text("def active() -> int:\n    return 1\n")
    caller = tmp_path / "caller.py"
    caller.write_text(
        "from computations.archives.historical import historical\n"
        "from computations.archives.interface import archived_value\n"
        "from active import active\n"
        "value: int = historical() + active() + archived_value\n"
    )
    if mixed:
        (tmp_path / "extra.sage").write_text("other: int = 1r\n")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "fixture")
    sage = shutil.which("sage")
    assert sage is not None
    env = os.environ | {"SAGE_BIN": sage, "QC_TIER": "ambient"}
    env.pop("SAGE_PYTHON_BIN", None)
    command = ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", "_sage-mypy"]

    clean = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300,
    )
    output = clean.stdout + clean.stderr
    assert clean.returncode == 0, output
    assert "Success: no issues found" in output
    assert historical.read_text() == archive_source
    assert historical_stub.read_text() == stub_source

    caller.write_text(
        caller.read_text() + "wrong: str = historical()\nwrong_stub: str = archived_value\n"
    )
    git(tmp_path, "add", "caller.py")
    if mixed:
        (tmp_path / "extra.sage").write_text("other: int = 2r\n")
        git(tmp_path, "add", "extra.sage")
    active.write_text('def active() -> int:\n    return "active debt"\n')
    broken = subprocess.run(
        command, cwd=tmp_path, env=env | {"QC_TIER": "development"},
        capture_output=True, text=True, timeout=300,
    )
    output = broken.stdout + broken.stderr
    assert broken.returncode != 0, output
    assert "active.py:2: error: Incompatible return value type" in output
    assert "caller.py:5: error: Incompatible types in assignment" in output
    assert "caller.py:6: error: Incompatible types in assignment" in output
    assert "historical.py:" not in output
    assert "interface.pyi:" not in output
    assert historical.read_text() == archive_source
    assert historical_stub.read_text() == stub_source


@pytest.mark.sage_boundary
def test_sage_mypy_preserves_startup_cell_projection(tmp_path: Path) -> None:
    fixture = Path(__file__).parent / "fixtures" / "sage_startup_mypy"
    shutil.copytree(fixture, tmp_path, dirs_exist_ok=True)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "fixture")
    sage = shutil.which("sage")
    assert sage is not None
    env = os.environ | {
        "SAGE_BIN": sage,
        "SAGE_STARTUP_FILE": str(tmp_path / "init.sage"),
        "QC_TIER": "ambient",
    }
    result = subprocess.run(
        ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", "_sage-mypy"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "ordinary.py:3: error: Incompatible return value type" in output, output
    assert "Found 1 error in 1 file (checked 3 source files)" in output, output


@pytest.mark.sage_boundary
def test_sage_coverage_collects_caller_modules(tmp_path: Path) -> None:
    project = tmp_path / "caller"
    project.mkdir()
    (project / "tests").mkdir()
    (project / "engine.py").write_text(
        "from sage.all import ZZ\n\ndef factor_twelve():\n    return list(ZZ(12).factor())\n"
    )
    test_file = project / "tests" / "test_engine.sage"
    test_file.write_text(
        "from engine import factor_twelve\n\ndef test_factorization():\n"
        "    assert factor_twelve() == [(2, 2), (3, 1)]\n"
    )
    git(project, "init", "-q")
    git(project, "add", ".")
    git(project, "commit", "-qm", "fixture")
    sage = shutil.which("sage")
    assert sage is not None
    cache = tmp_path / "cache"
    env = os.environ | {"SAGE_BIN": sage, "XDG_CACHE_HOME": str(cache), "QC_TIER": "ambient"}
    env.pop("PYTHONPATH", None)
    env.pop("SAGE_PYTHON_BIN", None)
    for recipe in ("_sage-pytest", "_sage-pytest-coverage"):
        result = subprocess.run(
            ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", recipe],
            cwd=project, env=env, capture_output=True, text=True, timeout=180,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "1 passed" in result.stdout

    reports = list(cache.glob("quality-control/coverage/*/coverage.xml"))
    assert len(reports) == 1
    classes = ElementTree.parse(reports[0]).findall(".//class[@filename='engine.py']")
    assert len(classes) == 1
    lines = classes[0].findall("./lines/line")
    assert lines
    assert all(int(line.attrib["hits"]) > 0 for line in lines)

    test_file.write_text(test_file.read_text().replace("(3, 1)", "(5, 1)"))
    for recipe in ("_sage-pytest", "_sage-pytest-coverage"):
        result = subprocess.run(
            ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", recipe],
            cwd=project, env=env, capture_output=True, text=True, timeout=180,
        )
        output = result.stdout + result.stderr
        assert result.returncode != 0, output
        assert "FAILED tests/test_engine.sage::test_factorization" in output, output


@pytest.mark.sage_boundary
def test_sage_mypy_configured_category_plugin(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "sage-launch-proof"\nversion = "0.0.0"\n'
        '[tool.sage-mypy-category-plugin]\npackages = ["sage.categories.sets_cat"]\n'
    )
    source = tmp_path / "example.py"
    source.write_text("value: int = 1\n")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "fixture")
    sage = shutil.which("sage")
    assert sage is not None
    env = os.environ | {"SAGE_BIN": sage, "QC_TIER": "ambient"}
    env.pop("SAGE_PYTHON_BIN", None)
    command = ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", "_sage-mypy"]
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Success: no issues found" in result.stdout
    source.write_text('value: int = "wrong"\n')
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300)
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "example.py:1: error: Incompatible types in assignment" in output, output
    assert "[assignment]" in output, output
    assert "ERROR: Sage mypy failed (exit 1)" in output, output


@pytest.mark.sage_boundary
@pytest.mark.parametrize("layout", ["src", "root"])
def test_sage_mypy_projects_current_snapshot_resources(tmp_path: Path, layout: str) -> None:
    project = tmp_path / "caller"
    root = project / "src" if layout == "src" else project
    package = root / "snapshot_category"
    package.mkdir(parents=True)
    (package / "units.txt").write_text("snapshot sets\n")
    (package / "__init__.py").write_text(
        'from importlib.resources import files\n'
        'from sage.categories.category_singleton import Category_singleton\n'
        'from sage.categories.sets_cat import Sets\n'
        'from sage.categories.category import Category\n\n'
        'UNIT = files(__package__).joinpath("units.txt").read_text().strip()\n'
        'assert UNIT == "snapshot sets"\n\n'
        'class SnapshotSets(Category_singleton):\n'
        '    def super_categories(self) -> list[Category]:\n'
        '        return [Sets()]\n'
        '    def _repr_object_names(self) -> str:\n'
        '        return UNIT\n'
    )
    ambient = tmp_path / "ambient"
    ambient_package = ambient / package.name
    ambient_package.mkdir(parents=True)
    (ambient_package / "__init__.py").write_text('raise RuntimeError("stale category imported")\n')
    (project / "pyproject.toml").write_text(
        '[project]\nname = "sage-snapshot-proof"\nversion = "0.0.0"\n'
        '[tool.sage-mypy-category-plugin]\npackages = ["snapshot_category"]\n'
    )
    source = project / "example.sage"
    source.write_text("value: int = int(1)\n")
    git(project, "init", "-q")
    git(project, "add", ".")
    git(project, "commit", "-qm", "fixture")
    sage = shutil.which("sage")
    assert sage is not None
    env = os.environ | {"SAGE_BIN": sage, "QC_TIER": "ambient", "PYTHONPATH": str(ambient)}
    env.pop("SAGE_PYTHON_BIN", None)
    command = ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", "_sage-mypy"]
    result = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Success: no issues found" in result.stdout
    source.write_text('value: int = "wrong"\n')
    result = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True, timeout=300)
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "error: Incompatible types in assignment" in output, output
    assert "[assignment]" in output, output
    assert "ERROR: Sage mypy failed (exit 1)" in output, output

@pytest.mark.sage_boundary
def test_sage_mypy_uses_native_locked_group_overlay(tmp_path: Path) -> None:
    project = tmp_path / "consumer"
    lock = native_dependency_workspace(project, sage_runtime=True)
    (project / ".gitignore").write_text("/packages/\n/vendor/\n/.venv/\n")
    source = project / "consumer.sage"
    source.write_text(
        "from qc_child import VALUE\n"
        "from qc_local_proof import VALUE as SOURCE\n"
        "from qc_forbidden import VALUE as FORBIDDEN  # type: ignore[import-not-found]\n"
        "from qc_runtime import VALUE as RUNTIME  # type: ignore[import-not-found]\n"
        "\ndef combined() -> str:\n    return VALUE + SOURCE\n"
    )
    git(project, "init", "-q")
    git(project, "add", ".")
    git(project, "commit", "-qm", "locked Sage group fixture")
    sage = shutil.which("sage")
    assert sage is not None
    result = subprocess.run(
        ["just", "-f", str(SAGE_JUSTFILE), "-d", ".", "_sage-mypy"],
        cwd=project,
        env=os.environ | {"SAGE_BIN": sage, "QC_TIER": "ambient", "UV_LOCKED": "1"},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Success: no issues found" in result.stdout
    assert (project / "uv.lock").read_bytes() == lock
    assert not (project / ".venv").exists(), "Sage must use the disposable native overlay"
