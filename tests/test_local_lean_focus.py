"""A downstream author can elaborate one edit without rebuilding or staging it."""

import subprocess
from pathlib import Path

import pytest

PROFILE = Path(__file__).resolve().parents[1] / "justfiles/lean.just"


def check(root: Path, *files: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["just", "-f", str(PROFILE), "-d", ".", "check-file", *files],
        cwd=root,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )


@pytest.mark.lean_boundary
def test_one_edit_against_prepared_imports(project: Path) -> None:
    """Read the edited file even when a sibling fails. Leave both compiled artifacts alone."""
    far = project / "Demo/Far.lean"
    artifacts = project / ".lake/build/lib/lean/Demo"
    before = {p: p.stat().st_mtime_ns for p in artifacts.glob("*.olean")}
    (project / "Demo.lean").write_text("import Demo.Far\n#guard 41 = 42\n")
    far.write_text("import Demo.Near\n#guard near = 3\n")
    valid = check(project, "Demo/Far.lean")
    assert valid.returncode == 0, valid.stdout + valid.stderr
    far.write_text("import Demo.Near\n#guard near = 4\n")
    invalid = check(project, "Demo/Far.lean")
    assert invalid.returncode == 1, invalid.stdout + invalid.stderr
    assert {p: p.stat().st_mtime_ns for p in artifacts.glob("*.olean")} == before

    far.write_text("import Demo.Near\n#guard near = 3\n")
    (project / "Demo/Base.lean").write_text("def base (n : Nat) : Nat := n + 2\n")
    stale = check(project, "Demo/Far.lean")
    assert stale.returncode == 3, stale.stdout + stale.stderr
    assert {p: p.stat().st_mtime_ns for p in artifacts.glob("*.olean")} == before


@pytest.mark.lean_boundary
def test_check_the_configuration_without_loading_its_packages(tmp_path: Path) -> None:
    """An edit to a package declaration is checkable before the project is prepared."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    config = tmp_path / "lakefile.lean"
    config.write_text('import Lake\nopen Lake DSL\npackage exampleProject\nrequire Dep from "../Dep"\n')
    good = check(tmp_path, config.name)
    assert good.returncode == 0, good.stdout + good.stderr
    config.write_text(config.read_text() + 'def revision : Nat := "bad"\n')
    bad = check(tmp_path, config.name)
    assert bad.returncode == 1, bad.stdout + bad.stderr
    assert not (tmp_path / ".lake").exists()


def test_refuse_a_batch_or_unprepared_dependencies(tmp_path: Path) -> None:
    """Missing locked inputs must fail before Lake can initialize a checkout."""
    root = tmp_path / "caller"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (tmp_path / "Elsewhere.lean").write_text("#guard 1 = 1\n")
    (root / "Lake.lean").symlink_to(tmp_path / "Elsewhere.lean")
    (root / "Notes.md").write_text("# Notes\n")
    (root / "Other.lean").write_text("def other := 1\n")
    (root / "*.lean").write_text("def wildcard := 1\n")
    (root / "Demo.lean").write_text("import Missing\n")
    (root / "lakefile.toml").write_text('name = "demo"\n[[require]]\nname = "Missing"\npath = "../Missing"\n')
    for selector in (".", "*.lean", "Notes.md", "Missing.lean", "Lake.lean", "../Elsewhere.lean"):
        bad = check(root, selector)
        assert bad.returncode == 2, (selector, bad.stdout, bad.stderr)
    assert check(root, "Demo.lean", "Other.lean").returncode != 0
    unprepared = check(root, "Demo.lean")
    assert unprepared.returncode == 2, unprepared.stdout + unprepared.stderr
    assert not (root / "lake-manifest.json").exists()
    assert not (root / ".lake").exists()


@pytest.mark.lean_boundary
def test_standalone_file_and_literal_selection(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    source = tmp_path / "One edit.lean"
    source.write_text("#guard 2 + 2 = 4\n")
    valid = check(tmp_path, source.name)
    assert valid.returncode == 0, valid.stdout + valid.stderr
    (tmp_path / "One*.lean").write_text(source.read_text())
    assert check(tmp_path, "One*.lean").returncode == 2
    source.write_text("#guard 2 + 2 = 5\n")
    invalid = check(tmp_path, source.name)
    assert invalid.returncode == 1, invalid.stdout + invalid.stderr
    assert "One edit.lean:1:" in invalid.stdout
