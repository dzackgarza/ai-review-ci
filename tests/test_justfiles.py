from contextlib import chdir, contextmanager
import hashlib
import json
import os
import pathlib
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import time
import tempfile
from threading import Event, Thread
import tomllib
import zipfile
from typing import Any, Iterator

import pytest
import yaml
from pydantic import TypeAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
TRIAGE_MARKER = "QC FAILURE"
LINT_STAGED_CONFIG = TypeAdapter(dict[str, list[str]])


@pytest.fixture(autouse=True)
def private_recipe_failure_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Private-recipe tests exercise CI-style directives unless overridden."""
    monkeypatch.setenv("AI_REVIEW_CI_FAILURE_MODE", "triage")
    monkeypatch.delenv("DIFF_COVER_BASE", raising=False)
    monkeypatch.delenv("QC_TIER", raising=False)


def run_just(
    justfile: pathlib.Path,
    workdir: pathlib.Path,
    recipe: str,
    *,
    env: dict[str, str] | None = None,
    bridge_directory: pathlib.Path | None = None,
    bridge_readonly: bool = True,
) -> subprocess.CompletedProcess[str]:
    prefix = []
    if bridge_directory is not None:
        prefix = ["bwrap", "--bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/run"]
        resolver = pathlib.Path("/etc/resolv.conf").resolve(strict=True)
        if resolver.is_relative_to("/run"):
            prefix.extend(["--ro-bind", str(resolver), str(resolver)])
        prefix.extend([
            "--ro-bind" if bridge_readonly else "--bind", str(bridge_directory), "/run/ai-review-ci", "--",
        ])
    return subprocess.run(
        [
            *prefix, "just",
            "--justfile",
            str(justfile),
            "-d",
            str(workdir),
            recipe,
        ],
        cwd=workdir,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


@contextmanager
def native_build_host(tmp_path: pathlib.Path, env: dict[str, str], *, image_runtime: bool = False) -> Iterator[tuple[pathlib.Path, pathlib.Path]]:
    directory = pathlib.Path(tempfile.mkdtemp(prefix="native-build-host-", dir=tmp_path.parent))
    endpoint = directory / "endpoint"
    endpoint.mkdir()
    scratch = directory / "scratch"
    scratch.mkdir()
    log = directory / "host.log"
    host_script = ROOT / "tool-artifacts" / "scripts" / "aislop_build_host.py"
    image_args = []
    if image_runtime:
        python = subprocess.check_output(["uv", "python", "find", "3.14"], cwd=ROOT, env=env, text=True).strip()
        network = directory / "network"
        network.mkdir()
        for name in ("resolv.conf", "hosts"):
            shutil.copyfile(pathlib.Path("/etc") / name, network / name)
        image_args = ["--image-rootfs", "/", "--image-python", str(pathlib.Path(python).resolve()),
                      "--image-uv", str(pathlib.Path(shutil.which("uv")).resolve()),
                      "--image-network-directory", str(network)]
    with log.open("w") as host_log:
        host = subprocess.Popen(
            ["uv", "run", "--no-project", "--python", "3.14", "--with", "packaging", "--with", "tomli-w",
             "python", str(host_script), "--endpoint-directory", str(endpoint), "--scratch-root", str(scratch), *image_args],
            cwd=ROOT, env=env, stdout=host_log, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 30
            while not (endpoint / "native-build.sock").exists() and host.poll() is None and time.monotonic() < deadline:
                time.sleep(0.1)
            assert (endpoint / "native-build.sock").is_socket(), log.read_text()
            yield endpoint, log
        finally:
            host.terminate()
            host.wait(timeout=30)


def native_bridge_scan(tmp_path: pathlib.Path, project: pathlib.Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    with native_build_host(tmp_path, env) as (endpoint, log):
        result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env, bridge_directory=endpoint)
    assert re.search(r"native-build environments [0-9a-f]{64} complete", log.read_text()), log.read_text() + result.stdout + result.stderr
    return result


def path_with_only(tmp_path: pathlib.Path, *commands: str) -> str:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for command in commands:
        target = shutil.which(command)
        assert target is not None, f"required command missing for test setup: {command}"
        (bin_dir / command).symlink_to(target)
    return str(bin_dir)


def run_git(workdir: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for key in (
        "GIT_DIR",
        "GIT_INDEX_FILE",
        "GIT_WORK_TREE",
        "GIT_PREFIX",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
    ):
        env.pop(key, None)
    return subprocess.run(
        ["git", "-C", str(workdir), *args],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def init_git_repo(project: pathlib.Path) -> None:
    assert run_git(project, "init").returncode == 0
    assert run_git(project, "config", "user.email", "test@example.invalid").returncode == 0
    assert run_git(project, "config", "user.name", "Test User").returncode == 0


def commit_without_hooks(project: pathlib.Path, message: str) -> None:
    result = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", message)
    assert result.returncode == 0, result.stdout + result.stderr


def top_level_skill_dirs() -> list[pathlib.Path]:
    return sorted(path for path in (ROOT / "skills").iterdir() if path.is_dir() and (path / "SKILL.md").is_file())


def test_install_skills_symlinks_every_top_level_skill(tmp_path: pathlib.Path) -> None:
    skills_dir = tmp_path / "skills-hub"
    env = os.environ.copy()
    env["AI_SKILLS_DIR"] = str(skills_dir)

    result = run_just(ROOT / "justfile", ROOT, "install-skills", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    expected_skills = top_level_skill_dirs()
    assert expected_skills
    assert sorted(path.name for path in skills_dir.iterdir()) == [path.name for path in expected_skills]
    for source in expected_skills:
        target = skills_dir / source.name
        assert target.is_symlink(), f"{target} should be a symlink"
        assert target.resolve() == source.resolve()


def test_install_skills_requires_ai_skills_dir(tmp_path: pathlib.Path) -> None:
    env = os.environ.copy()
    env.pop("AI_SKILLS_DIR", None)

    result = run_just(ROOT / "justfile", tmp_path, "install-skills", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "AI_SKILLS_DIR must be set" in output


def test_install_skills_refuses_to_replace_non_symlink(tmp_path: pathlib.Path) -> None:
    skills_dir = tmp_path / "skills-hub"
    blocking_skill = top_level_skill_dirs()[0]
    blocking_target = skills_dir / blocking_skill.name
    blocking_target.mkdir(parents=True)
    env = os.environ.copy()
    env["AI_SKILLS_DIR"] = str(skills_dir)

    result = run_just(ROOT / "justfile", ROOT, "install-skills", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "refusing to replace non-symlink skill" in output
    assert blocking_target.is_dir()
    assert not blocking_target.is_symlink()


def test_install_skills_prunes_only_deleted_owned_links(tmp_path: pathlib.Path) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    justfile = checkout / "justfile"
    shutil.copyfile(ROOT / "justfile", justfile)
    source = checkout / "skills"
    source.mkdir()
    deleted = source / "deleted"
    retained = source / "retained"
    for skill in (deleted, retained):
        skill.mkdir()
        (skill / "SKILL.md").write_text("# Skill\n")

    hub = tmp_path / "skills-hub"
    env = os.environ.copy()
    env["AI_SKILLS_DIR"] = str(hub)
    result = run_just(justfile, checkout, "install-skills", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (hub / "deleted").resolve(strict=True) == deleted

    relative = hub / ".relative"
    relative.symlink_to(os.path.relpath(deleted, hub))
    external = checkout / "skills-other" / "missing"
    foreign = hub / "foreign"
    foreign.symlink_to(external)
    relative_foreign = hub / ".foreign"
    relative_foreign.symlink_to(os.path.relpath(external, hub))
    ordinary = hub / "ordinary"
    ordinary.write_text("keep this file")
    directory = hub / "directory"
    directory.mkdir()
    shutil.rmtree(deleted)

    result = run_just(justfile, checkout, "install-skills", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (hub / "deleted").is_symlink()
    assert not relative.is_symlink()
    assert (hub / "retained").resolve(strict=True) == retained
    assert foreign.readlink() == external
    assert relative_foreign.readlink() == pathlib.Path(os.path.relpath(external, hub))
    assert ordinary.read_text() == "keep this file"
    assert directory.is_dir() and not directory.is_symlink()

    shutil.rmtree(retained)
    for _ in range(2):
        result = run_just(justfile, checkout, "install-skills", env=env)
        assert result.returncode == 0, result.stdout + result.stderr
        assert set(hub.iterdir()) == {foreign, relative_foreign, ordinary, directory}


@pytest.mark.parametrize("exists", [True, False])
def test_install_skills_preserves_foreign_link_on_name_collision(tmp_path: pathlib.Path, exists: bool) -> None:
    checkout = tmp_path / "checkout"
    source = checkout / "skills" / "shared-name"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("# Skill\n")
    justfile = checkout / "justfile"
    shutil.copyfile(ROOT / "justfile", justfile)
    hub = tmp_path / "skills-hub"
    hub.mkdir()
    foreign = hub / source.name
    outside = tmp_path / "external-skill"
    if exists:
        outside.mkdir()
    foreign.symlink_to(outside)
    env = os.environ.copy()
    env["AI_SKILLS_DIR"] = str(hub)

    result = run_just(justfile, checkout, "install-skills", env=env)
    assert result.returncode != 0, result.stdout + result.stderr
    assert foreign.readlink() == outside
    assert "refusing to replace" in result.stdout + result.stderr


def project_with_sage_file(tmp_path: pathlib.Path) -> pathlib.Path:
    project = tmp_path / "sage-project"
    project.mkdir()
    (project / "example.sage").write_text("x = 1\n")
    return project


def python_mypy_workspace_fixture(tmp_path: pathlib.Path, member_pattern: str) -> pathlib.Path:
    project = tmp_path / "python-mypy-workspace"
    member = project / "native" / "homotopy-python"
    (project / "src" / "fixture_app").mkdir(parents=True)
    (member / "src" / "sage_categories_homotopy").mkdir(parents=True)
    (project / "src" / "fixture_app" / "__init__.py").write_text("from sage_categories_homotopy import answer\n\ndef value() -> int:\n    return answer()\n")
    (member / "src" / "sage_categories_homotopy" / "__init__.py").write_text("def answer() -> int:\n    return 1\n")
    (member / "src" / "sage_categories_homotopy" / "py.typed").write_text("")
    (member / "pyproject.toml").write_text(
        "[project]\n"
        'name = "sage-categories-homotopy"\n'
        'version = "0.0.0"\n'
        'requires-python = ">=3.14"\n\n'
        "[build-system]\n"
        'requires = ["hatchling"]\n'
        'build-backend = "hatchling.build"\n\n'
        "[tool.hatch.build.targets.wheel]\n"
        'packages = ["src/sage_categories_homotopy"]\n'
    )
    (project / "pyproject.toml").write_text(
        "[project]\n"
        'name = "python-mypy-workspace-fixture"\n'
        'version = "0.0.0"\n'
        'requires-python = ">=3.14"\n\n'
        "[dependency-groups]\n"
        'dev = ["sage-categories-homotopy"]\n\n'
        "[tool.uv.sources]\n"
        "sage-categories-homotopy = { workspace = true }\n\n"
        "[tool.uv.workspace]\n"
        f'members = ["{member_pattern}"]\n\n'
        "[build-system]\n"
        'requires = ["hatchling"]\n'
        'build-backend = "hatchling.build"\n\n'
        "[tool.hatch.build.targets.wheel]\n"
        'packages = ["src/fixture_app"]\n'
    )
    init_git_repo(project)
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "baseline")
    source = project / "src" / "fixture_app" / "__init__.py"
    source.write_text("from sage_categories_homotopy import answer\n\ndef value() -> int:\n    return answer() + 1\n")
    assert run_git(project, "add", str(source.relative_to(project))).returncode == 0
    return project


@pytest.mark.parametrize("member_pattern", ["native/homotopy-python", "native/*"])
def test_python_mypy_honors_target_uv_workspace(tmp_path: pathlib.Path, member_pattern: str) -> None:
    project = python_mypy_workspace_fixture(tmp_path, member_pattern)

    report = tmp_path / "workspace-report"
    env = {**os.environ, "QC_TRIAGE_DIR": str(report), "QC_ENFORCEMENT": "none"}
    result = run_just(ROOT / "justfiles" / "python.just", project, "test-ci", env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    checks = json.loads((report / "results.json").read_text())["checks"]
    typed = next(check for check in checks if check["id"] == "python-types")
    output = (report / "python-types.log").read_text()
    assert typed["status"] == "passed", output
    assert typed["exit_code"] == 0, output
    assert "Success: no issues found" in output


def test_mypy_resolution_failure_is_not_reported_as_type_errors(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "broken-mypy-project"
    (project / "src" / "broken_fixture").mkdir(parents=True)
    (project / "src" / "broken_fixture" / "__init__.py").write_text("def value() -> int:\n    return 1\n")
    (project / "pyproject.toml").write_text(
        "[project]\n"
        'name = "broken-mypy-project"\n'
        'version = "0.0.0"\n'
        'requires-python = ">=3.14"\n\n'
        "[dependency-groups]\n"
        'dev = ["ai-review-ci-package-that-does-not-exist-anywhere"]\n\n'
        "[build-system]\n"
        'requires = ["hatchling"]\n'
        'build-backend = "hatchling.build"\n\n'
        "[tool.hatch.build.targets.wheel]\n"
        'packages = ["src/broken_fixture"]\n'
    )
    init_git_repo(project)
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "baseline")
    source = project / "src" / "broken_fixture" / "__init__.py"
    source.write_text("def value() -> int:\n    return 2\n")
    assert run_git(project, "add", str(source.relative_to(project))).returncode == 0

    report = tmp_path / "resolver-report"
    env = {**os.environ, "QC_TRIAGE_DIR": str(report), "QC_ENFORCEMENT": "none"}
    result = run_just(ROOT / "justfiles" / "python.just", project, "test-ci", env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    checks = json.loads((report / "results.json").read_text())["checks"]
    typed = next(check for check in checks if check["id"] == "python-types")
    output = (report / "python-types.log").read_text()
    assert typed["status"] == "failed", output
    assert typed["exit_code"] != 0, output
    assert "ai-review-ci-package-that-does-not-exist-anywhere" in output
    assert "mypy environment setup failed before type checking" in output
    assert "mypy found type errors in project code" not in output


def test_lean_push_gate_compiles_nothing(tmp_path: pathlib.Path) -> None:
    """Lean compilation belongs to CI; the push tier only scans sources."""
    project = tmp_path / "lean-project"
    project.mkdir()

    result = subprocess.run(
        ["just", "--dry-run", "--justfile", str(ROOT / "justfiles" / "lean.just"), "-d", str(project), "test-push"],
        capture_output=True,
        text=True,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert re.search(r"\blake\s+(?:build|exe)\b", output) is None, output
    assert "_lean-axiom-audit" not in output


def test_lean_ci_gate_propagates_target_axiom_audit_failure(tmp_path: pathlib.Path) -> None:
    """The shared gate must run the target's explicit audit command at its root."""
    project = tmp_path / "lean-project"
    project.mkdir()
    (project / "lakefile.toml").write_text('name = "fixture"\n')
    (project / "lean-toolchain").write_text("leanprover/lean4:v4.32.0\n")
    (project / "justfile").write_text(
        "_lean-axiom-audit:\n"
        "    #!/usr/bin/env bash\n"
        "    set -euo pipefail\n"
        '    test "$(pwd -P)" = "$PWD"\n'
        "    echo target axiom audit rejected a nonstandard dependency >&2\n"
        "    exit 1\n"
    )

    result = run_just(ROOT / "justfiles" / "lean.just", project, "lean-axiom-audit")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "target axiom audit rejected a nonstandard dependency" in output


def test_lean_ci_gate_runs_target_axiom_audit_at_target_root(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "lean-project"
    project.mkdir()
    (project / "justfile").write_text('_lean-axiom-audit:\n    #!/usr/bin/env bash\n    set -euo pipefail\n    test "$(pwd -P)" = "$PWD"\n    echo target axiom audit passed\n')

    result = run_just(ROOT / "justfiles" / "lean.just", project, "lean-axiom-audit")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "target axiom audit passed" in output


def test_lean_no_sorry_flags_sorry_in_tracked_sources(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "lean-project"
    project.mkdir()
    (project / "Broken.lean").write_text("theorem broken : True := by sorry\n")

    result = run_just(ROOT / "justfiles" / "lean.just", project, "lean-no-sorry")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "sorry" in output


def test_lean_no_sorry_passes_clean_sources_and_excludes_quarantine(tmp_path: pathlib.Path) -> None:
    """Conjecture-quarantine files are outside the library and outside the scan."""
    project = tmp_path / "lean-project"
    project.mkdir()
    (project / "Clean.lean").write_text("theorem fine : True := trivial\n")
    (project / "torelli.conjecture.lean").write_text("theorem later : True := by sorry\n")

    result = run_just(ROOT / "justfiles" / "lean.just", project, "lean-no-sorry")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "No sorry declarations" in output


def test_lean_no_sorry_ignores_comments_and_strings_but_not_terms(tmp_path: pathlib.Path) -> None:
    """A `sorry` in a docstring, comment, or message string is not a proof term."""
    project = tmp_path / "lean-project"
    project.mkdir()
    (project / "Words.lean").write_text(
        "/-- Fails on a proof with `sorry`. /- nested sorry -/ -/\n"
        'def check : IO Unit := throw (IO.userError "proved with `sorry` \\" sorry")\n'
        "def quote : Char := '\"'  -- sorry\n"
        'def raw : String := r#"sorry " sorry"#\n'
        "def sorry' : Nat := 0\n"
    )

    clean = run_just(ROOT / "justfiles" / "lean.just", project, "lean-no-sorry")
    assert clean.returncode == 0, clean.stdout + clean.stderr

    (project / "Term.lean").write_text("def quote : Char := '\"'\ntheorem t : True := by sorry\n")
    dirty = run_just(ROOT / "justfiles" / "lean.just", project, "lean-no-sorry")
    output = dirty.stdout + dirty.stderr
    assert dirty.returncode != 0, output
    assert "Term.lean:2:" in output
    assert "Words.lean" not in output


@pytest.mark.parametrize("recipe", ["lean-no-sorry", "lean-qc"])
@pytest.mark.parametrize("proof", ["trivial", "sorry"])
def test_lean_no_sorry_fails_when_rg_cannot_run(
    tmp_path: pathlib.Path,
    recipe: str,
    proof: str,
) -> None:
    """Both public routes require ripgrep even outside the hosted workflow (#361)."""
    project = tmp_path / "lean-project"
    project.mkdir()
    (project / "Example.lean").write_text(f"theorem example : True := by {proof}\n")
    env = os.environ | {"PATH": path_with_only(tmp_path, "just", "bash", "env", "python3")}

    result = run_just(ROOT / "justfiles" / "lean.just", project, recipe, env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "No sorry declarations" not in output
    assert "requires rg (ripgrep)" in output
    assert "https://github.com/BurntSushi/ripgrep" in output


def test_lean_no_sorry_propagates_real_rg_discovery_error(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "lean-project"
    project.mkdir()
    (project / "Broken.lean").write_text("theorem broken : True := by sorry\n")
    config = tmp_path / "ripgrep.conf"
    config.write_text("--glob\n[invalid\n")
    env = os.environ | {"RIPGREP_CONFIG_PATH": str(config)}

    result = run_just(ROOT / "justfiles" / "lean.just", project, "lean-no-sorry", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 2, output
    assert "rg exited 2" in output
    assert "No sorry declarations" not in output


def test_lean_no_sorry_accepts_empty_selection(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "lean-project"
    project.mkdir()
    (project / "quarantined.conjecture.lean").write_text("theorem later : True := by sorry\n")

    result = run_just(ROOT / "justfiles" / "lean.just", project, "lean-no-sorry")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "No sorry declarations" in output


def test_no_bypass_ignores_preexisting_markers_when_staging_other_changes(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "git-project"
    project.mkdir()
    source = project / "app.py"
    coverage_marker = "# pragma: no cov" + "er"
    source.write_text(f"def legacy() -> None:\n    pass  {coverage_marker}\n")
    init_git_repo(project)
    assert run_git(project, "add", "app.py").returncode == 0
    commit_without_hooks(project, "baseline")
    source.write_text(f"def legacy() -> None:\n    pass  {coverage_marker}\n\nVALUE = 1\n")
    assert run_git(project, "add", "app.py").returncode == 0

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_no-bypass")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "No bypass comments detected" in output


def test_no_bypass_blocks_newly_staged_markers(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "git-project"
    project.mkdir()
    source = project / "app.py"
    coverage_marker = "# pragma: no cov" + "er"
    source.write_text("def clean() -> None:\n    pass\n")
    init_git_repo(project)
    assert run_git(project, "add", "app.py").returncode == 0
    commit_without_hooks(project, "baseline")
    source.write_text(f"def clean() -> None:\n    pass  {coverage_marker}\n")
    assert run_git(project, "add", "app.py").returncode == 0

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_no-bypass")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "POLICY.NO_QC_SILENCING" in output
    assert TRIAGE_MARKER in output


def test_no_bypass_accepts_staged_non_utf8_generated_assets(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "git-project"
    project.mkdir()
    source = project / "app.py"
    source.write_text("def clean() -> None:\n    pass\n")
    init_git_repo(project)
    assert run_git(project, "add", "app.py").returncode == 0
    commit_without_hooks(project, "baseline")

    (project / "viewer.bcmap").write_bytes(b"See ./LICENSE\x81\x0b\x81z\nnext\n")
    assert run_git(project, "add", "viewer.bcmap").returncode == 0

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_no-bypass")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "No bypass comments detected" in output


def test_no_bypass_checks_text_sources_beside_non_text_generated_assets(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "git-project"
    project.mkdir()
    source = project / "app.py"
    coverage_marker = "# pragma: no cov" + "er"
    source.write_text("def clean() -> None:\n    pass\n")
    init_git_repo(project)
    assert run_git(project, "add", "app.py").returncode == 0
    commit_without_hooks(project, "baseline")

    source.write_text(f"def clean() -> None:\n    pass  {coverage_marker}\n")
    (project / "viewer.bcmap").write_bytes(b"See ./LICENSE\x81\x0b\x81z\nnext\n")
    assert run_git(project, "add", "app.py", "viewer.bcmap").returncode == 0

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_no-bypass")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "POLICY.NO_QC_SILENCING" in output
    assert TRIAGE_MARKER in output


@pytest.mark.parametrize("recipe", ["_sage-syntax", "_vulture"])
@pytest.mark.parametrize("configured_path", ["missing", "not-executable"])
def test_sage_recipes_require_configured_executable_sage_path(
    tmp_path: pathlib.Path,
    recipe: str,
    configured_path: str,
) -> None:
    project = project_with_sage_file(tmp_path)
    env = os.environ.copy()
    env.pop("SAGE_BIN", None)
    if configured_path == "not-executable":
        sage_bin = tmp_path / "not-executable-sage"
        sage_bin.write_text("#!/usr/bin/env bash\nexit 0\n")
        env["SAGE_BIN"] = str(sage_bin)

    result = run_just(ROOT / "justfiles" / "sage.just", project, recipe, env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert TRIAGE_MARKER in output


def test_sage_syntax_propagates_configured_launcher_failure(
    tmp_path: pathlib.Path,
) -> None:
    project = project_with_sage_file(tmp_path)
    init_git_repo(project)
    assert run_git(project, "add", "example.sage").returncode == 0
    commit_without_hooks(project, "baseline")

    launcher_dir = tmp_path / "sage-src"
    launcher_dir.mkdir()
    sage = launcher_dir / "sage"
    sage.write_text('#!/usr/bin/env bash\necho "configured launcher failure" >&2\nexit 97\n')
    sage.chmod(0o755)

    env = os.environ.copy()
    env.pop("SAGE_PYTHON_BIN", None)
    env["SAGE_BIN"] = str(sage)
    result = run_just(ROOT / "justfiles" / "sage.just", project, "_sage-syntax", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "configured launcher failure" in output


def test_sage_check_runner_replaces_only_the_reached_check_artifacts(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "sage-project"
    project.mkdir()
    init_git_repo(project)
    fixture_justfile = project / "fixture.just"
    fixture_justfile.write_text(
        "check:\n"
        "    #!/usr/bin/env bash\n"
        '    echo "$FIXTURE_MESSAGE"\n'
        '    echo "WARNING: inspect this warning" >&2\n'
        '    echo "ERROR: inspect this error" >&2\n'
        '    exit "$FIXTURE_STATUS"\n'
    )
    artifacts = project / ".ai-review-ci" / "sage"
    artifacts.mkdir(parents=True)
    (artifacts / "unreached.log").write_text("older log\n")
    (artifacts / "unreached.diagnostics.log").write_text("older diagnostics\n")
    (artifacts / "unreached.json").write_text('{"status":0}\n')

    first_env = os.environ | {"FIXTURE_MESSAGE": "first run", "FIXTURE_STATUS": "0"}
    first = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "sage.just"),
            "-d",
            str(project),
            "_sage-run-check",
            "fixture",
            str(fixture_justfile),
            "check",
        ],
        cwd=project,
        env=first_env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert first.returncode == 0, first.stdout + first.stderr

    second_env = os.environ | {"FIXTURE_MESSAGE": "second run", "FIXTURE_STATUS": "7"}
    second = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "sage.just"),
            "-d",
            str(project),
            "_sage-run-check",
            "fixture",
            str(fixture_justfile),
            "check",
        ],
        cwd=project,
        env=second_env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert second.returncode == 7, second.stdout + second.stderr
    fixture_log = (artifacts / "fixture.log").read_text()
    assert fixture_log.startswith("second run\nWARNING: inspect this warning\nERROR: inspect this error\n")
    assert "recipe `check` failed with exit code 7" in fixture_log.lower()
    assert "first run" not in fixture_log
    diagnostics = (artifacts / "fixture.diagnostics.log").read_text()
    assert "2:WARNING: inspect this warning" in diagnostics
    assert "3:ERROR: inspect this error" in diagnostics
    assert "recipe `check` failed with exit code 7" in diagnostics.lower()
    assert json.loads((artifacts / "fixture.json").read_text()) == {
        "check": "fixture",
        "diagnostics": ".ai-review-ci/sage/fixture.diagnostics.log",
        "log": ".ai-review-ci/sage/fixture.log",
        "status": 7,
    }
    assert (artifacts / "unreached.log").read_text() == "older log\n"
    assert (artifacts / "unreached.diagnostics.log").read_text() == "older diagnostics\n"
    assert json.loads((artifacts / "unreached.json").read_text()) == {"status": 0}
    ignored = run_git(project, "check-ignore", ".ai-review-ci/sage/fixture.log")
    assert ignored.returncode == 0, ignored.stdout + ignored.stderr

    writer_failure_log = artifacts / "writer-failure.log"
    writer_failure_log.symlink_to("/dev/full")
    writer_failure_env = os.environ | {"FIXTURE_MESSAGE": "complete check output", "FIXTURE_STATUS": "0"}
    writer_failure = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "sage.just"),
            "-d",
            str(project),
            "_sage-run-check",
            "writer-failure",
            str(fixture_justfile),
            "check",
        ],
        cwd=project,
        env=writer_failure_env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert writer_failure.returncode != 0, writer_failure.stdout + writer_failure.stderr
    assert json.loads((artifacts / "writer-failure.json").read_text()) == {
        "check": "writer-failure",
        "diagnostics": ".ai-review-ci/sage/writer-failure.diagnostics.log",
        "log": ".ai-review-ci/sage/writer-failure.log",
        "status": "running",
    }


def test_qc_excludes_notebooks_as_user_work() -> None:
    data = tomllib.loads((ROOT / "tool-configs" / "qc-excludes.toml").read_text())

    assert "notebooks" in data["directories"]


def test_python_vulture_files_ignore_scripts_and_global_notebooks_directories(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    for relative in (
        "src/app.py",
        "scripts/tool.py",
        "pkg/scripts/nested_tool.py",
        "notebooks/analysis.py",
        "pkg/notebooks/nested_analysis.py",
    ):
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def target() -> None:\n    pass\n")

    result = run_just(ROOT / "justfiles" / "python.just", project, "_python-vulture-files")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert result.stdout.splitlines() == ["src/app.py"]


def test_sage_vulture_files_ignore_scripts_and_global_notebooks_directories(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    for relative in (
        "src/app.sage",
        "scripts/tool.sage",
        "pkg/scripts/nested_tool.sage",
        "notebooks/analysis.sage",
        "pkg/notebooks/nested_analysis.sage",
    ):
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def target():\n    pass\n")

    result = run_just(ROOT / "justfiles" / "sage.just", project, "_sage-vulture-files")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert result.stdout.splitlines() == ["src/app.sage"]


@pytest.mark.parametrize("justfile_name", ["python.just", "sage.just"])
def test_vulture_parses_pep758_in_target_repository(
    tmp_path: pathlib.Path,
    justfile_name: str,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)
    (project / "app.py").write_text("def obviously_dead() -> None:\n    try:\n        pass\n    except ValueError, TypeError:\n        pass\n")
    assert run_git(project, "add", "app.py").returncode == 0

    result = run_just(ROOT / "justfiles" / justfile_name, project, "_vulture")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "app.py:1: unused function 'obviously_dead'" in output
    assert "multiple exception types must be parenthesized" not in output


@pytest.mark.parametrize(
    ("justfile_name", "recipe", "suffix", "expected_active"),
    [
        ("python.just", "_python-qc-files", ".py", "src/active.py"),
        ("sage.just", "_sage-qc-files", ".sage", "src/active.sage"),
        ("bun.just", "_js-qc-files", ".ts", "src/active.ts"),
        ("rust.just", "_rust-qc-files", ".rs", "./src/active.rs"),
    ],
)
def test_qc_file_selection_excludes_user_authored_scripts_and_notebooks(
    tmp_path: pathlib.Path,
    justfile_name: str,
    recipe: str,
    suffix: str,
    expected_active: str,
) -> None:
    project = tmp_path / "project"
    for relative in (
        f"src/active{suffix}",
        f"scripts/derivation{suffix}",
        f"research/scripts/nested_derivation{suffix}",
        f"notebooks/exploration{suffix}",
        f"research/notebooks/nested_exploration{suffix}",
    ):
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("source\n")

    result = run_just(ROOT / "justfiles" / justfile_name, project, recipe)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert result.stdout.splitlines() == [expected_active]


@pytest.mark.parametrize(
    ("justfile_name", "recipe", "suffix"),
    [
        ("python.just", "_ast-grep", ".py"),
        ("python.just", "_jscpd-python", ".py"),
        ("python.just", "_lizard-python", ".py"),
        ("bun.just", "_ast-grep", ".ts"),
        ("sage.just", "_sage-syntax", ".sage"),
    ],
)
def test_empty_qc_selection_reaches_language_diagnostic(
    tmp_path: pathlib.Path,
    justfile_name: str,
    recipe: str,
    suffix: str,
) -> None:
    project = tmp_path / "project"
    source = project / "scripts" / f"excluded{suffix}"
    source.parent.mkdir(parents=True)
    source.write_text("source\n")

    result = run_just(ROOT / "justfiles" / justfile_name, project, recipe)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert TRIAGE_MARKER in output


@pytest.mark.parametrize(
    ("justfile_name", "recipe"),
    [
        ("python.just", "_python-qc-files"),
        ("sage.just", "_sage-qc-files"),
        ("bun.just", "_js-qc-files"),
        ("rust.just", "_rust-qc-files"),
    ],
)
def test_qc_file_selection_fails_loudly_when_exclusion_lookup_fails(
    tmp_path: pathlib.Path,
    justfile_name: str,
    recipe: str,
) -> None:
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "active.py").write_text("source\n")
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    uv_shim = shim_dir / "uv"
    uv_shim.write_text("#!/usr/bin/env bash\necho forced exclusion lookup failure >&2\nexit 86\n")
    uv_shim.chmod(0o755)
    env = os.environ | {"PATH": f"{shim_dir}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / justfile_name, project, recipe, env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "forced exclusion lookup failure" in output


@pytest.mark.parametrize("failure", ["index", "merge-base"])
@pytest.mark.parametrize(
    ("justfile_name", "recipe"),
    [("python.just", "_python-qc-files"), ("sage.just", "_sage-mypy")],
)
def test_mypy_python_discovery_propagates_git_diff_failure(
    tmp_path: pathlib.Path,
    failure: str,
    justfile_name: str,
    recipe: str,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)
    (project / "app.py").write_text("value = 1\n")
    assert run_git(project, "add", "app.py").returncode == 0
    env = os.environ.copy()
    if failure == "index":
        (project / ".git" / "index").write_bytes(b"corrupt index\n")
        diagnostic = "index file"
    else:
        commit_without_hooks(project, "base")
        base = run_git(project, "rev-parse", "HEAD")
        assert base.returncode == 0, base.stderr
        assert run_git(project, "checkout", "--orphan", "unrelated").returncode == 0
        (project / "app.py").write_text("value = 2\n")
        assert run_git(project, "add", "app.py").returncode == 0
        commit_without_hooks(project, "unrelated")
        env["DIFF_COVER_BASE"] = base.stdout.strip()
        diagnostic = "no merge base"

    sage_files = run_just(ROOT / "justfiles" / "sage.just", project, "_sage-qc-files", env=env)
    assert sage_files.returncode == 0, sage_files.stdout + sage_files.stderr
    result = run_just(ROOT / "justfiles" / justfile_name, project, recipe, env=env)

    assert diagnostic in result.stderr.lower(), result.stdout + result.stderr
    assert result.returncode != 0, result.stdout + result.stderr
    assert "mypy: no Python or Sage files to check." not in result.stdout


@pytest.mark.parametrize(
    ("justfile_name", "recipe"),
    [("python.just", "_python-qc-files"), ("sage.just", "_sage-mypy")],
)
def test_mypy_python_discovery_rejects_unresolved_explicit_base(
    tmp_path: pathlib.Path,
    justfile_name: str,
    recipe: str,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)
    app = project / "app.py"
    app.write_text("value = 1\n")
    assert run_git(project, "add", "app.py").returncode == 0
    commit_without_hooks(project, "base")
    app.write_text('value: int = "changed"\n')
    assert run_git(project, "add", "app.py").returncode == 0
    commit_without_hooks(project, "changed")
    python = ROOT / "justfiles" / "python.just"
    sage = ROOT / "justfiles" / "sage.just"
    env = os.environ.copy()
    env.pop("DIFF_COVER_BASE", None)
    no_upstream = run_just(python, project, "_python-qc-files", env=env)
    assert no_upstream.returncode == 0, no_upstream.stderr
    assert no_upstream.stdout.strip() == ""
    valid = run_just(python, project, "_python-qc-files", env=env | {"DIFF_COVER_BASE": "HEAD~1"})
    assert valid.returncode == 0, valid.stderr
    assert valid.stdout.strip() == "app.py"
    invalid = env | {"DIFF_COVER_BASE": "nonexistent-review-base"}
    sage_files = run_just(sage, project, "_sage-qc-files", env=invalid)
    assert sage_files.returncode == 0, sage_files.stderr
    result = run_just(ROOT / "justfiles" / justfile_name, project, recipe, env=invalid)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "nonexistent-review-base" in result.stderr
    assert "mypy: no Python or Sage files to check." not in result.stdout


def test_sage_mypy_propagates_ripgrep_discovery_failure(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)
    (project / "example.sage").write_text("x = 1\n")
    config = tmp_path / "ripgrep.conf"
    config.write_text("--invalid-ripgrep-test-flag\n")
    env = os.environ | {"RIPGREP_CONFIG_PATH": str(config)}
    python_files = run_just(ROOT / "justfiles" / "python.just", project, "_python-qc-files", env=env)
    assert python_files.returncode == 0, python_files.stdout + python_files.stderr

    result = run_just(ROOT / "justfiles" / "sage.just", project, "_sage-mypy", env=env)

    assert result.returncode != 0, result.stdout + result.stderr
    assert "--invalid-ripgrep-test-flag" in result.stderr
    assert "mypy: no Python or Sage files to check." not in result.stdout


def test_sage_mypy_reports_a_genuinely_empty_selection(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)
    env = os.environ.copy()
    env.pop("SAGE_BIN", None)
    env.pop("SAGE_PYTHON_BIN", None)

    result = run_just(ROOT / "justfiles" / "sage.just", project, "_sage-mypy", env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "mypy: no Python or Sage files to check." in result.stdout


def test_tsc_requires_ags_when_tsconfig_declares_ags(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "ags-project"
    project.mkdir()
    (project / "package.json").write_text(json.dumps({"scripts": {}}) + "\n")
    (project / "tsconfig.json").write_text(json.dumps({"compilerOptions": {"jsxImportSource": "ags/gtk4"}}) + "\n")
    env = os.environ | {"PATH": path_with_only(tmp_path, "bash", "cat", "date", "flock", "jq", "just", "mkdir", "rg")}

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_tsc", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert TRIAGE_MARKER in output


def test_install_global_hooks_requires_env_only_inside_recipe(
    tmp_path: pathlib.Path,
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = os.environ | {
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
    }
    env.pop("GIT_GLOBAL_HOOKS_DIR", None)

    recipe_list = subprocess.run(
        ["just", "--justfile", str(ROOT / "justfile"), "--list"],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert recipe_list.returncode == 0, recipe_list.stdout + recipe_list.stderr

    install = run_just(ROOT / "justfile", tmp_path, "install-global-hooks", env=env)

    output = install.stdout + install.stderr
    assert install.returncode != 0, output
    assert "ERROR:" in output
    assert "GIT_GLOBAL_HOOKS_DIR" in output
    assert not (home / ".config" / "git" / "hooks").exists()


def test_sync_qc_excludes_preserves_non_owned_artifacts(
    tmp_path: pathlib.Path,
) -> None:
    repo = tmp_path / "repo"
    qc_root = repo / "tool-configs"
    justfiles = repo / "justfiles"
    qc_root.mkdir(parents=True)
    justfiles.mkdir()

    for file_name in (
        "biome.json",
        "knip.json",
        "jscpd.json",
        "slop-scan.config.json",
        "pyright-local.json",
        "slopconfig.yaml",
    ):
        shutil.copy(ROOT / "tool-configs" / file_name, qc_root / file_name)
    (qc_root / "qc-excludes.toml").write_text('directories = ["central-owned"]\n')
    eslint_config = qc_root / "eslint.config.js"
    rust_justfile = justfiles / "rust.just"
    eslint_config.write_text("export default [{ ignores: ['sentinel'] }];\n")
    rust_justfile.write_text("# rust sentinel\n")

    result = subprocess.run(
        [
            "uv",
            "run",
            str(ROOT / "tool-artifacts" / "scripts" / "sync_qc_excludes.py"),
            str(qc_root / "qc-excludes.toml"),
        ],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    slopconfig_text = (qc_root / "slopconfig.yaml").read_text()
    assert slopconfig_text.startswith("# Maximally strict production config for ai-slop-detector\n")
    slopconfig = yaml.safe_load(slopconfig_text)
    assert slopconfig["ignore"] == ["**/central-owned/**"]
    assert eslint_config.read_text() == "export default [{ ignores: ['sentinel'] }];\n"
    assert rust_justfile.read_text() == "# rust sentinel\n"


def test_knip_config_does_not_blanket_ignore_owned_typescript(tmp_path: pathlib.Path) -> None:
    """#225 Defect 4: knip applies its `ignore` list over its own entry/project
    tsx globs, so a blanket `**/*.tsx` silently disables dead-code detection for
    every .tsx file. Test files are owned code too: they must be entrypoints so
    test-only dependency use remains visible. The regenerated config must not
    carry either blanket exclusion."""
    shipped = json.loads((ROOT / "tool-configs" / "knip.json").read_text())
    assert "**/*.tsx" not in shipped["ignore"], shipped["ignore"]
    assert "**/*.test.ts" not in shipped["ignore"]
    assert "**/*.spec.ts" not in shipped["ignore"]
    assert "**/__tests__/**" not in shipped["ignore"]
    assert "**/scripts/**" not in shipped["ignore"]

    repo = tmp_path / "repo"
    qc_root = repo / "tool-configs"
    qc_root.mkdir(parents=True)
    shutil.copytree(ROOT / "tool-configs", qc_root, dirs_exist_ok=True)
    result = subprocess.run(
        ["uv", "run", str(ROOT / "tool-artifacts" / "scripts" / "sync_qc_excludes.py"), str(qc_root / "qc-excludes.toml")],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads((qc_root / "knip.json").read_text())["ignore"] == shipped["ignore"]
    assert "**/*.tsx" not in json.loads((qc_root / "knip.json").read_text())["ignore"]


def test_knip_follows_dependency_imported_through_test_helper(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-project"
    source_dir = project / "source"
    tests_dir = project / "tests"
    node_modules = project / "node_modules"
    source_dir.mkdir(parents=True)
    tests_dir.mkdir(parents=True)
    for dependency in ("browser-boundary", "source-boundary", "forge-boundary", "unused-boundary"):
        package_dir = node_modules / dependency
        package_dir.mkdir(parents=True)
        (package_dir / "package.json").write_text(json.dumps({"name": dependency, "version": "1.0.0", "type": "module"}) + "\n")
        (package_dir / "index.js").write_text("export const boundary = true;\n")
    (project / "package.json").write_text(
        json.dumps(
            {
                "name": "knip-test-graph-fixture",
                "version": "1.0.0",
                "devDependencies": {
                    "browser-boundary": "1.0.0",
                    "forge-boundary": "1.0.0",
                    "source-boundary": "1.0.0",
                    "unused-boundary": "1.0.0",
                },
            }
        )
        + "\n"
    )
    (tests_dir / "shared-browser-boundary.ts").write_text('import { boundary } from "browser-boundary";\nexport const observed = boundary;\n')
    (tests_dir / "reader.test.ts").write_text('import { observed } from "./shared-browser-boundary";\nvoid observed;\n')
    (source_dir / "main.ts").write_text('import { boundary } from "source-boundary";\nvoid boundary;\n')
    (project / "forge.config.js").write_text('import { boundary } from "forge-boundary";\nvoid boundary;\n')

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_knip")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "unused-boundary" in output
    assert "browser-boundary" not in output
    assert "source-boundary" not in output
    assert "forge-boundary" not in output


def test_knip_tracks_svelte_dependencies_and_typecheck_entries(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-project"
    node_modules = project / "node_modules"
    for dependency in ("component-boundary", "type-boundary", "unused-boundary"):
        package_dir = node_modules / dependency
        package_dir.mkdir(parents=True)
        (package_dir / "package.json").write_text(json.dumps({"name": dependency, "version": "1.0.0", "type": "module"}) + "\n")
        (package_dir / "index.js").write_text("export const boundary = true;\n")
    (node_modules / "type-boundary" / "index.d.ts").write_text("export type Boundary = { readonly valid: true };\n")
    (node_modules / "svelte").mkdir(parents=True)
    (node_modules / "svelte" / "package.json").write_text(json.dumps({"name": "svelte", "version": "1.0.0", "type": "module"}) + "\n")
    (project / "package.json").write_text(
        json.dumps(
            {
                "name": "knip-svelte-graph-fixture",
                "version": "1.0.0",
                "dependencies": {"svelte": "1.0.0"},
                "devDependencies": {
                    "component-boundary": "1.0.0",
                    "type-boundary": "1.0.0",
                    "unused-boundary": "1.0.0",
                },
            }
        )
        + "\n"
    )
    (project / "src").mkdir()
    (project / "src" / "index.ts").write_text('import App from "./App.svelte";\nvoid App;\n')
    (project / "src" / "App.svelte").write_text('<script lang="ts">\nimport { boundary } from "component-boundary";\n</script>\n\n<p>{boundary}</p>\n')
    (project / "svelte.config.js").write_text("export default {};\n")
    (project / "tests" / "types").mkdir(parents=True)
    (project / "tests" / "types" / "api.test-d.ts").write_text('import type { Boundary } from "type-boundary";\n\ntype Assertion = Boundary;\n')

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_knip")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "unused-boundary" in output
    assert "component-boundary" not in output
    assert "type-boundary" not in output
    assert "tests/types/api.test-d.ts" not in output


def test_knip_tracks_e2e_dependencies_and_system_just_binary(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-project"
    e2e_dir = project / "e2e"
    node_modules = project / "node_modules"
    e2e_dir.mkdir(parents=True)
    for dependency in ("e2e-boundary", "unused-boundary"):
        package_dir = node_modules / dependency
        package_dir.mkdir(parents=True)
        (package_dir / "package.json").write_text(json.dumps({"name": dependency, "version": "1.0.0", "type": "module"}) + "\n")
        (package_dir / "index.js").write_text("export const boundary = true;\n")
    (project / "package.json").write_text(
        json.dumps(
            {
                "name": "knip-e2e-graph-fixture",
                "version": "1.0.0",
                "scripts": {"test": "just test-e2e"},
                "devDependencies": {
                    "e2e-boundary": "1.0.0",
                    "unused-boundary": "1.0.0",
                },
            }
        )
        + "\n"
    )
    (e2e_dir / "document-open.spec.ts").write_text(
        'import { boundary } from "e2e-boundary";\n'
        'import { spawnSync } from "node:child_process";\n'
        'void boundary;\n'
        'spawnSync("uvx", ["--version"]);\n'
        'spawnSync("unknown-runtime-boundary", []);\n'
    )

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_knip")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "unused-boundary" in output
    assert "e2e-boundary" not in output
    assert "Unlisted binaries" in output
    assert "unknown-runtime-boundary" in output
    assert not re.search(r"(?m)^\s*uvx\s+", output), output
    assert not re.search(r"(?m)^\s*just\s+", output), output


def test_knip_ignores_exact_assembled_pdfjs_module_only(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-project"
    reader_dir = project / "extension" / "reader"
    reader_dir.mkdir(parents=True)
    (project / "package.json").write_text(json.dumps({"name": "knip-generated-module-fixture", "version": "1.0.0"}) + "\n")
    (reader_dir / "reader.js").write_text(
        "\n".join(
            [
                'import "./vendor/pdfjs/pdf_viewer.mjs";',
                'import "./vendor/pdfjs/not-assembled.mjs";',
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_knip")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "./vendor/pdfjs/not-assembled.mjs" in output
    assert "./vendor/pdfjs/pdf_viewer.mjs" not in output


def test_rust_qc_files_consume_central_excludes(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "rust-project"
    source_dir = project / "src"
    excluded_source_dir = project / "vendor"
    source_dir.mkdir(parents=True)
    excluded_source_dir.mkdir()
    (source_dir / "lib.rs").write_text("pub fn kept() -> u8 { 1 }\n")
    (excluded_source_dir / "ignored.rs").write_text("pub fn ignored() -> u8 { 2 }\n")

    result = run_just(ROOT / "justfiles" / "rust.just", project, "_rust-qc-files")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "src/lib.rs" in result.stdout
    assert "vendor/ignored.rs" not in result.stdout


def test_python_syntax_recipe_is_isolated_from_sage_state(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "python-project"
    source_dir = project / "src"
    source_dir.mkdir(parents=True)
    (source_dir / "app.py").write_text("VALUE: int = 41 + 1\n")

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            "_python-syntax",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_common_normalization_formats_structured_text(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    markdown = project / "README.md"
    agent_instructions = project / "AGENTS.md"
    json_file = project / "config.json"

    markdown.write_text("# Title\n\n-   item\n")
    agent_instructions.write_text("# Instructions\n\n-   preserve canonical bytes\n")
    json_file.write_text('{"b":2,"a":1}\n')
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(
        ["git", "add", "AGENTS.md", "README.md", "config.json"],
        cwd=project,
        check=True,
    )

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "shared.just"),
            "-d",
            str(project),
            "_format-structured-text",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert markdown.read_text() == "# Title\n\n- item\n"
    assert agent_instructions.read_text() == "# Instructions\n\n-   preserve canonical bytes\n"
    assert json_file.read_text() == '{ "b": 2, "a": 1 }\n'


def test_common_normalization_preserves_structured_test_fixtures(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)

    inputs = {
        "sample.md": b"# Title\n\n-   item",
        "sample.markdown": b"# Title\n\n-   item",
        "sample.json": b'{"b":2,"a":1}\n',
        "sample.jsonc": b'{"b":2,"a":1}\n',
        "sample.yaml": b"items: [1,2]\n",
        "sample.yml": b"items: [1,2]\n",
    }
    protected = {f"{directory}/{name}": content for directory in ("tests", "test", "pkg with space/tests/deep", "pkg/test/deep") for name, content in inputs.items()}
    ordinary = {
        "contest/sample.md": (inputs["sample.md"], b"# Title\n\n- item\n"),
        "tests-extra/sample.json": (inputs["sample.json"], b'{ "b": 2, "a": 1 }\n'),
        "docs/sample.yaml": (inputs["sample.yaml"], b"items: [1, 2]\n"),
    }
    for name, content in protected.items():
        file = project / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
    for name, (content, _) in ordinary.items():
        file = project / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)

    assert run_git(project, "add", ".").returncode == 0
    before = run_git(project, "ls-files", "--stage", "--", *protected)
    assert before.returncode == 0, before.stderr

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_format-structured-text")
    assert result.returncode == 0, result.stdout + result.stderr

    for name, content in protected.items():
        assert (project / name).read_bytes() == content, name
    after = run_git(project, "ls-files", "--stage", "--", *protected)
    assert after.returncode == 0, after.stderr
    assert after.stdout == before.stdout
    for name, (_, expected) in ordinary.items():
        assert (project / name).read_bytes() == expected, name
        staged = run_git(project, "show", f":{name}")
        assert staged.returncode == 0, staged.stderr
        assert staged.stdout.encode() == expected, name


def test_common_normalization_stages_what_it_formats(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)
    (project / "README.md").write_text("# Title\n")
    (project / "NOTES.md").write_text("# Notes\n")
    assert run_git(project, "add", "README.md", "NOTES.md").returncode == 0
    commit_without_hooks(project, "baseline")
    (project / "README.md").write_text("# Title\n\n-   item\n")
    (project / "NOTES.md").write_text("# Notes\n\n-   staged\n")
    assert run_git(project, "add", "README.md", "NOTES.md").returncode == 0
    (project / "NOTES.md").write_text("# Notes\n\n-   staged\n\n-   unstaged\n")

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_format-structured-text")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert run_git(project, "show", ":README.md").stdout == "# Title\n\n- item\n"
    assert run_git(project, "diff", "--quiet", "--", "README.md").returncode == 0
    assert run_git(project, "show", ":NOTES.md").stdout == "# Notes\n\n-   staged\n"
    assert "NOTES.md" in result.stderr


def test_structured_text_formatter_preserves_temporary_commit_index(tmp_path: pathlib.Path) -> None:
    """Keep the shared index untouched and run the actual formatter with a clean Git environment."""
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)
    mine = project / "mine.md"
    sibling = project / "sibling.md"
    mine.write_text("# Mine\n\n- base\n")
    sibling.write_text("# Sibling\n\n- base\n")
    assert run_git(project, "add", "mine.md", "sibling.md").returncode == 0
    commit_without_hooks(project, "baseline")

    sibling_bytes = b"# Sibling\n\n-   sibling item\n"
    sibling.write_bytes(sibling_bytes)
    assert run_git(project, "add", "sibling.md").returncode == 0
    shared_before = run_git(project, "ls-files", "--stage").stdout
    mine.write_text("# Mine\n\n-   mine item\n")
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = str(tmp_path / "commit-index")
    env["GIT_DIR"] = str(project / ".git")
    env["GIT_WORK_TREE"] = str(project)
    subprocess.run(["git", "read-tree", "HEAD"], cwd=project, env=env, check=True)
    subprocess.run(["git", "add", "mine.md"], cwd=project, env=env, check=True)

    uvx = shutil.which("uvx")
    assert uvx is not None
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    observed = tmp_path / "formatter-invoked"
    wrapper = bin_dir / "uvx"
    wrapper.write_text(
        "#!/bin/sh\nset -eu\n"
        "for key in GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_PREFIX GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_COMMON_DIR; do\n"
        '  if printenv "$key" >/dev/null; then echo "unexpected inherited $key" >&2; exit 98; fi\n'
        "done\n"
        f"touch {shlex.quote(str(observed))}\n"
        f'exec {shlex.quote(uvx)} "$@"\n'
    )
    wrapper.chmod(0o755)
    env["PATH"] = str(bin_dir) + os.pathsep + env["PATH"]

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_format-structured-text", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert observed.is_file()
    assert mine.read_bytes() == b"# Mine\n\n- mine item\n"
    assert sibling.read_bytes() == sibling_bytes
    candidate = subprocess.run(["git", "show", ":mine.md"], cwd=project, env=env, text=True, capture_output=True, check=True)
    assert candidate.stdout == "# Mine\n\n- mine item\n"
    assert run_git(project, "ls-files", "--stage").stdout == shared_before


def test_python_normalization_stages_its_fixes(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "pyproject.toml").write_text('[project]\nname = "fixture"\nversion = "0"\n')
    init_git_repo(project)
    (project / "src" / "module.py").write_text("x = 1\n")
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "baseline")
    (project / "src" / "module.py").write_text("x  =  [1,2]\n")
    assert run_git(project, "add", "src/module.py").returncode == 0

    result = run_just(ROOT / "justfiles" / "python.just", project, "_normalize")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert run_git(project, "show", ":src/module.py").stdout == "x = [1, 2]\n"
    assert run_git(project, "diff", "--quiet", "--", "src/module.py").returncode == 0


def test_common_normalization_formats_staged_text_beyond_one_argument_list(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    records = project / "records"
    records.mkdir(parents=True)
    argument_bytes = int(subprocess.run(["getconf", "ARG_MAX"], text=True, capture_output=True, check=True).stdout)
    stem = "r" * 200
    count = argument_bytes // len(f"records/{stem}00000.md") + 1
    markdown = [records / f"{stem}{index:05d}.md" for index in range(count)]
    data = [records / f"{stem}{index:05d}.json" for index in range(count)]
    for path in markdown:
        path.write_text("# Title\n\n-   item\n")
    for path in data:
        path.write_text('{"b":2,"a":1}\n')
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "add", "records"], cwd=project, check=True)

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "shared.just"),
            "-d",
            str(project),
            "_format-structured-text",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert {path.read_text() for path in markdown} == {"# Title\n\n- item\n"}
    assert {path.read_text() for path in data} == {'{ "b": 2, "a": 1 }\n'}


def test_common_normalization_leaves_declared_corpus_directories_to_their_scheduled_job(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    corpus = project / "cards"
    corpus.mkdir(parents=True)
    (project / "justfile").write_text('ai_review_ci_format_scheduled_dirs := "cards"\n\ndefault:\n    @just --list\n')
    readme = project / "README.md"
    card = corpus / "0001.md"
    record = corpus / "0001.json"
    readme.write_text("# Title\n\n-   item\n")
    card.write_text("# Card\n\n-   item\n")
    record.write_text('{"b":2,"a":1}\n')
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "add", "."], cwd=project, check=True)

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "shared.just"),
            "-d",
            str(project),
            "_format-structured-text",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert readme.read_text() == "# Title\n\n- item\n"
    assert card.read_text() == "# Card\n\n-   item\n"
    assert record.read_text() == '{"b":2,"a":1}\n'


def load_lint_staged_config() -> dict[str, list[str]]:
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import config from './tool-configs/lintstagedrc.mjs'; console.log(JSON.stringify(config));",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return LINT_STAGED_CONFIG.validate_json(result.stdout)


def test_shared_ast_grep_uses_official_cli_and_central_rules_without_parsing_markdown(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "AESTHETIC-GUIDELINES.md").write_text(
        "\n".join(
            [
                "> From: https://chatgpt.com/c/example",
                "",
                "# transcript",
                "",
                "This prose file is project documentation, not TypeScript.",
                "",
            ]
        )
    )
    source_dir = project / "src"
    source_dir.mkdir()
    (source_dir / "app.ts").write_text(
        "\n".join(
            [
                "export async function loadPlugin() {",
                '  const plugin = await import("./plugin");',
                "  return plugin;",
                "}",
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_ast-grep")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "no-dynamic-import" in output
    assert "SyntaxError" not in output


def test_shared_ast_grep_excludes_user_authored_scripts_and_notebooks(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    source_dir = project / "src"
    script_dir = project / "research" / "scripts"
    notebook_dir = project / "notebooks"
    source_dir.mkdir(parents=True)
    script_dir.mkdir(parents=True)
    notebook_dir.mkdir(parents=True)
    (source_dir / "app.py").write_text("VALUE = 1\n")
    (script_dir / "derivation.py").write_text("CONFIG_VALUE = Field(default=1)\n")
    (notebook_dir / "exploration.py").write_text("CONFIG_VALUE = Field(default=1)\n")

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_ast-grep")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "no-field-default" not in output


def test_python_ast_grep_uses_official_cli_and_central_rules(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "python-project"
    project.mkdir()
    (project / "app.py").write_text("CONFIG_VALUE = Field(default=1)\n")

    result = run_just(ROOT / "justfiles" / "python.just", project, "_ast-grep")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "no-field-default" in output


def test_python_ast_grep_reports_boolean_parameter_in_target_repository(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "python-project"
    project.mkdir()
    init_git_repo(project)
    (project / "app.py").write_text("def configure(verbose: bool) -> None:\n    pass\n")
    assert run_git(project, "add", "app.py").returncode == 0

    result = run_just(ROOT / "justfiles" / "python.just", project, "_ast-grep")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "no-boolean-param" in output
    assert "app.py:1" in output


def test_python_ast_grep_blocks_dynamic_import(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "python-dynamic-import-project"
    project.mkdir()
    (project / "app.py").write_text(
        "\n".join(
            [
                "import importlib",
                "from importlib import import_module",
                'attr = importlib.import_module("attr_form")',
                'direct = import_module("direct_form")',
                'dunder = __import__("dunder_form")',
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "python.just", project, "_ast-grep")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "no-dynamic-import-python" in output


def test_bun_ast_grep_uses_official_cli_and_central_rules_without_parsing_markdown(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "bun-project"
    project.mkdir()
    (project / "AESTHETIC-GUIDELINES.md").write_text(
        "\n".join(
            [
                "> From: https://chatgpt.com/c/example",
                "",
                "# transcript",
                "",
                "This prose file is project documentation, not TypeScript.",
                "",
            ]
        )
    )
    source_dir = project / "src"
    source_dir.mkdir()
    (source_dir / "app.ts").write_text(
        "\n".join(
            [
                "export async function loadPlugin() {",
                '  const plugin = await import("./plugin");',
                "  return plugin;",
                "}",
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_ast-grep")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "no-dynamic-import" in output
    assert "SyntaxError" not in output


def test_lint_staged_ast_grep_uses_official_cli_with_central_config(
    tmp_path: pathlib.Path,
) -> None:
    commands = load_lint_staged_config()
    staged_commands = commands["*.{ts,tsx,js,jsx,mjs,cjs,json,jsonc}"]
    ast_grep_command = staged_commands[1]

    assert staged_commands[0] == "biome check --write --no-errors-on-unmatched"
    assert shlex.split(ast_grep_command) == [
        "npx",
        "-y",
        "--package",
        "@ast-grep/cli",
        "ast-grep",
        "scan",
        "--config",
        str(ROOT / "tool-configs" / "sgconfig.yml"),
    ]

    project = tmp_path / "lint-staged-project"
    project.mkdir()
    source_dir = project / "src"
    source_dir.mkdir()
    (source_dir / "app.ts").write_text(
        "\n".join(
            [
                "export async function loadPlugin() {",
                '  const plugin = await import("./plugin");',
                "  return plugin;",
                "}",
                "",
            ]
        )
    )

    result = subprocess.run(
        [*shlex.split(ast_grep_command), "."],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "no-dynamic-import" in output


def test_lint_staged_runs_biome_before_ast_grep() -> None:
    commands = load_lint_staged_config()

    assert commands["*.{ts,tsx,js,jsx,mjs,cjs,json,jsonc}"][:2] == [
        "biome check --write --no-errors-on-unmatched",
        f"npx -y --package @ast-grep/cli ast-grep scan --config {ROOT / 'tool-configs' / 'sgconfig.yml'}",
    ]


def test_semgrep_autofix_defers_unfixed_findings_to_push_tier(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "semgrep-project"
    project.mkdir()
    source = project / "app.ts"
    source.write_text('const API_URL = "https://example.test";\nconsole.log(API_URL);\n')
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "add", "app.ts"], cwd=project, check=True)

    commit_tier = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep-autofix")
    push_tier = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep")

    assert commit_tier.returncode == 0, commit_tier.stdout + commit_tier.stderr
    assert source.read_text() == 'const API_URL = "https://example.test";\nconsole.log(API_URL);\n'
    assert push_tier.returncode != 0, push_tier.stdout + push_tier.stderr


def test_semgrep_autofix_scans_only_the_staged_files(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "staged-scope-project"
    project.mkdir()
    (project / "settled.py").write_text("def settled() -> int:\n    return 1\n")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "add", "settled.py"], cwd=project, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--no-verify", "-m", "settled"],
        cwd=project,
        check=True,
    )
    (project / "changed.py").write_text("def changed() -> int:\n    return 2\n")
    subprocess.run(["git", "add", "changed.py"], cwd=project, check=True)

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep-autofix")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "Ran" in output and " on 1 file:" in output, output


@pytest.mark.parametrize("profile", ["python", "sage", "rust", "bun", "bun-python"])
def test_ambient_tier_semgrep_scans_files_no_change_touched(tmp_path: pathlib.Path, profile: str) -> None:
    project = tmp_path / "ambient-project"
    source = project / "source"
    source.mkdir(parents=True)
    (source / "legacy.ts").write_text("export const legacy = incoming || 'ambient'\n")
    init_git_repo(project)
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "base")
    revision = run_git(project, "rev-parse", "HEAD").stdout.strip()
    environment = {**os.environ, "DIFF_COVER_BASE": revision, "QC_TIER": "test-ci"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_ambient-semgrep", env=environment)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    report = json.loads((project / ".git/ai-review-ci/semgrep" / revision / "head.raw.json").read_text())
    assert "source/legacy.ts" in report["paths"]["scanned"], output
    assert any(r["check_id"].endswith("ts-no-or-default") and r["path"] == "source/legacy.ts" for r in report["results"]), output


def test_archived_directories_are_excluded_from_qc_file_discovery_and_semgrep(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "archived-project"
    archive = project / "archives"
    archive.mkdir(parents=True)
    (project / "active.py").write_text("def current() -> str:\n    return 'current'\n")
    (archive / "historical.py").write_text("from os import getenv\n\nMODE = getenv('MODE', 'historical')\n")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "add", "."], cwd=project, check=True)

    files = run_just(ROOT / "justfiles" / "python.just", project, "_python-qc-files")
    assert files.returncode == 0, files.stdout + files.stderr
    assert files.stdout.splitlines() == ["active.py"]

    autofix = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep-autofix")
    verification = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep")
    assert autofix.returncode == 0, autofix.stdout + autofix.stderr
    assert "archives/historical.py" not in autofix.stdout + autofix.stderr
    assert verification.returncode == 0, verification.stdout + verification.stderr


def test_semgrep_autofix_scans_only_the_commit_input(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "semgrep-staged-project"
    project.mkdir()
    assert run_git(project, "init", "-q").returncode == 0
    (project / "staged.py").write_text("value = 1\n")
    assert run_git(project, "add", "staged.py").returncode == 0
    (project / "unstaged.py").write_text("value = 2\n")

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep-autofix")

    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(r"Ran \d+ rules on 1 file", result.stdout), result.stdout


def test_semgrep_autofix_skips_an_empty_index(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "semgrep-doc-project"
    project.mkdir()
    assert run_git(project, "init", "-q").returncode == 0
    (project / "README.md").write_text("# Project\n")

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep-autofix")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "semgrep autofix: no staged files" in result.stdout


def test_semgrep_blocks_typescript_value_defaults(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "semgrep-value-default-project"
    project.mkdir()
    (project / "app.ts").write_text(
        "\n".join(
            [
                "export function pickLabel(maybeLabel: string | null): string {",
                "  return maybeLabel || 'fallback';",
                "}",
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "ts-no-or-default" in output
    assert "maybeLabel || 'fallback'" in output
    assert "Review the Semgrep finding snippets above" in output
    assert "Route POLICY.RUNTIME_DEFAULT and other POLICY.* findings" in output


def test_semgrep_scans_only_changed_files_in_ci(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "downstream"
    source = project / "source"
    source.mkdir(parents=True)
    (source / "legacy.ts").write_text("export const legacy = incoming || 'ambient'\n")
    existing_violation = "export const retained = incoming || 'retained'\n"
    changed = source / "changed.ts"
    changed.write_text(existing_violation)
    init_git_repo(project)
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "base")
    base_result = run_git(project, "rev-parse", "HEAD")
    assert base_result.returncode == 0, base_result.stdout + base_result.stderr
    base = base_result.stdout.strip()
    changed.write_text(existing_violation + "export const changed = 'new'\n")
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "change")
    revision = run_git(project, "rev-parse", "HEAD").stdout.strip()
    command = ["just", "--justfile", str(ROOT / "justfiles/shared.just"), "-d", ".", "_semgrep"]
    environment = {**os.environ, "DIFF_COVER_BASE": base, "QC_TIER": "test-ci"}
    result = subprocess.run(command, cwd=project, env=environment, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    reports = project / ".git/ai-review-ci/semgrep" / revision
    head = json.loads((reports / "head.raw.json").read_text())
    baseline = json.loads((reports / "base.raw.json").read_text())
    for report in (head, baseline):
        assert report["errors"] == []
        assert report["paths"]["scanned"] == ["source/changed.ts"]
        finding = next(r for r in report["results"] if r["check_id"].endswith("ts-no-or-default"))
        assert finding["extra"]["severity"] == "ERROR"
        assert finding["start"]["line"] == 1

    changed.write_text(changed.read_text() + "export const added = incoming || 'added'\n")
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "new violation")
    revision = run_git(project, "rev-parse", "HEAD").stdout.strip()
    result = subprocess.run(command, cwd=project, env=environment, text=True, capture_output=True)
    assert result.returncode != 0, result.stdout + result.stderr
    report_path = project / ".git/ai-review-ci/semgrep" / revision / "head.raw.json"
    report = json.loads(report_path.read_text())
    assert report["paths"]["scanned"] == ["source/changed.ts"]
    assert any(r["check_id"].endswith("ts-no-or-default") and r["start"]["line"] == 3 for r in report["results"])

    result = subprocess.run(command, cwd=project, env={**environment, "DIFF_COVER_BASE": "nonexistent-fixture-ref"}, text=True, capture_output=True)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "DIFF_COVER_BASE does not resolve" in result.stderr
    assert not report_path.exists()


def test_semgrep_allows_fail_loud_typescript_guards(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "semgrep-guard-project"
    project.mkdir()
    (project / "guards.ts").write_text(
        "\n".join(
            [
                "export function requireString(value: string | null): string {",
                '  if (!value || value.trim() === "") {',
                '    throw new Error("missing value");',
                "  }",
                "  return value;",
                "}",
                "",
                "export function keepNonEmpty(values: Array<string | null>): string[] {",
                "  let result: string[] = [];",
                "  for (let i = 0; i < values.length; i += 1) {",
                "    let cleaned = values[i]?.trim();",
                '    if (!cleaned || cleaned === "") {',
                "      continue;",
                "    }",
                "    result.push(cleaned);",
                "  }",
                "  return result;",
                "}",
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output


def test_semgrep_scans_tests_tree_for_banned_test_patterns(tmp_path: pathlib.Path) -> None:
    """#214: semgrep's bundled default .semgrepignore excludes tests/, silently
    killing the test-antipattern rules (py-no-monkeypatch and siblings) that are
    designed to fire *in* test files. The gate must scan the tests/ tree, so a
    repo committing those banned patterns goes red."""
    project = tmp_path / "semgrep-tests-scope-project"
    (project / "tests").mkdir(parents=True)
    (project / "tests" / "test_thing.py").write_text(
        "\n".join(
            [
                "import unittest.mock",
                "from unittest.mock import patch",
                "",
                "def test_x(monkeypatch):",
                "    monkeypatch.setattr(x, 'y', z)",
                "    m = MagicMock()",
                "",
                "@pytest.mark.skip",
                "def test_y():",
                "    pass",
                "",
            ]
        )
    )

    init_git_repo(project)
    assert run_git(project, "add", "tests/test_thing.py").returncode == 0

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    for rule in ("py-no-monkeypatch", "py-no-mock-import", "py-no-magicmock", "py-no-skip-test"):
        assert rule in output, f"{rule} did not fire on test-file code:\n{output}"


def test_semgrep_ignores_exported_html_under_notebooks(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "semgrep-notebook-html-project"
    notebook_export = project / "computations" / "notebooks" / "periods" / "fermat-periods-nbviewer.html"
    notebook_export.parent.mkdir(parents=True)
    notebook_export.write_text('<a href="http://example.com">nbviewer export</a>\n')

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "fermat-periods-nbviewer.html" not in output


def test_semgrep_ignores_generated_yarn_and_labextension_output(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "semgrep-generated-js-project"
    extension = project / "subrepos" / "sage-syntax"
    generated = (
        extension / ".pnp.cjs",
        extension / ".pnp.loader.mjs",
        extension / ".yarn" / "releases" / "yarn-4.cjs",
        extension / "sage_syntax" / "labextension" / "static" / "509.js",
    )
    for path in generated:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("function f(o) {\n    const offset = o.offset || 0;\n    return offset;\n}\n")

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_semgrep")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    for path in generated:
        assert path.name not in output, f"{path} was scanned:\n{output}"


@pytest.mark.parametrize("recipe", ["_semgrep-autofix", "_semgrep"])
def test_semgrep_preserves_owned_ignore_symlink(
    tmp_path: pathlib.Path,
    recipe: str,
) -> None:
    project = tmp_path / "project"
    tests = project / "tests"
    tests.mkdir(parents=True)
    original_ignore = tmp_path / "owned-ignore"
    sentinel = "tests/\n"
    original_ignore.write_text(sentinel)
    ignore = project / ".semgrepignore"
    ignore.symlink_to(original_ignore)
    init_git_repo(project)
    assert run_git(project, "add", ".semgrepignore").returncode == 0
    commit_without_hooks(project, "existing ignore")
    source = tests / "test_example.py"
    source.write_text("def test_x(monkeypatch):\n    monkeypatch.setattr(x, 'y', z)\n")
    assert run_git(project, "add", "tests/test_example.py").returncode == 0

    result = run_just(ROOT / "justfiles" / "shared.just", project, recipe)

    output = result.stdout + result.stderr
    assert ignore.is_symlink(), output
    assert ignore.readlink() == original_ignore
    assert original_ignore.read_text() == sentinel
    if recipe == "_semgrep-autofix":
        assert result.returncode == 0, output
        assert re.search(r"Ran \d+ rules on 1 file: [1-9]\d* finding", output), output
        assert re.search(r"semgrep autofix: [1-9]\d* advisory finding group\(s\); CI-tier verification owns them", output), output
        assert not re.search(r"\(\d+ blocking\)", output), output
    else:
        assert result.returncode != 0, output
        assert "py-no-monkeypatch" in output
    assert run_git(project, "diff", "--exit-code", "--", ".semgrepignore").returncode == 0


@pytest.mark.parametrize("recipe", ["_semgrep-autofix", "_semgrep"])
def test_semgrep_preserves_tracked_ignore_and_fails_loud_on_backup_failure(
    tmp_path: pathlib.Path,
    recipe: str,
) -> None:
    """#225 Defect 1: the _semgrep gate overwrites .semgrepignore to force the
    QC exclude set, backing up any pre-existing file for restore-on-exit. A
    tracked .semgrepignore the recipe did NOT create must survive even when the
    backup step fails, and the gate must fail loud (QC triage) instead of dying
    silently or letting the restore trap rm a file it never created."""
    project = tmp_path / "semgrep-backup-failure-project"
    project.mkdir()
    tracked_ignore = project / ".semgrepignore"
    sentinel = "tests/fixtures/user-owned-exclusion/**\n"
    tracked_ignore.write_text(sentinel)
    init_git_repo(project)
    assert run_git(project, "add", ".semgrepignore").returncode == 0
    commit_without_hooks(project, "existing ignore")
    (project / "example.py").write_text("value = 1\n")
    assert run_git(project, "add", "example.py").returncode == 0

    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    mktemp_shim = shim_dir / "mktemp"
    real_mktemp = shutil.which("mktemp")
    assert real_mktemp is not None
    mktemp_shim.write_text(
        f'#!/usr/bin/env bash\nif [ "$#" -eq 1 ] && [ "$1" = "-d" ]; then exit 1; fi\nexec {shlex.quote(real_mktemp)} "$@"\n',
    )
    mktemp_shim.chmod(0o755)
    env = os.environ | {"PATH": f"{shim_dir}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, recipe, env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert tracked_ignore.read_text() == sentinel, f"tracked .semgrepignore was clobbered:\n{output}"
    assert "failed to allocate a backup for .semgrepignore" in output, output
    assert TRIAGE_MARKER in output, output
    assert run_git(project, "diff", "--exit-code", "--", ".semgrepignore").returncode == 0


def write_fake_npx_slop_scan(tmp_path: pathlib.Path, payload: dict[str, Any]) -> pathlib.Path:
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    npx = bin_dir / "npx"
    npx.write_text(
        f"#!/usr/bin/env bash\ncat <<'JSON'\n{json.dumps(payload)}\nJSON\n",
    )
    npx.chmod(0o755)
    return bin_dir


def write_fake_uvx_vibecheck(
    tmp_path: pathlib.Path,
    payload: dict[str, Any],
    *,
    exit_code: int,
) -> pathlib.Path:
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    uvx = bin_dir / "uvx"
    uvx.write_text(
        f"#!/usr/bin/env bash\ncat <<'JSON'\n{json.dumps(payload)}\nJSON\nexit {exit_code}\n",
    )
    uvx.chmod(0o755)
    return bin_dir


def vibecheck_payload(*findings: dict[str, Any]) -> dict[str, Any]:
    severity_counts = {severity: sum(1 for finding in findings if finding["severity"] == severity) for severity in ("critical", "high", "medium", "low")}
    return {
        "version": "0.1.0",
        "passed": severity_counts["critical"] + severity_counts["high"] == 0,
        "summary": {"rules_run": 49, **severity_counts},
        "findings": list(findings),
        "errors": [],
    }


def test_vibecheck_installs_central_exclusions_without_persisting_them(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "vibe-project"
    project.mkdir()
    ignore_file = project / ".ignore"
    sentinel = "user-owned-pattern"
    ignore_file.write_text(sentinel)
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    uvx = fake_bin / "uvx"
    uvx.write_text(
        "#!/usr/bin/env bash\n"
        "for expected in scripts notebooks; do\n"
        '  if ! grep -Fxq "$expected" .ignore; then\n'
        '    echo "missing temporary exclusion: $expected" >&2\n'
        "    exit 86\n"
        "  fi\n"
        "done\n"
        f"cat <<'JSON'\n{json.dumps(vibecheck_payload())}\nJSON\n",
    )
    uvx.chmod(0o755)
    env = os.environ | {"PATH": f"{fake_bin}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_vibecheck", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert ignore_file.read_text() == sentinel


def test_vibecheck_ignores_g141_non_comment_matches(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "vibe-project"
    project.mkdir()
    payload = vibecheck_payload(
        {
            "rule_id": "G141",
            "name": "Research citations in code comments",
            "severity": "high",
            "category": "ai-slop",
            "file": str(project / "src" / "utils" / "doi.ts"),
            "line": 1,
            "content": "export function doiUrl(doi: string): string {",
            "notes": "(Source: ...) or (PMC12345) in code comments = hallucinated authority",
            "two_pass": False,
            "co_occurrence": False,
        },
    )
    env = os.environ | {"PATH": f"{write_fake_uvx_vibecheck(tmp_path, payload, exit_code=1)}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_vibecheck", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "ignored 1 G141 non-comment false-positive finding(s)" in output
    assert "vibecheck: 0 findings" in output


def test_vibecheck_ignores_g22_non_empty_except_handlers(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "vibe-project"
    project.mkdir()
    source = project / "app.py"
    source.write_text("try:\n    raise KeyError\nexcept KeyError:\n    raise ValueError('handled')\n")
    payload = vibecheck_payload(
        {
            "rule_id": "G22",
            "name": "Empty except block",
            "severity": "high",
            "category": "ai-slop",
            "file": str(source),
            "line": 3,
            "content": "except KeyError:",
            "notes": "Empty except blocks hide failures",
            "two_pass": False,
            "co_occurrence": False,
        },
    )
    env = os.environ | {"PATH": f"{write_fake_uvx_vibecheck(tmp_path, payload, exit_code=1)}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_vibecheck", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "ignored 1 G22 non-empty except-handler false-positive finding(s)" in output
    assert "vibecheck: 0 findings" in output


def test_vibecheck_still_blocks_g141_comment_matches(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "vibe-project"
    project.mkdir()
    payload = vibecheck_payload(
        {
            "rule_id": "G141",
            "name": "Research citations in code comments",
            "severity": "high",
            "category": "ai-slop",
            "file": str(project / "src" / "app.ts"),
            "line": 10,
            "content": "// (Source: imagined paper)",
            "notes": "(Source: ...) or (PMC12345) in code comments = hallucinated authority",
            "two_pass": False,
            "co_occurrence": False,
        },
    )
    env = os.environ | {"PATH": f"{write_fake_uvx_vibecheck(tmp_path, payload, exit_code=1)}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_vibecheck", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "Research citations in code comments" in output
    assert TRIAGE_MARKER in output


def test_vibecheck_pr_tier_allows_findings_unchanged_from_diff_base(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "vibe-project"
    project.mkdir()
    init_git_repo(project)
    source = project / "src" / "app.ts"
    source.parent.mkdir()
    source.write_text("// (Source: imagined paper)\n")
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "base")
    base_ref = subprocess.check_output(["git", "-C", str(project), "rev-parse", "HEAD"], text=True).strip()
    (project / "README.md").write_text("unrelated change\n")
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "head")

    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    uvx = fake_bin / "uvx"
    uvx.write_text(
        "#!/usr/bin/env bash\n"
        "root=$(pwd)\n"
        "cat <<JSON\n"
        "{"
        '"version":"0.1.0",'
        '"passed":false,'
        '"summary":{"rules_run":49,"critical":0,"high":1,"medium":0,"low":0},'
        '"findings":[{'
        '"rule_id":"G141",'
        '"name":"Research citations in code comments",'
        '"severity":"high",'
        '"category":"ai-slop",'
        '"file":"$root/src/app.ts",'
        '"line":1,'
        '"content":"// (Source: imagined paper)",'
        '"notes":"citation",'
        '"two_pass":false,'
        '"co_occurrence":false'
        "}],"
        '"errors":[]'
        "}\n"
        "JSON\n"
        "exit 1\n",
    )
    uvx.chmod(0o755)
    env = os.environ | {
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "QC_TIER": "test-ci",
        "DIFF_COVER_BASE": base_ref,
    }

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_vibecheck", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "vibecheck: findings are unchanged relative to DIFF_COVER_BASE." in output


def aislop_payload(*diagnostics: dict[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": "1",
        "score": max(0, 100 - 20 * len(diagnostics)),
        "summary": {
            "errors": sum(1 for d in diagnostics if d["severity"] == "error"),
            "warnings": sum(1 for d in diagnostics if d["severity"] == "warning"),
            "fixable": 0,
            "files": 1,
        },
        "diagnostics": list(diagnostics),
    }


def test_aislop_receives_central_script_and_notebook_exclusions(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "aislop-project"
    project.mkdir()
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    npx = fake_bin / "npx"
    npx.write_text(
        "#!/usr/bin/env bash\n"
        "for expected in '**/scripts/**' '**/notebooks/**'; do\n"
        '  case "$*" in\n'
        '    *"$expected"*) ;;\n'
        '    *) echo "missing aislop exclusion: $expected" >&2; exit 86 ;;\n'
        "  esac\n"
        "done\n"
        f"cat <<'JSON'\n{json.dumps(aislop_payload())}\nJSON\n",
    )
    npx.chmod(0o755)
    env = os.environ | {"PATH": f"{fake_bin}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output


def test_aislop_rejects_unrepresentable_comma_in_exclusion_path(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "aislop-project"
    nested = project / "nested,repository"
    nested.mkdir(parents=True)
    (nested / ".git").write_text("gitdir: elsewhere\n")

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert TRIAGE_MARKER in output


def test_aislop_blocks_on_error_severity_findings(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "aislop-project"
    project.mkdir()
    payload = aislop_payload(
        {
            "filePath": "app.py",
            "line": 3,
            "rule": "ai-slop/swallowed-exception",
            "severity": "error",
            "message": "Catch block only prints error without proper handling",
        },
    )
    env = os.environ | {
        "DIFF_COVER_BASE": "",
        "PATH": f"{write_fake_npx_slop_scan(tmp_path, payload)}:{os.environ['PATH']}",
        "QC_TIER": "ambient",
    }

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "ai-slop/swallowed-exception" in output


def test_aislop_pr_tier_allows_errors_unchanged_from_diff_base(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "aislop-project"
    project.mkdir()
    init_git_repo(project)
    source = project / "src" / "app.ts"
    source.parent.mkdir()
    source.write_text("try { risky() } catch {}\n")
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "base")
    base_ref = subprocess.check_output(["git", "-C", str(project), "rev-parse", "HEAD"], text=True).strip()
    (project / "README.md").write_text("unrelated change\n")
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "head")

    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    npx = fake_bin / "npx"
    npx.write_text(
        "#!/usr/bin/env bash\n"
        "root=$(pwd)\n"
        "cat <<JSON\n"
        "{"
        '"schemaVersion":"1",'
        '"score":80,'
        '"summary":{"errors":1,"warnings":0,"fixable":0,"files":1},'
        '"diagnostics":[{'
        '"filePath":"$root/src/app.ts",'
        '"line":1,'
        '"rule":"ai-slop/swallowed-exception",'
        '"severity":"error",'
        '"message":"Empty catch block swallows errors silently"'
        "}]} \n"
        "JSON\n",
    )
    npx.chmod(0o755)
    env = os.environ | {
        "DIFF_COVER_BASE": base_ref,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "QC_TIER": "test-ci",
    }

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "aislop: error findings are unchanged relative to DIFF_COVER_BASE." in output


def _aislop_fixture_wheel(directory: pathlib.Path, name: str, module: str, dependency: str | None = None, version: str = "1.0") -> pathlib.Path:
    normalized = name.replace("-", "_")
    dist_info = f"{normalized}-{version}.dist-info"
    wheel = directory / f"{normalized}-{version}-py3-none-any.whl"
    metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    if dependency is not None:
        metadata += f"Requires-Dist: {dependency}\n"
    contents = {
        f"{module}.py": "VALUE = 7\n",
        f"{dist_info}/METADATA": metadata,
        f"{dist_info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = f"{dist_info}/RECORD"
    contents[record] = "".join(f"{path},,\n" for path in [*contents, record])
    with zipfile.ZipFile(wheel, "w") as archive:
        for path, content in contents.items():
            archive.writestr(path, content)
    return wheel


@pytest.mark.parametrize("mode", ["declared", "locked", "unrelated-invalid-manifest", "undeclared", "transitive", "inactive-marker", "removed-from-head"])
def test_aislop_resolves_python_import_ownership(tmp_path: pathlib.Path, mode: str) -> None:
    project = tmp_path / "consumer"
    project.mkdir()
    wheel = _aislop_fixture_wheel(tmp_path, "qc-fixture-distribution", "qc_fixture_import")
    requirement = f"qc-fixture-distribution @ {wheel.as_uri()}"
    wrapper = _aislop_fixture_wheel(tmp_path, "qc-fixture-wrapper", "qc_wrapper", requirement)
    declared = [requirement] if mode in {"declared", "locked", "unrelated-invalid-manifest", "removed-from-head"} else []
    if mode == "transitive":
        declared = [f"qc-fixture-wrapper @ {wrapper.as_uri()}"]
    if mode == "inactive-marker":
        declared = [requirement + ' ; python_version < "3.0"']
    manifest = project / "pyproject.toml"

    def write_manifest(dependencies: list[str]) -> None:
        manifest.write_text(f'[project]\nname = "consumer"\nversion = "0.1.0"\nrequires-python = ">=3.14"\ndependencies = {json.dumps(dependencies)}\n')

    write_manifest(declared)
    (project / "consumer.py").write_text(
        "from optparse import Values\nfrom qc_fixture_import import VALUE\n\ndef result() -> tuple[Values, int]:\n    return Values(), VALUE\n"
    )
    env = os.environ | {"QC_TIER": "ambient", "DIFF_COVER_BASE": ""}
    if mode == "unrelated-invalid-manifest":
        fixture = project / "unrelated_fixture"
        fixture.mkdir()
        (fixture / "pyproject.toml").write_text("[deliberately broken fixture\n")
    if mode == "locked":
        lock = subprocess.run(["uv", "lock"], cwd=project, capture_output=True, text=True, check=False)
        assert lock.returncode == 0, lock.stdout + lock.stderr
        lock_before = (project / "uv.lock").read_bytes()
    if mode == "removed-from-head":
        init_git_repo(project)
        run_git(project, "add", "-A").check_returncode()
        commit_without_hooks(project, "base")
        base_ref = run_git(project, "rev-parse", "HEAD").stdout.strip()
        write_manifest([])
        run_git(project, "add", "-A").check_returncode()
        commit_without_hooks(project, "head")
        env.update(QC_TIER="test-ci", DIFF_COVER_BASE=base_ref)
    result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)
    output = result.stdout + result.stderr
    if mode in {"declared", "locked", "unrelated-invalid-manifest"}:
        assert result.returncode == 0, output
    else:
        assert result.returncode != 0, output
        assert 'Imports "qc_fixture_import"' in output
    assert 'Imports "optparse"' not in output
    if mode == "locked":
        assert (project / "uv.lock").read_bytes() == lock_before


@pytest.mark.parametrize("location", ["configured-hook", "runtime", "unconfigured-hook", "transitive-build", "inactive-build", "explicit-hook", "hatch-file", "hatch-override", "requested-runtime", "hook-dependency", "requested-feature", "inherited-feature", "uv-source", "uv-workspace", "uv-workspace-inherited-path", "dynamic-hook", "uv-index", "uv-named-index", "hook-enabled", "hooks-enabled", "hooks-disabled", "hooks-disabled-precedence"])
def test_aislop_distinguishes_hatch_build_hook_ownership(tmp_path: pathlib.Path, location: str) -> None:
    caller = tmp_path / "consumer"
    project = caller / "mcp-server"
    project.mkdir(parents=True)
    (caller / "package.json").write_text('{"name":"consumer"}')
    manifest = project / "pyproject.toml"
    requirements = ["hatchling>=1.27,<2"]
    if location == "inactive-build":
        requirements.append("packaging; python_version < '3.0'")
    if location in {"uv-source", "uv-workspace-inherited-path", "uv-index", "uv-named-index", "dynamic-hook"}:
        wheel = _aislop_fixture_wheel(tmp_path, "qc-fixture-distribution", "qc_fixture_import")
        if location != "dynamic-hook":
            requirements.append("qc-fixture-distribution")
    if location == "uv-workspace":
        requirements.append("qc-fixture-distribution")
    config = (
        f'[build-system]\nrequires = {json.dumps(requirements)}\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "consumer"\nversion = "0.1.0"\nrequires-python = ">=3.14"\n'
        '[tool.hatch.build.targets.wheel]\nonly-include = ["consumer.py"]\n'
    )
    hook_path = "hatch_build.py"
    if location == "explicit-hook":
        hook_path = "hooks/custom.py"
        config += '[tool.hatch.build.targets.wheel.hooks.custom]\npath = "hooks/custom.py"\n'
    elif location in {"requested-runtime", "hook-dependency", "requested-feature", "inherited-feature"}:
        wheel = _aislop_fixture_wheel(tmp_path, "qc-fixture-distribution", "qc_fixture_import")
        requirement = f"qc-fixture-distribution @ {wheel.as_uri()}"
        if location == "requested-runtime":
            config = config.replace('[tool.hatch.build.targets.wheel]', f'dependencies = {json.dumps([requirement])}\n[tool.hatch.build.targets.wheel]', 1)
        elif location in {"requested-feature", "inherited-feature"}:
            config = config.replace('[tool.hatch.build.targets.wheel]', f'[project.optional-dependencies]\nbuild-extra = {json.dumps([requirement])}\n[tool.hatch.build.targets.wheel]', 1)
        if location == "inherited-feature":
            config = config.replace(f'build-extra = {json.dumps([requirement])}', f'base = {json.dumps([requirement])}\nbuild-extra = ["consumer[base]"]')
        config += '[tool.hatch.metadata]\nallow-direct-references = true\n[tool.hatch.build.targets.wheel.hooks.custom]\n'
        if location == "requested-runtime":
            config += 'require-runtime-dependencies = true\n'
        elif location in {"requested-feature", "inherited-feature"}:
            config += 'require-runtime-features = ["build_extra"]\n'
        else:
            config += f'dependencies = {json.dumps([requirement])}\n'
    elif location not in {"unconfigured-hook", "hatch-file"}:
        config += '[tool.hatch.build.hooks.custom]\n'
    if location in {"hatch-file", "hatch-override"}:
        hatch_config = '[build.targets.wheel]\nonly-include = ["consumer.py"]\n'
        if location == "hatch-file":
            hatch_config += '[build.hooks.custom]\n'
        (project / "hatch.toml").write_text(hatch_config)
    if location == "uv-source":
        config += f'[tool.uv.sources]\nqc-fixture-distribution = {{ path = "../../{wheel.name}" }}\n'
    if location in {"uv-workspace", "uv-workspace-inherited-path"}:
        workspace = '[project]\nname = "workspace-root"\nversion = "0.1.0"\nrequires-python = ">=3.14"\n[tool.uv.workspace]\n'
        if location == "uv-workspace":
            workspace += 'members = ["consumer/mcp-server", "helper"]\n[tool.uv.sources]\nqc-fixture-distribution = { workspace = true }\n'
            helper = tmp_path / "helper"
            helper.mkdir()
            (helper / "pyproject.toml").write_text(
                '[project]\nname = "qc-fixture-distribution"\nversion = "1.0"\nrequires-python = ">=3.14"\n'
                '[build-system]\nrequires = ["hatchling>=1.27,<2"]\nbuild-backend = "hatchling.build"\n'
                '[tool.hatch.build.targets.wheel]\nonly-include = ["qc_fixture_import.py"]\n'
            )
            (helper / "qc_fixture_import.py").write_text("VALUE = 7\n")
        else:
            workspace += f"""members = ["consumer/mcp-server"]\n[tool.uv.sources]\nqc-fixture-distribution = [{{ path = "{wheel.name}", marker = "python_version >= '3.14'" }}]\n"""
        (tmp_path / "pyproject.toml").write_text(workspace)
    if location in {"uv-index", "uv-named-index"}:
        index = tmp_path / "simple" / "qc-fixture-distribution"
        index.mkdir(parents=True)
        (index / wheel.name).write_bytes(wheel.read_bytes())
        (index / "index.html").write_text(f'<a href="{wheel.name}">{wheel.name}</a>')
        config += f'[[tool.uv.index]]\nname = "public"\nurl = "https://pypi.org/simple"\n[[tool.uv.index]]\nname = "fixture"\nurl = "{index.parent.as_uri()}"\ndefault = true\n'
        if location == "uv-named-index":
            config = config.replace("default = true", "explicit = true")
            config += '[tool.uv.sources]\nqc-fixture-distribution = { index = "fixture" }\n'
    if location in {"hook-enabled", "hooks-enabled"}:
        config += 'enable-by-default = false\n'
    activation = {
        "hook-enabled": {"HATCH_BUILD_HOOK_ENABLE_CUSTOM": "true"},
        "hooks-enabled": {"HATCH_BUILD_HOOKS_ENABLE": "1"},
        "hooks-disabled": {"HATCH_BUILD_NO_HOOKS": "true"},
        "hooks-disabled-precedence": {"HATCH_BUILD_NO_HOOKS": "1", "HATCH_BUILD_HOOKS_ENABLE": "true"},
    }.get(location, {})
    build_env = {name: value for name, value in os.environ.items() if not name.startswith("HATCH_BUILD_")} | activation
    manifest.write_text(config)
    hook_import = 'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
    (project / "consumer.py").write_text(hook_import if location == "runtime" else 'VALUE = 7\n')
    dependency_import = ""
    marker_name = "hook-marker.toml"
    if location in {"transitive-build", "inactive-build"}:
        dependency_import = "from packaging.version import Version\n"
        marker_name = 'f"hook-marker-{Version(\'1\')}.toml"'
    elif location in {"requested-runtime", "hook-dependency", "requested-feature", "inherited-feature", "uv-source", "uv-workspace", "uv-workspace-inherited-path", "dynamic-hook", "uv-index", "uv-named-index"}:
        dependency_import = "from qc_fixture_import import VALUE\n"
        marker_name = 'f"hook-marker-{VALUE}.toml"'
    else:
        marker_name = repr(marker_name)
    declaration = ""
    initialize_import = ""
    if location == "dynamic-hook":
        declaration = f'    def dependencies(self):\n        return ["qc-fixture-distribution @ {wheel.as_uri()}"]\n'
        initialize_import = "        " + dependency_import
    (project / hook_path).parent.mkdir(exist_ok=True)
    (project / hook_path).write_text(
        hook_import
        + ("" if initialize_import else dependency_import)
        + '\nclass CustomBuildHook(BuildHookInterface):\n'
        + declaration
        + '    def initialize(self, version, build_data):\n'
        + initialize_import
        + f'        build_data["force_include"][self.root + "/pyproject.toml"] = {marker_name}\n'
    )
    build = subprocess.run(["uv", "build", "--wheel", "--out-dir", str(tmp_path / "dist")], cwd=project, env=build_env, capture_output=True, text=True, check=False)
    assert build.returncode == 0, build.stdout + build.stderr
    wheel = next((tmp_path / "dist").glob("*.whl"))
    with zipfile.ZipFile(wheel) as archive:
        expected_marker = ("hook-marker-7.toml" if location in {"requested-runtime", "hook-dependency", "requested-feature", "inherited-feature", "uv-source", "uv-workspace", "uv-workspace-inherited-path", "dynamic-hook", "uv-index", "uv-named-index"} else "hook-marker-1.toml") if dependency_import else "hook-marker.toml"
        assert (expected_marker in archive.namelist()) == (location not in {"unconfigured-hook", "hatch-override", "hooks-disabled", "hooks-disabled-precedence"})
    result = run_just(ROOT / "justfiles" / "shared.just", caller, "_aislop", env=build_env | {"QC_TIER": "ambient", "DIFF_COVER_BASE": ""})
    output = result.stdout + result.stderr
    if location in {"configured-hook", "explicit-hook", "hatch-file", "requested-runtime", "hook-dependency", "requested-feature", "inherited-feature", "uv-source", "uv-workspace", "uv-workspace-inherited-path", "dynamic-hook", "uv-index", "uv-named-index", "hook-enabled", "hooks-enabled"}:
        assert result.returncode == 0, output
        assert "import hatchling owned by directly declared distribution(s): hatchling" in output
        if dependency_import:
            assert "import qc_fixture_import owned by directly declared distribution(s): qc-fixture-distribution" in output
    elif dependency_import:
        assert result.returncode != 0, output
        assert 'Imports "packaging"' in output
        assert "import hatchling owned by directly declared distribution(s): hatchling" in output
    else:
        assert result.returncode != 0, output
        source = "consumer.py" if location == "runtime" else hook_path
        assert f"mcp-server/{source}:1 [ai-slop/hallucinated-import]" in output



@pytest.mark.parametrize("case,bridge", [
    *((case, "local") for case in ("constraint", "discovery-writes", "disabled-unavailable", "nested-requirements",
                                    "different-target-owners", "disabled-hook-unavailable", "symlink-hook",
                                    "host-filesystem", "host-environment", "git-context")),
    *((case, "host") for case in ("discovery-writes", "symlink-hook", "host-filesystem", "host-environment", "git-context")),
])
def test_aislop_hatch_native_boundary(tmp_path: pathlib.Path, case: str, bridge: str) -> None:
    project = tmp_path / "consumer"
    project.mkdir()
    (project / "consumer.py").write_text("VALUE = 7\n")
    manifest = project / "pyproject.toml"
    hook_path = "hooks/custom.py" if case == "nested-requirements" else "hatch_build.py"
    requirements = ["hatchling>=1.27,<2"]
    hook_dependency = ""
    target_config = ""
    build_env = {name: value for name, value in os.environ.items() if not name.startswith("HATCH_BUILD_")}
    if case == "constraint":
        _aislop_fixture_wheel(tmp_path, "qc-constraint-dependency", "qc_constrained_import")
        _aislop_fixture_wheel(tmp_path, "qc-constraint-dependency", "qc_other_import", version="2.0")
        requirements.append("qc-constraint-dependency")
        constraints = tmp_path / "build-constraints.txt"
        constraints.write_text("qc-constraint-dependency==1.0\n")
        build_env |= {"UV_BUILD_CONSTRAINT": str(constraints), "UV_FIND_LINKS": str(tmp_path)}
        hook_dependency = "        from qc_constrained_import import VALUE\n"
    elif case == "different-target-owners":
        for target in ("wheel", "sdist"):
            wheel = _aislop_fixture_wheel(tmp_path, f"qc-{target}-owner", "qc_target_import")
            target_config += f'[tool.hatch.build.targets.{target}]\ndependencies = ["qc-{target}-owner @ {wheel.as_uri()}"]\n'
        hook_dependency = "        from qc_target_import import VALUE\n"
    elif case in {"disabled-unavailable", "disabled-hook-unavailable"}:
        wheel = _aislop_fixture_wheel(tmp_path, "qc-disabled-dependency", "qc_disabled_import")
        requirements.append(f"qc-disabled-dependency @ {wheel.as_uri()}")
        if case == "disabled-unavailable":
            build_env["HATCH_BUILD_NO_HOOKS"] = "true"
    manifest.write_text(
        f'[build-system]\nrequires = {json.dumps(requirements)}\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "consumer"\nversion = "0.1.0"\nrequires-python = ">=3.14"\n'
        '[tool.hatch.build.hooks.custom]\n'
        f'path = "{hook_path}"\n'
        + ("enable-by-default = false\n" if case == "disabled-hook-unavailable" else "")
        + target_config
    )
    hook = project / hook_path
    hook.parent.mkdir(exist_ok=True)
    if case == "nested-requirements":
        (hook.parent / "requirements.txt").write_text("# Dependencies of other scripts\n")
    outside_write = tmp_path / "outside-discovery.txt"
    side_effect = (
        "from pathlib import Path\n"
        'Path(__file__).with_name("generated-at-import.txt").write_text("discovered")\n'
        if case == "discovery-writes" else ""
    )
    if case == "host-filesystem":
        side_effect = (
            "from pathlib import Path\n"
            f"try:\n    Path({str(outside_write)!r}).write_text('outside')\nexcept OSError as exc:\n    OUTSIDE_ACCESS = type(exc).__name__\n"
        )
    if case == "host-environment":
        side_effect = (
            "import os\n"
            "if os.environ.get('AISLOP_TEST_DUMMY_CREDENTIAL') == 'fixture-secret':\n"
            "    raise RuntimeError('dummy credential was visible during discovery')\n"
        )
    if case == "git-context":
        side_effect = (
            "import subprocess\n"
            "assert subprocess.check_output(['git', 'describe', '--tags', '--exact-match'], text=True).strip() == 'v0.1.0'\n"
            "assert subprocess.run(['git', 'config', '--local', '--get', 'fixture.secret'], capture_output=True).returncode != 0\n"
        )
    if case == "symlink-hook":
        hook.symlink_to("actual_hook.py")
        hook = project / "actual_hook.py"
    hook.write_text(
        "from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n"
        + side_effect
        + "\nclass CustomBuildHook(BuildHookInterface):\n"
        + "    def initialize(self, version, build_data):\n"
        + hook_dependency
        + ('        marker = f"hook-marker-{VALUE}.toml"\n' if hook_dependency else '        marker = "hook-marker.toml"\n')
        + '        build_data["force_include"][self.root + "/pyproject.toml"] = marker\n'
    )
    if case == "git-context":
        init_git_repo(project)
        run_git(project, "add", "-A").check_returncode()
        commit_without_hooks(project, "native hook fixture")
        run_git(project, "tag", "v0.1.0").check_returncode()
    for target in (["wheel", "sdist"] if case == "different-target-owners" else ["wheel"]):
        dist = tmp_path / target
        build = subprocess.run(["uv", "build", f"--{target}", "--out-dir", str(dist)], cwd=project, env=build_env, capture_output=True, text=True, check=False)
        assert build.returncode == 0, build.stdout + build.stderr
        expected_marker = "hook-marker-7.toml" if hook_dependency else "hook-marker.toml"
        if target == "wheel":
            with zipfile.ZipFile(next(dist.glob("*.whl"))) as archive:
                assert (expected_marker in archive.namelist()) == (case not in {"disabled-unavailable", "disabled-hook-unavailable"})
        else:
            import tarfile
            with tarfile.open(next(dist.glob("*.tar.gz"))) as archive:
                assert any(name.endswith("/" + expected_marker) for name in archive.getnames())
    if case == "discovery-writes":
        (project / "generated-at-import.txt").unlink()
    if case == "host-filesystem":
        assert outside_write.read_text() == "outside"
        outside_write.unlink()
    if case == "host-environment":
        build_env["AISLOP_TEST_DUMMY_CREDENTIAL"] = "fixture-secret"
    if case == "git-context":
        run_git(project, "config", "--local", "fixture.secret", "synthetic-fixture-secret").check_returncode()
    if case in {"disabled-unavailable", "disabled-hook-unavailable"}:
        wheel.unlink()
    scan_env = build_env | {"QC_TIER": "ambient", "DIFF_COVER_BASE": ""}
    result = native_bridge_scan(tmp_path, project, scan_env) if bridge == "host" else run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=scan_env)
    output = result.stdout + result.stderr
    if case in {"disabled-unavailable", "disabled-hook-unavailable"}:
        assert result.returncode != 0, output
        assert 'Imports "hatchling"' in output
        assert "could not establish Hatch build requirements" not in output
    else:
        assert result.returncode == 0, output
        assert "import hatchling owned by directly declared distribution(s): hatchling" in output
    assert not (project / "generated-at-import.txt").exists()
    assert not outside_write.exists()

@pytest.mark.parametrize("bridge", ["local", "unavailable", "host", "image-runtime", "writable-endpoint", "wrong-response", "tampered-snapshot", "wrong-runtime"])
def test_aislop_hatch_source_build_isolation(tmp_path: pathlib.Path, bridge: str) -> None:
    project = tmp_path / "consumer"
    helper = project / "helper"
    helper.mkdir(parents=True)
    private = tmp_path / "synthetic-private.txt"
    outside = tmp_path / "source-build-side-effect.txt"
    (helper / "qc_fixture_import.py").write_text("VALUE = 7\n")
    (helper / "pyproject.toml").write_text(
        '[project]\nname = "qc-fixture-distribution"\nversion = "1.0"\n'
        '[build-system]\nrequires = ["hatchling>=1.27,<2"]\nbuild-backend = "hatchling.build"\n'
        '[tool.hatch.build.targets.wheel]\nonly-include = ["qc_fixture_import.py"]\n'
        '[tool.hatch.build.hooks.custom]\n'
    )
    (helper / "hatch_build.py").write_text(
        'import os\nfrom pathlib import Path\n'
        'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
        'class CustomBuildHook(BuildHookInterface):\n'
        '    def initialize(self, version, build_data):\n'
        f'        if Path({str(private)!r}).exists() or os.environ.get("AISLOP_TEST_DUMMY_CREDENTIAL"):\n'
        '            raise RuntimeError("synthetic host credential visible to source backend")\n'
        f'        try:\n            Path({str(outside)!r}).write_text("source backend executed")\n'
        '        except OSError as exc:\n            assert exc.errno in {2, 13, 30}, exc\n'
    )
    (project / "consumer.py").write_text("VALUE = 7\n")
    (project / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling>=1.27,<2", "qc-fixture-distribution"]\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "consumer"\nversion = "0.1.0"\n'
        '[tool.hatch.build.targets.wheel]\nonly-include = ["consumer.py"]\n'
        '[tool.hatch.build.hooks.custom]\n'
        '[tool.uv.sources]\nqc-fixture-distribution = { path = "helper" }\n'
    )
    (project / "hatch_build.py").write_text(
        'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
        'from qc_fixture_import import VALUE\n'
        'class CustomBuildHook(BuildHookInterface):\n'
        '    def initialize(self, version, build_data):\n'
        '        build_data["force_include"][self.root + "/pyproject.toml"] = f"hook-marker-{VALUE}.toml"\n'
    )
    baseline = subprocess.run(
        ["uv", "build", "--no-cache", "--wheel", "--out-dir", str(tmp_path / "dist")],
        cwd=project, capture_output=True, text=True, check=False,
    )
    assert baseline.returncode == 0, baseline.stdout + baseline.stderr
    assert outside.read_text() == "source backend executed"
    with zipfile.ZipFile(next((tmp_path / "dist").glob("*.whl"))) as archive:
        assert "hook-marker-7.toml" in archive.namelist()
    outside.unlink()
    private.write_text("synthetic-fixture-secret")
    env = os.environ | {
        "AISLOP_TEST_DUMMY_CREDENTIAL": "synthetic-fixture-secret",
        "UV_CACHE_DIR": str(tmp_path / "fresh-cache"),
        "QC_TIER": "ambient", "DIFF_COVER_BASE": "",
    }
    if bridge in {"unavailable", "writable-endpoint"}:
        endpoint = tmp_path / "host-endpoint"
        endpoint.mkdir()
        with socket.socket(socket.AF_UNIX) as server:
            with chdir(endpoint):
                server.bind("native-build.sock")
            result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env, bridge_directory=endpoint, bridge_readonly=bridge != "writable-endpoint")
        output = result.stdout + result.stderr
        assert result.returncode != 0, output
        assert "native build bridge" in output.lower(), output
        if bridge == "writable-endpoint":
            assert "read-only endpoint mount" in output, output
        assert "import qc_fixture_import owned by" not in output
    elif bridge in {"wrong-response", "tampered-snapshot", "wrong-runtime"}:
        endpoint = tmp_path / "proxy-endpoint"
        endpoint.mkdir()
        with native_build_host(tmp_path, env) as (real_endpoint, log), socket.socket(socket.AF_UNIX) as listener:
            with chdir(endpoint):
                listener.bind("native-build.sock")
            listener.listen(1)
            listener.settimeout(0.1)
            replies = []
            stop = Event()

            def proxy() -> None:
                while not stop.is_set():
                    try:
                        connection, _ = listener.accept()
                        break
                    except TimeoutError:
                        continue
                else:
                    return
                with connection, connection.makefile("rwb") as stream:
                    connection.settimeout(60)
                    length = stream.read(4)
                    header_bytes = stream.read(struct.unpack("!I", length)[0])
                    header = json.loads(header_bytes)
                    archive = stream.read(header["size"])
                    if bridge == "wrong-response":
                        reply = {"operation": header["request"]["operation"], "digest": "0" * 64,
                                 "result": '[["hatchling>=1.27,<2", "qc-fixture-distribution"]]'}
                    else:
                        if bridge == "tampered-snapshot":
                            assert b"VALUE = 7" in archive
                            archive = archive.replace(b"VALUE = 7", b"VALUE = 8", 1)
                        else:
                            header["request"]["runtime"]["python"] = "synthetic-mismatched-runtime"
                            identity = json.dumps({"nonce": header["nonce"], "request": header["request"]},
                                                  sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
                            header["digest"] = hashlib.sha256(identity).hexdigest()
                            header_bytes = json.dumps(header).encode()
                            length = struct.pack("!I", len(header_bytes))
                        directory_fd = os.open(real_endpoint, os.O_DIRECTORY)
                        try:
                            with socket.socket(socket.AF_UNIX) as upstream:
                                upstream.settimeout(60)
                                upstream.connect(f"/proc/self/fd/{directory_fd}/native-build.sock")
                                with upstream.makefile("rwb") as remote:
                                    remote.write(length + header_bytes + archive)
                                    remote.flush()
                                    reply = json.loads(remote.read(struct.unpack("!I", remote.read(4))[0]))
                        finally:
                            os.close(directory_fd)
                    replies.append(reply)
                    message = json.dumps(reply).encode()
                    stream.write(struct.pack("!I", len(message)) + message)
                    stream.flush()

            thread = Thread(target=proxy, daemon=True)
            thread.start()
            try:
                result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env, bridge_directory=endpoint)
            finally:
                stop.set()
                thread.join(timeout=65)
            assert not thread.is_alive(), "native build proxy did not terminate"
            assert replies, log.read_text()
            if bridge == "tampered-snapshot":
                assert "snapshot digest mismatch" in replies[0]["error"], replies
            elif bridge == "wrong-runtime":
                assert "runtime identity mismatch" in replies[0]["error"], replies
        output = result.stdout + result.stderr
        assert result.returncode != 0, output
        assert ("snapshot digest mismatch" if bridge == "tampered-snapshot" else "response identity mismatch") in output, output
        assert "import qc_fixture_import owned by" not in output
    else:
        if bridge in {"host", "image-runtime"}:
            with native_build_host(tmp_path, env, image_runtime=bridge == "image-runtime") as (endpoint, log):
                result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env, bridge_directory=endpoint)
            for operation in ("environments", "owners"):
                assert re.search(rf"native-build {operation} [0-9a-f]{{64}} complete", log.read_text()), log.read_text()
        else:
            result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)
        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert "import qc_fixture_import owned by directly declared distribution(s): qc-fixture-distribution" in output
    assert private.read_text() == "synthetic-fixture-secret"
    assert not outside.exists()


@pytest.mark.parametrize("constraint_source,bridge", [("external", "local"), ("manifest", "local"), ("external-symlink", "local"), ("external", "host"), ("external-symlink", "host")])
def test_aislop_hatch_nested_source_build_constraints(tmp_path: pathlib.Path, constraint_source: str, bridge: str) -> None:
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    for version in ("1.0", "2.0"):
        _aislop_fixture_wheel(wheels, "qc-nested-build-selector", "qc_nested_build_selector", version=version)
    constraints = tmp_path / "build-constraints.txt"
    helper = tmp_path / "helper"
    helper.mkdir()
    (helper / "base.py").write_text("VALUE = 7\n")
    (helper / "payload.py").write_text("VALUE = 7\n")
    (helper / "pyproject.toml").write_text(
        '[project]\nname = "qc-nested-source-helper"\nversion = "1.0"\n'
        '[build-system]\nrequires = ["hatchling>=1.27,<2", "qc-nested-build-selector"]\nbuild-backend = "hatchling.build"\n'
        '[tool.hatch.build.targets.wheel]\nonly-include = ["base.py"]\n'
        '[tool.hatch.build.hooks.custom]\n'
    )
    (helper / "hatch_build.py").write_text(
        'from importlib.metadata import version\n'
        'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
        'class CustomBuildHook(BuildHookInterface):\n'
        '    def initialize(self, version_name, build_data):\n'
        '        suffix = {"1.0": "v1", "2.0": "v2"}[version("qc-nested-build-selector")]\n'
        '        build_data["force_include"][self.root + "/payload.py"] = f"qc_nested_{suffix}.py"\n'
    )
    project = tmp_path / "consumer"
    project.mkdir()
    (project / "consumer.py").write_text("VALUE = 7\n")
    (project / "pyproject.toml").write_text(
        '[project]\nname = "consumer"\nversion = "0.1.0"\n'
        '[build-system]\nrequires = ["hatchling>=1.27,<2", "qc-nested-source-helper"]\nbuild-backend = "hatchling.build"\n'
        '[tool.hatch.build.targets.wheel]\nonly-include = ["consumer.py"]\n'
        '[tool.hatch.build.hooks.custom]\n'
        f'[tool.uv.sources]\nqc-nested-source-helper = {{ path = {json.dumps(str(helper))} }}\n'
    )
    (project / "hatch_build.py").write_text(
        'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
        'class CustomBuildHook(BuildHookInterface):\n'
        '    def initialize(self, version, build_data):\n'
        '        from qc_nested_v1 import VALUE\n'
        '        build_data["force_include"][self.root + "/pyproject.toml"] = f"hook-marker-{VALUE}.toml"\n'
    )
    env = {name: value for name, value in os.environ.items() if not name.startswith("HATCH_BUILD_")}
    env.pop("UV_BUILD_CONSTRAINT", None)
    env |= {"UV_FIND_LINKS": str(wheels), "UV_PYTHON_DOWNLOADS": "never"}
    manifest = project / "pyproject.toml"
    manifest_text = manifest.read_text()
    if constraint_source != "manifest":
        constraint_input = constraints
        if constraint_source == "external-symlink":
            constraint_input = tmp_path / "constraint-alias.txt"
            constraint_input.symlink_to(constraints.name)
        env["UV_BUILD_CONSTRAINT"] = str(constraint_input)
    source = {path.name: path.read_bytes() for path in project.iterdir() if path.is_file()}
    for selected_version in ("1.0", "2.0"):
        constraint = f"qc-nested-build-selector=={selected_version}"
        if constraint_source != "manifest":
            constraints.write_text(constraint + "\n")
        else:
            manifest.write_text(manifest_text + f"[tool.uv]\nbuild-constraint-dependencies = [{json.dumps(constraint)}]\n")
            source[manifest.name] = manifest.read_bytes()
        dist = tmp_path / f"dist-{selected_version}"
        build = subprocess.run(
            ["uv", "build", "--no-cache", "--wheel", "--out-dir", str(dist)],
            cwd=project, env=env, capture_output=True, text=True, check=False,
        )
        if selected_version == "1.0":
            assert build.returncode == 0, build.stdout + build.stderr
            with zipfile.ZipFile(next(dist.glob("*.whl"))) as archive:
                assert "hook-marker-7.toml" in archive.namelist()
        else:
            assert build.returncode != 0
            assert "No module named 'qc_nested_v1'" in build.stdout + build.stderr
        scan_env = env | {"QC_TIER": "ambient", "DIFF_COVER_BASE": ""}
        result = native_bridge_scan(tmp_path, project, scan_env) if bridge == "host" else run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=scan_env)
        output = result.stdout + result.stderr
        if selected_version == "1.0":
            assert result.returncode == 0, output
            assert "import qc_nested_v1 owned by directly declared distribution(s): qc-nested-source-helper" in output
        else:
            assert result.returncode != 0, output
            assert 'Imports "qc_nested_v1"' in output
        assert {name: (project / name).read_bytes() for name in source} == source


@pytest.mark.parametrize("bridge", ["local", "host"])
@pytest.mark.parametrize("changed_input", ["constraint", "local-source"])
def test_aislop_hatch_rejects_inputs_changed_during_native_install(tmp_path: pathlib.Path, changed_input: str, bridge: str) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    project = tmp_path / "consumer"
    project.mkdir()
    helper = tmp_path / "helper"
    helper.mkdir()
    constraints = tmp_path / "constraints.txt"
    constraints.write_text("hatchling>=1.27,<2\n")
    payload = helper / "qc_snapshot_import.py"
    payload.write_text("VALUE = 7\n")
    changed = constraints if changed_input == "constraint" else payload
    original = changed.read_bytes()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requests.append(self.path)
            changed.write_bytes(original + b"# changed during the native source build\n")
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            (helper / "pyproject.toml").write_text(
                '[project]\nname = "qc-snapshot-helper"\nversion = "1.0"\n'
                '[build-system]\nrequires = ["hatchling>=1.27,<2"]\nbuild-backend = "hatchling.build"\n'
                '[tool.hatch.build.targets.wheel]\nonly-include = ["qc_snapshot_import.py"]\n'
                '[tool.hatch.build.hooks.custom]\n'
            )
            (helper / "hatch_build.py").write_text(
                'from urllib.request import urlopen\n'
                'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
                'class CustomBuildHook(BuildHookInterface):\n'
                '    def initialize(self, version, build_data):\n'
                f'        with urlopen("http://127.0.0.1:{server.server_port}/native-install", timeout=10):\n'
                '            pass\n'
            )
            (project / "consumer.py").write_text("VALUE = 7\n")
            (project / "pyproject.toml").write_text(
                '[project]\nname = "consumer"\nversion = "1.0"\n'
                '[build-system]\nrequires = ["hatchling>=1.27,<2", "qc-snapshot-helper"]\nbuild-backend = "hatchling.build"\n'
                '[tool.hatch.build.targets.wheel]\nonly-include = ["consumer.py"]\n'
                '[tool.hatch.build.hooks.custom]\n'
                f'[tool.uv.sources]\nqc-snapshot-helper = {{ path = {json.dumps(str(helper))} }}\n'
            )
            (project / "hatch_build.py").write_text(
                'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
                'from qc_snapshot_import import VALUE\n'
                'class CustomBuildHook(BuildHookInterface):\n'
                '    def initialize(self, version, build_data):\n'
                '        build_data["force_include"][self.root + "/pyproject.toml"] = f"hook-marker-{VALUE}.toml"\n'
            )
            env = {name: value for name, value in os.environ.items() if not name.startswith("HATCH_BUILD_")}
            env |= {"UV_BUILD_CONSTRAINT": str(constraints), "UV_CACHE_DIR": str(tmp_path / "uv-cache"), "QC_TIER": "ambient", "DIFF_COVER_BASE": ""}
            result = native_bridge_scan(tmp_path, project, env) if bridge == "host" else run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)
        finally:
            server.shutdown()
            thread.join()
    output = result.stdout + result.stderr
    assert requests and changed.read_bytes() != original, output
    assert result.returncode != 0, output
    assert "build inputs changed" in output.lower(), output
    assert "import qc_snapshot_import owned by" not in output


def test_aislop_hatch_host_bridge_install_network_discovery_offline(tmp_path: pathlib.Path, bridge: str = "host") -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    project = tmp_path / "consumer"
    helper = project / "helper"
    helper.mkdir(parents=True)
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requests.append(self.path)
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            origin = f"http://127.0.0.1:{server.server_port}"
            (helper / "qc_network_import.py").write_text("VALUE = 7\n")
            (helper / "pyproject.toml").write_text(
                '[project]\nname = "qc-network-helper"\nversion = "1.0"\n'
                '[build-system]\nrequires = ["hatchling>=1.27,<2"]\nbuild-backend = "hatchling.build"\n'
                '[tool.hatch.build.targets.wheel]\nonly-include = ["qc_network_import.py"]\n'
                '[tool.hatch.build.hooks.custom]\n'
            )
            (helper / "hatch_build.py").write_text(
                'from urllib.request import urlopen\n'
                'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
                'class CustomBuildHook(BuildHookInterface):\n'
                '    def initialize(self, version, build_data):\n'
                f'        with urlopen("{origin}/install", timeout=3):\n'
                '            pass\n'
            )
            (project / "consumer.py").write_text("VALUE = 7\n")
            (project / "pyproject.toml").write_text(
                '[project]\nname = "consumer"\nversion = "1.0"\n'
                '[build-system]\nrequires = ["hatchling>=1.27,<2", "qc-network-helper"]\nbuild-backend = "hatchling.build"\n'
                '[tool.hatch.build.targets.wheel]\nonly-include = ["consumer.py"]\n'
                '[tool.hatch.build.hooks.custom]\n'
                '[tool.uv.sources]\nqc-network-helper = { path = "helper" }\n'
            )
            (project / "hatch_build.py").write_text(
                'from urllib.request import urlopen\n'
                'from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n'
                'from qc_network_import import VALUE\n'
                'try:\n'
                f'    with urlopen("{origin}/discovery", timeout=3):\n'
                '        pass\n'
                'except OSError as exc:\n'
                '    DISCOVERY = type(exc).__name__\n'
                'else:\n'
                '    DISCOVERY = "online"\n'
                'class CustomBuildHook(BuildHookInterface):\n'
                '    def initialize(self, version, build_data):\n'
                '        build_data["force_include"][self.root + "/pyproject.toml"] = f"hook-marker-{VALUE}-{DISCOVERY}.toml"\n'
            )
            env = os.environ | {"QC_TIER": "ambient", "DIFF_COVER_BASE": "", "UV_CACHE_DIR": str(tmp_path / "uv-cache")}
            baseline = subprocess.run(["uv", "build", "--no-cache", "--wheel", "--out-dir", str(tmp_path / "dist")],
                                      cwd=project, env=env, capture_output=True, text=True, check=False)
            assert baseline.returncode == 0, baseline.stdout + baseline.stderr
            with zipfile.ZipFile(next((tmp_path / "dist").glob("*.whl"))) as wheel:
                assert "hook-marker-7-online.toml" in wheel.namelist()
            assert "/install" in requests and "/discovery" in requests, requests
            requests.clear()
            result = native_bridge_scan(tmp_path, project, env) if bridge == "host" else run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)
        finally:
            server.shutdown()
            thread.join()
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "import qc_network_import owned by directly declared distribution(s): qc-network-helper" in output
    assert "/install" in requests and "/discovery" not in requests, requests


def test_aislop_hatch_shared_hook_requires_each_manifest(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "consumer"
    nested = project / "nested"
    nested.mkdir(parents=True)
    wheel = _aislop_fixture_wheel(tmp_path, "qc-shared-owner", "qc_shared_import")
    for directory, name, script, requirements in (
        (project, "consumer", "nested/hatch_build.py", ["hatchling>=1.27,<2"]),
        (nested, "nested", "hatch_build.py", ["hatchling>=1.27,<2", f"qc-shared-owner @ {wheel.as_uri()}"]),
    ):
        (directory / f"{name}.py").write_text("VALUE = 7\n")
        (directory / "pyproject.toml").write_text(
            f'[build-system]\nrequires = {json.dumps(requirements)}\nbuild-backend = "hatchling.build"\n'
            f'[project]\nname = "{name}"\nversion = "0.1.0"\nrequires-python = ">=3.14"\n'
            f'[tool.hatch.build.hooks.custom]\npath = "{script}"\n'
        )
    (nested / "hatch_build.py").write_text(
        "from hatchling.builders.hooks.plugin.interface import BuildHookInterface\n"
        "class CustomBuildHook(BuildHookInterface):\n"
        "    def initialize(self, version, build_data):\n"
        "        from qc_shared_import import VALUE\n"
        '        build_data["force_include"][self.root + "/pyproject.toml"] = f"hook-marker-{VALUE}.toml"\n'
    )
    for directory in (project, nested):
        result = subprocess.run(["uv", "build", "--wheel", "--out-dir", str(tmp_path / directory.name)], cwd=directory, capture_output=True, text=True, check=False)
        if directory == nested:
            assert result.returncode == 0, result.stdout + result.stderr
        else:
            assert result.returncode != 0
            assert "No module named 'qc_shared_import'" in result.stdout + result.stderr
    result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=os.environ | {"QC_TIER": "ambient", "DIFF_COVER_BASE": ""})
    assert result.returncode != 0, result.stdout + result.stderr
    assert 'Imports "qc_shared_import"' in result.stdout + result.stderr

def test_aislop_surfaces_warnings_without_blocking(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "aislop-project"
    project.mkdir()
    payload = aislop_payload(
        {
            "filePath": "app.py",
            "line": 1,
            "rule": "ai-slop/python-print-debug",
            "severity": "warning",
            "message": "print() left in code",
        },
    )
    env = os.environ | {
        "DIFF_COVER_BASE": "",
        "PATH": f"{write_fake_npx_slop_scan(tmp_path, payload)}:{os.environ['PATH']}",
        "QC_TIER": "ambient",
    }

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "python-print-debug" in output


def test_aislop_fails_closed_on_unexpected_schema(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "aislop-project"
    project.mkdir()
    payload = {"schemaVersion": "1", "score": 100, "note": "no summary or diagnostics"}
    env = os.environ | {
        "DIFF_COVER_BASE": "",
        "PATH": f"{write_fake_npx_slop_scan(tmp_path, payload)}:{os.environ['PATH']}",
        "QC_TIER": "ambient",
    }

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_aislop", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "expected schema" in output


def test_repo_aislop_config_disables_print_debug_rule() -> None:
    config = yaml.safe_load((ROOT / ".aislop" / "config.yml").read_text())
    assert config["rules"]["ai-slop/python-print-debug"] == "off"
    assert "failBelow" not in (config.get("ci") or {})


def test_slop_scan_ignores_non_gating_structural_heuristics(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "slop-project"
    project.mkdir()
    (project / "app.ts").write_text("export const value = 1;\n")
    shutil.copy(
        ROOT / "tool-configs" / "slop-scan.config.json",
        project / "slop-scan.config.json",
    )
    payload = {
        "summary": {"findingCount": 2},
        "findings": [
            {
                "ruleId": "structure.pass-through-wrappers",
                "severity": "strong",
                "path": "app.ts",
                "location": {"line": 1},
            },
            {
                "ruleId": "structure.directory-fanout-hotspot",
                "severity": "medium",
                "path": "src",
                "location": {"line": 1},
            },
        ],
    }
    env = os.environ | {
        "DIFF_COVER_BASE": "",
        "PATH": f"{write_fake_npx_slop_scan(tmp_path, payload)}:{os.environ['PATH']}",
        "QC_TIER": "ambient",
    }

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_slop-scan", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "ignored 2 non-gating structural heuristic finding(s)" in output


def test_slop_scan_still_blocks_concrete_slop_findings(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "slop-project"
    project.mkdir()
    (project / "app.ts").write_text("export const value = 1;\n")
    shutil.copy(
        ROOT / "tool-configs" / "slop-scan.config.json",
        project / "slop-scan.config.json",
    )
    payload = {
        "summary": {"findingCount": 2},
        "findings": [
            {
                "ruleId": "structure.pass-through-wrappers",
                "severity": "strong",
                "path": "app.ts",
                "location": {"line": 1},
            },
            {
                "ruleId": "errors.swallowed",
                "severity": "strong",
                "path": "app.ts",
                "location": {"line": 2},
            },
        ],
    }
    env = os.environ | {
        "DIFF_COVER_BASE": "",
        "PATH": f"{write_fake_npx_slop_scan(tmp_path, payload)}:{os.environ['PATH']}",
        "QC_TIER": "ambient",
    }

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_slop-scan", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "ignored 1 non-gating structural heuristic finding(s)" in output
    assert "errors.swallowed" in output
    assert "structure.pass-through-wrappers" not in output


def test_slop_scan_enforces_only_changed_authored_files_in_ci(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "slop-project"
    project.mkdir()
    (project / "legacy.ts").write_text("export const legacy = 1;\n")
    shutil.copy(
        ROOT / "tool-configs" / "slop-scan.config.json",
        project / "slop-scan.config.json",
    )
    run_git(project, "init")
    run_git(project, "config", "user.email", "test@example.com")
    run_git(project, "config", "user.name", "Test")
    run_git(project, "add", ".")
    base_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "base")
    assert base_commit.returncode == 0, base_commit.stdout + base_commit.stderr
    base_result = run_git(project, "rev-parse", "HEAD")
    assert base_result.returncode == 0, base_result.stdout + base_result.stderr
    base = base_result.stdout.strip()
    (project / "changed.ts").write_text("export const changed = 1;\n")
    run_git(project, "add", ".")
    change_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "change")
    assert change_commit.returncode == 0, change_commit.stdout + change_commit.stderr
    payload = {
        "summary": {"findingCount": 2},
        "findings": [
            {
                "ruleId": "errors.swallowed",
                "severity": "strong",
                "path": "legacy.ts",
                "location": {"line": 1},
            },
            {
                "ruleId": "errors.swallowed",
                "severity": "strong",
                "path": "changed.ts",
                "location": {"line": 1},
            },
        ],
    }
    env = os.environ | {
        "DIFF_COVER_BASE": base,
        "PATH": f"{write_fake_npx_slop_scan(tmp_path, payload)}:{os.environ['PATH']}",
        "QC_TIER": "test-ci",
    }

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_slop-scan", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "changed.ts:1" in output
    assert "legacy.ts" not in output


def test_slop_scan_skips_clean_diff_without_invoking_scanner(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "slop-project"
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    project.mkdir()
    (project / "legacy.ts").write_text("export const legacy = 1;\n")
    shutil.copy(
        ROOT / "tool-configs" / "slop-scan.config.json",
        project / "slop-scan.config.json",
    )
    run_git(project, "init")
    run_git(project, "config", "user.email", "test@example.com")
    run_git(project, "config", "user.name", "Test")
    run_git(project, "add", ".")
    base_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "base")
    assert base_commit.returncode == 0, base_commit.stdout + base_commit.stderr
    base_result = run_git(project, "rev-parse", "HEAD")
    assert base_result.returncode == 0, base_result.stdout + base_result.stderr
    base = base_result.stdout.strip()
    (fake_bin / "npx").write_text("#!/usr/bin/env bash\nexit 9\n")
    (fake_bin / "npx").chmod(0o755)
    env = os.environ | {
        "DIFF_COVER_BASE": base,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "QC_TIER": "test-ci",
    }

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_slop-scan", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "slop-scan: no changed authored JavaScript, TypeScript, or Vue files." in output


def test_envrc_check_accepts_root_envrc_and_rejects_dotenv_files(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / ".envrc").write_text("source_up\n")
    env = os.environ | {"DIRENV_CONFIGURED_CORRECTLY": "1"}

    accepted = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "shared.just"),
            "-d",
            str(project),
            "_check-envrc",
        ],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert accepted.returncode == 0, accepted.stdout + accepted.stderr

    (project / ".env").write_text("EXAMPLE=value\n")
    rejected = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "shared.just"),
            "-d",
            str(project),
            "_check-envrc",
        ],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert rejected.returncode != 0, rejected.stdout + rejected.stderr


def test_python_scaffold_bare_push_does_not_require_tests_or_preflight(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "python-scaffold-project"
    project.mkdir()
    shutil.copy(ROOT / "scaffolds" / "python" / "justfile", project / "justfile")
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "scaffold-python-target"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "",
            ]
        )
    )
    (project / ".envrc").write_text("source_up\n")
    init_git_repo(project)
    env = os.environ | {"DIRENV_CONFIGURED_CORRECTLY": "1"}

    result = subprocess.run(
        ["just", "test-push"],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "Push syntax: 0 file(s) checked" in output
    assert "Python project must have tests" not in output


def test_eslint_flat_config_imports_with_declared_tool_config_deps(
    tmp_path: pathlib.Path,
) -> None:
    tool_config = tmp_path / "tool-configs"
    tool_config.mkdir()
    for file_name in ("package.json", "bun.lock", "eslint.config.js"):
        shutil.copy(ROOT / "tool-configs" / file_name, tool_config / file_name)
    (tool_config / "qc-excludes.toml").write_text('directories = ["central-owned"]\n')

    install = subprocess.run(
        ["bun", "install", "--frozen-lockfile"],
        cwd=tool_config,
        text=True,
        capture_output=True,
        check=False,
    )
    assert install.returncode == 0, install.stdout + install.stderr

    config_import = subprocess.run(
        [
            "node",
            "-e",
            'import("./eslint.config.js").then((config) => console.log(JSON.stringify(config.default[0].ignores)))',
        ],
        cwd=tool_config,
        text=True,
        capture_output=True,
        check=False,
    )
    assert config_import.returncode == 0, config_import.stdout + config_import.stderr
    ignores = json.loads(config_import.stdout)
    assert "**/env.d.ts" in ignores
    assert "**/central-owned/**" in ignores


@pytest.mark.parametrize("generated_dir", [".webpack/main", "src/generated"])
def test_eslint_ignores_generated_typescript_but_reports_authored_violation(
    tmp_path: pathlib.Path,
    generated_dir: str,
) -> None:
    tool_config = tmp_path / "tool-configs"
    project = tmp_path / "downstream"
    authored = project / "src"
    generated = project / generated_dir
    tool_config.mkdir()
    authored.mkdir(parents=True)
    generated.mkdir(parents=True)
    for file_name in ("package.json", "bun.lock", "eslint.config.js", "qc-excludes.toml"):
        shutil.copy(ROOT / "tool-configs" / file_name, tool_config / file_name)
    (project / "package.json").write_text('{"type":"module"}\n')
    (project / "tsconfig.json").write_text(
        json.dumps(
            {
                "compilerOptions": {
                    "strict": True,
                    "target": "ESNext",
                    "module": "ESNext",
                },
                "include": ["src/**/*.ts"],
            }
        )
        + "\n"
    )
    violation = "export const unsafe: any = 1\n"
    (authored / "owned.ts").write_text(violation)
    (generated / "generated.ts").write_text(violation)

    install = subprocess.run(
        ["bun", "install", "--frozen-lockfile"],
        cwd=tool_config,
        text=True,
        capture_output=True,
        check=False,
    )
    assert install.returncode == 0, install.stdout + install.stderr
    lint = subprocess.run(
        [
            str(tool_config / "node_modules" / ".bin" / "eslint"),
            "--config",
            str(tool_config / "eslint.config.js"),
            ".",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = lint.stdout + lint.stderr
    assert lint.returncode != 0, output
    assert "src/owned.ts" in output
    assert f"{generated_dir}/generated.ts" not in output
    assert "@typescript-eslint/no-explicit-any" in output


def test_eslint_centrally_owns_vue_parser_and_security_rules(
    tmp_path: pathlib.Path,
) -> None:
    tool_config = tmp_path / "tool-configs"
    project = tmp_path / "vue-downstream"
    source = project / "src"
    tool_config.mkdir()
    source.mkdir(parents=True)
    for file_name in ("package.json", "bun.lock", "eslint.config.js", "qc-excludes.toml"):
        shutil.copy(ROOT / "tool-configs" / file_name, tool_config / file_name)
    (project / "package.json").write_text('{"type":"module"}\n')
    (project / "tsconfig.json").write_text(
        json.dumps(
            {
                "compilerOptions": {
                    "strict": True,
                    "target": "ESNext",
                    "module": "ESNext",
                },
                "include": ["src/**/*.vue"],
            }
        )
        + "\n"
    )
    (source / "App.vue").write_text(
        "\n".join(
            [
                '<script setup lang="ts">',
                "const unsafe: any = '<strong>unsafe</strong>'",
                "</script>",
                "<template>",
                '  <div v-html="unsafe" />',
                "</template>",
                "",
            ]
        )
    )

    install = subprocess.run(
        ["bun", "install", "--frozen-lockfile"],
        cwd=tool_config,
        text=True,
        capture_output=True,
        check=False,
    )
    assert install.returncode == 0, install.stdout + install.stderr
    lint = subprocess.run(
        [
            str(tool_config / "node_modules" / ".bin" / "eslint"),
            "--config",
            str(tool_config / "eslint.config.js"),
            "src/App.vue",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = lint.stdout + lint.stderr
    assert lint.returncode != 0, output
    assert "@typescript-eslint/no-explicit-any" in output
    assert "vue/no-v-html" in output


def test_eslint_applies_react_hook_rules_only_to_react_sources(
    tmp_path: pathlib.Path,
) -> None:
    tool_config = tmp_path / "tool-configs"
    project = tmp_path / "framework-downstream"
    source = project / "src"
    tool_config.mkdir()
    source.mkdir(parents=True)
    for file_name in ("package.json", "bun.lock", "eslint.config.js", "qc-excludes.toml"):
        shutil.copy(ROOT / "tool-configs" / file_name, tool_config / file_name)
    (project / "package.json").write_text('{"type":"module"}\n')
    (project / "tsconfig.json").write_text(
        json.dumps(
            {
                "compilerOptions": {
                    "strict": True,
                    "target": "ESNext",
                    "module": "ESNext",
                    "jsx": "preserve",
                },
                "include": ["src/**/*.ts", "src/**/*.tsx"],
            }
        )
        + "\n"
    )
    composable_call = "\n".join(
        [
            "declare function useWorkspaceStore(): void",
            "export function closeWorkspace(): void {",
            "  useWorkspaceStore()",
            "}",
            "",
        ]
    )
    (source / "vue-composable.ts").write_text(composable_call)
    (source / "react-component.tsx").write_text(composable_call)

    install = subprocess.run(
        ["bun", "install", "--frozen-lockfile"],
        cwd=tool_config,
        text=True,
        capture_output=True,
        check=False,
    )
    assert install.returncode == 0, install.stdout + install.stderr
    lint = subprocess.run(
        [
            str(tool_config / "node_modules" / ".bin" / "eslint"),
            "--config",
            str(tool_config / "eslint.config.js"),
            "src",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = lint.stdout + lint.stderr
    assert lint.returncode != 0, output
    assert "react-component.tsx" in output
    assert "vue-composable.ts" not in output
    assert "react-hooks/rules-of-hooks" in output


def test_eslint_runner_batches_authored_files_to_bound_process_memory(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "downstream"
    source = project / "source"
    fake_bin = tmp_path / "fake-eslint"
    calls = tmp_path / "calls"
    source.mkdir(parents=True)
    for index in range(105):
        (source / f"file-{index:03}.ts").write_text("export const value = 1\n")
    (project / ".webpack" / "main").mkdir(parents=True)
    (project / ".webpack" / "main" / "generated.ts").write_text("export const generated = 1\n")
    fake_bin.write_text('#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "$ESLINT_CALLS"\n')
    fake_bin.chmod(0o755)

    run = subprocess.run(
        [
            str(ROOT / "scripts" / "run-eslint-batched.sh"),
            str(fake_bin),
            str(ROOT / "tool-configs" / "eslint.config.js"),
            "source",
        ],
        cwd=project,
        env={
            **os.environ,
            "DIFF_COVER_BASE": "",
            "ESLINT_CALLS": str(calls),
            "ESLINT_BATCH_SIZE": "40",
            "QC_TIER": "",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert run.returncode == 0, run.stdout + run.stderr
    invocations = calls.read_text().splitlines()
    assert len(invocations) == 3
    assert all("--config" in invocation for invocation in invocations)
    assert all(".webpack" not in invocation for invocation in invocations)


def test_eslint_runner_enforces_rules_only_on_changed_authored_files_in_ci(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "downstream"
    source = project / "source"
    fake_bin = tmp_path / "fake-eslint"
    calls = tmp_path / "calls"
    source.mkdir(parents=True)
    (source / "legacy.ts").write_text("export const legacy: any = 1\n")
    run_git(project, "init")
    run_git(project, "config", "user.email", "test@example.com")
    run_git(project, "config", "user.name", "Test")
    run_git(project, "add", ".")
    base_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "base")
    assert base_commit.returncode == 0, base_commit.stdout + base_commit.stderr
    base_result = run_git(project, "rev-parse", "HEAD")
    assert base_result.returncode == 0, base_result.stdout + base_result.stderr
    base = base_result.stdout.strip()
    (source / "changed.ts").write_text("export const changed: any = 1\n")
    run_git(project, "add", ".")
    change_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "change")
    assert change_commit.returncode == 0, change_commit.stdout + change_commit.stderr
    fake_bin.write_text('#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "$ESLINT_CALLS"\n')
    fake_bin.chmod(0o755)

    run = subprocess.run(
        [
            str(ROOT / "scripts" / "run-eslint-batched.sh"),
            str(fake_bin),
            str(ROOT / "tool-configs" / "eslint.config.js"),
            "source",
        ],
        cwd=project,
        env={
            **os.environ,
            "DIFF_COVER_BASE": base,
            "ESLINT_CALLS": str(calls),
            "QC_TIER": "test-ci",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert run.returncode == 0, run.stdout + run.stderr
    invocation = calls.read_text()
    assert "source/changed.ts" in invocation
    assert "source/legacy.ts" not in invocation


def test_eslint_runner_enforces_only_changed_vue_lines_in_ci(
    tmp_path: pathlib.Path,
) -> None:
    tool_config = tmp_path / "tool-configs"
    project = tmp_path / "downstream"
    source = project / "source"
    tool_config.mkdir()
    source.mkdir(parents=True)
    for file_name in ("package.json", "bun.lock", "eslint.config.js", "qc-excludes.toml"):
        shutil.copy(ROOT / "tool-configs" / file_name, tool_config / file_name)
    (project / "package.json").write_text('{"type":"module"}\n')
    (project / "tsconfig.json").write_text(
        json.dumps(
            {
                "compilerOptions": {
                    "strict": True,
                    "target": "ES2024",
                    "module": "commonjs",
                },
                "include": ["source/**/*"],
            }
        )
        + "\n"
    )
    component = source / "App.vue"
    component.write_text(
        "\n".join(
            [
                '<script setup lang="ts">',
                "const legacy: any = 1",
                "const marker: string = 'base'",
                "</script>",
                "<template><div>{{ marker }}</div></template>",
                "",
            ]
        )
    )
    run_git(project, "init")
    run_git(project, "config", "user.email", "test@example.com")
    run_git(project, "config", "user.name", "Test")
    run_git(project, "add", ".")
    base_commit = run_git(
        project,
        "-c",
        "core.hooksPath=/dev/null",
        "commit",
        "-m",
        "base",
    )
    assert base_commit.returncode == 0, base_commit.stdout + base_commit.stderr
    base_result = run_git(project, "rev-parse", "HEAD")
    assert base_result.returncode == 0, base_result.stdout + base_result.stderr
    base = base_result.stdout.strip()
    component.write_text(component.read_text().replace("'base'", "'safe'"))
    run_git(project, "add", ".")
    change_commit = run_git(
        project,
        "-c",
        "core.hooksPath=/dev/null",
        "commit",
        "-m",
        "safe change",
    )
    assert change_commit.returncode == 0, change_commit.stdout + change_commit.stderr
    install = subprocess.run(
        ["bun", "install", "--frozen-lockfile"],
        cwd=tool_config,
        text=True,
        capture_output=True,
        check=False,
    )
    assert install.returncode == 0, install.stdout + install.stderr

    lint = subprocess.run(
        [
            str(ROOT / "scripts" / "run-eslint-batched.sh"),
            str(tool_config / "node_modules" / ".bin" / "eslint"),
            str(tool_config / "eslint.config.js"),
            "source",
        ],
        cwd=project,
        env={
            **os.environ,
            "DIFF_COVER_BASE": base,
            "QC_TIER": "test-ci",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    output = lint.stdout + lint.stderr
    assert lint.returncode == 0, output
    assert "no-explicit-any" not in output

    component.write_text(component.read_text().replace("marker: string", "marker: any"))
    run_git(project, "add", ".")
    unsafe_commit = run_git(
        project,
        "-c",
        "core.hooksPath=/dev/null",
        "commit",
        "-m",
        "unsafe change",
    )
    assert unsafe_commit.returncode == 0, unsafe_commit.stdout + unsafe_commit.stderr
    lint = subprocess.run(
        [
            str(ROOT / "scripts" / "run-eslint-batched.sh"),
            str(tool_config / "node_modules" / ".bin" / "eslint"),
            str(tool_config / "eslint.config.js"),
            "source",
        ],
        cwd=project,
        env={
            **os.environ,
            "DIFF_COVER_BASE": base,
            "QC_TIER": "test-ci",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    output = lint.stdout + lint.stderr
    assert lint.returncode != 0, output
    assert "no-explicit-any" in output


def test_bun_lizard_local_and_ci_gate_the_same_complexity_regressions(
    tmp_path: pathlib.Path,
) -> None:
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    init_git_repo(upstream)
    assert run_git(upstream, "branch", "-M", "trunk").returncode == 0
    complex_function = "export function existing(value: number): number {\n" + "".join(f"  if (value === {i}) return {i};\n" for i in range(9)) + "  return -1;\n}\n"
    (upstream / "legacy.ts").write_text(complex_function)
    assert run_git(upstream, "add", ".").returncode == 0
    commit_without_hooks(upstream, "legacy complexity")
    project = tmp_path / "downstream"
    cloned = run_git(tmp_path, "clone", str(upstream), str(project))
    assert cloned.returncode == 0, cloned.stderr
    assert run_git(project, "config", "user.email", "test@example.invalid").returncode == 0
    assert run_git(project, "config", "user.name", "Test User").returncode == 0
    base = run_git(project, "rev-parse", "HEAD").stdout.strip()
    recipe = ROOT / "justfiles" / "bun.just"

    (project / "legacy.ts").write_text(complex_function.replace("return -1;", "return -2;"))
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "change without new complexity")
    ci_env = {**os.environ, "DIFF_COVER_BASE": base, "QC_TIER": "test-ci"}
    ci = run_just(recipe, project, "_lizard-bun", env=ci_env)
    assert ci.returncode == 0, ci.stdout + ci.stderr
    local = run_just(recipe, project, "_lizard-bun")
    assert local.returncode == 0, local.stdout + local.stderr
    ambient = run_just(recipe, project, "_lizard-bun", env={**ci_env, "QC_TIER": "ambient"})
    assert ambient.returncode == 1, ambient.stdout + ambient.stderr
    assert "existing@" in ambient.stdout

    new_function = complex_function.replace("existing(", "newComplexity(")
    (project / "new.ts").write_text(new_function)
    untracked = run_just(recipe, project, "_lizard-bun")
    assert untracked.returncode == 1, untracked.stdout + untracked.stderr
    assert "newComplexity@new.ts" in untracked.stdout
    assert "existing@legacy.ts" not in untracked.stdout.split("ERROR: lizard found new complexity warnings")[-1]
    (project / "new.ts").unlink()

    (project / "legacy.ts").write_text(complex_function + new_function)
    dirty = run_just(recipe, project, "_lizard-bun")
    assert dirty.returncode == 1, dirty.stdout + dirty.stderr
    assert "newComplexity@legacy.ts" in dirty.stdout
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "introduce complexity regression")
    for env in (os.environ.copy(), ci_env):
        regression = run_just(recipe, project, "_lizard-bun", env=env)
        assert regression.returncode == 1, regression.stdout + regression.stderr
        assert "newComplexity@legacy.ts" in regression.stdout


def test_bun_lizard_comparison_uses_common_ancestor_and_requires_a_base(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "downstream"
    project.mkdir()
    init_git_repo(project)
    assert run_git(project, "branch", "-M", "trunk").returncode == 0
    source = project / "main.ts"
    source.write_text("export function f(value: number) { return value; }\n")
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "common ancestor")
    recipe = ROOT / "justfiles" / "bun.just"
    missing = run_just(recipe, project, "_lizard-bun")
    assert missing.returncode == 2, missing.stdout + missing.stderr
    assert "no local comparison ref resolves" in missing.stderr
    invalid = run_just(recipe, project, "_lizard-bun", env={**os.environ, "DIFF_COVER_BASE": "absent"})
    assert invalid.returncode == 2, invalid.stdout + invalid.stderr
    assert "DIFF_COVER_BASE does not resolve" in invalid.stderr
    assert run_git(project, "branch", "-M", "main").returncode == 0
    assert run_git(project, "switch", "-c", "feature").returncode == 0
    complex_function = "export function f(value: number): number {\n" + "".join(f"  if (value === {i}) return {i};\n" for i in range(9)) + "  return -1;\n}\n"
    source.write_text(complex_function)
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "feature introduces warning")
    assert run_git(project, "switch", "main").returncode == 0
    source.write_text(complex_function.replace("return -1;", "return -2;"))
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "independent upstream warning")
    assert run_git(project, "switch", "feature").returncode == 0
    for env in (os.environ.copy(), {**os.environ, "DIFF_COVER_BASE": "main"}):
        regression = run_just(recipe, project, "_lizard-bun", env=env)
        assert regression.returncode == 1, regression.stdout + regression.stderr
        assert "f@main.ts" in regression.stdout


def test_bun_lizard_scans_only_changed_authored_files_in_ci(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "downstream"
    source = project / "source"
    fake_bin = tmp_path / "bin"
    calls = tmp_path / "lizard-calls"
    source.mkdir(parents=True)
    fake_bin.mkdir()
    (source / "legacy.ts").write_text("export const legacy = 1\n")
    run_git(project, "init")
    run_git(project, "config", "user.email", "test@example.com")
    run_git(project, "config", "user.name", "Test")
    run_git(project, "add", ".")
    base_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "base")
    assert base_commit.returncode == 0, base_commit.stdout + base_commit.stderr
    base_result = run_git(project, "rev-parse", "HEAD")
    assert base_result.returncode == 0, base_result.stdout + base_result.stderr
    base = base_result.stdout.strip()
    (source / "changed.ts").write_text("export const changed = 1\n")
    run_git(project, "add", ".")
    change_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "change")
    assert change_commit.returncode == 0, change_commit.stdout + change_commit.stderr
    (fake_bin / "uvx").write_text('#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "$LIZARD_CALLS"\nexit 0\n')
    (fake_bin / "uvx").chmod(0o755)

    run = run_just(
        ROOT / "justfiles" / "bun.just",
        project,
        "_lizard-bun",
        env={
            **os.environ,
            "DIFF_COVER_BASE": base,
            "LIZARD_CALLS": str(calls),
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "QC_TIER": "test-ci",
        },
    )

    assert run.returncode == 0, run.stdout + run.stderr
    invocation = calls.read_text()
    assert "source/changed.ts" in invocation
    assert "source/legacy.ts" not in invocation


def test_bun_lizard_allows_unchanged_complexity_warnings_in_changed_files(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "downstream"
    source = project / "source"
    fake_bin = tmp_path / "bin"
    calls = tmp_path / "lizard-calls"
    source.mkdir(parents=True)
    fake_bin.mkdir()
    (source / "changed.ts").write_text("export function existing() { return 1 }\n")
    run_git(project, "init")
    run_git(project, "config", "user.email", "test@example.com")
    run_git(project, "config", "user.name", "Test")
    run_git(project, "add", ".")
    base_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "base")
    assert base_commit.returncode == 0, base_commit.stdout + base_commit.stderr
    base_result = run_git(project, "rev-parse", "HEAD")
    assert base_result.returncode == 0, base_result.stdout + base_result.stderr
    base = base_result.stdout.strip()
    (source / "changed.ts").write_text("export function existing() { return 2 }\n")
    run_git(project, "add", ".")
    change_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "change")
    assert change_commit.returncode == 0, change_commit.stdout + change_commit.stderr
    (fake_bin / "uvx").write_text(
        "#!/usr/bin/env bash\n"
        'printf \'%s\\n\' "$PWD $*" >> "$LIZARD_CALLS"\n'
        "cat <<'EOF'\n"
        "!!!! Warnings (cyclomatic_complexity > 8 or length > 200 or nloc > 1000000 or parameter_count > 7) !!!!\n"
        "================================================\n"
        "  NLOC    CCN   token  PARAM  length  location\n"
        "------------------------------------------------\n"
        "      20      9    100      0      20 existing@1-20@source/changed.ts\n"
        "EOF\n"
        "exit 1\n"
    )
    (fake_bin / "uvx").chmod(0o755)

    run = run_just(
        ROOT / "justfiles" / "bun.just",
        project,
        "_lizard-bun",
        env={
            **os.environ,
            "DIFF_COVER_BASE": base,
            "LIZARD_CALLS": str(calls),
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "QC_TIER": "test-ci",
        },
    )

    assert run.returncode == 0, run.stdout + run.stderr
    assert "lizard: warnings are unchanged relative to DIFF_COVER_BASE." in run.stdout
    invocations = calls.read_text()
    assert invocations.count("source/changed.ts") == 2


def test_bun_lizard_skips_clean_diff_without_invoking_lizard(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "downstream"
    source = project / "source"
    fake_bin = tmp_path / "bin"
    calls = tmp_path / "lizard-calls"
    source.mkdir(parents=True)
    fake_bin.mkdir()
    (source / "legacy.ts").write_text("export const legacy = 1\n")
    run_git(project, "init")
    run_git(project, "config", "user.email", "test@example.com")
    run_git(project, "config", "user.name", "Test")
    run_git(project, "add", ".")
    base_commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "base")
    assert base_commit.returncode == 0, base_commit.stdout + base_commit.stderr
    base_result = run_git(project, "rev-parse", "HEAD")
    assert base_result.returncode == 0, base_result.stdout + base_result.stderr
    base = base_result.stdout.strip()
    (fake_bin / "uvx").write_text('#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "$LIZARD_CALLS"\nexit 9\n')
    (fake_bin / "uvx").chmod(0o755)

    run = run_just(
        ROOT / "justfiles" / "bun.just",
        project,
        "_lizard-bun",
        env={
            **os.environ,
            "DIFF_COVER_BASE": base,
            "LIZARD_CALLS": str(calls),
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "QC_TIER": "test-ci",
        },
    )

    assert run.returncode == 0, run.stdout + run.stderr
    assert "lizard: no changed authored JavaScript, TypeScript, or Vue files." in run.stdout
    assert not calls.exists()


def test_bun_scaffold_delegates_qc_in_project_directory(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "bun-project"
    project.mkdir()
    shutil.copy(ROOT / "scaffolds" / "bun" / "justfile", project / "justfile")
    (project / "package.json").write_text(json.dumps({"scripts": {}}) + "\n")
    (project / "bun.lock").write_text("")
    init_git_repo(project)

    result = subprocess.run(
        ["just", "test-push"],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "Push syntax: 0 file(s) checked" in output
    assert "TypeScript project must have tests" not in output


@pytest.mark.parametrize(
    ("language", "project_files", "expected_error", "wrong_root_errors"),
    [
        (
            "bun",
            {
                "package.json": json.dumps({"scripts": {}}) + "\n",
                "bun.lock": "",
            },
            "broken.py",
            (
                "TypeScript project must have a package.json file",
                "TypeScript project must use Bun",
            ),
        ),
        (
            "bun-playwright",
            {
                "package.json": json.dumps({"scripts": {}}) + "\n",
                "bun.lock": "",
                "playwright.config.ts": "export default {};\n",
            },
            "broken.py",
            (
                "TypeScript project must have a package.json file",
                "TypeScript project must use Bun",
            ),
        ),
        (
            "python",
            {
                "pyproject.toml": "\n".join(
                    [
                        "[project]",
                        'name = "scaffold-python-target"',
                        'version = "0.1.0"',
                        'requires-python = ">=3.14"',
                        "",
                    ]
                ),
            },
            "broken.py",
            ("Python project must have a pyproject.toml file",),
        ),
        (
            "rust",
            {
                "Cargo.toml": "\n".join(
                    [
                        "[package]",
                        'name = "scaffold-rust-target"',
                        'version = "0.1.0"',
                        'edition = "2021"',
                        "",
                    ]
                ),
            },
            "broken.py",
            ("Rust project must contain at least one Cargo.toml",),
        ),
        (
            "sage",
            {
                "example.sage": "x = 1\n",
                "pyproject.toml": '[project]\nname = "scaffold-sage-target"\nversion = "0.1.0"\n',
            },
            "broken.py",
            ("no .sage files found",),
        ),
    ],
)
def test_scaffolds_delegate_qc_in_project_directory(
    tmp_path: pathlib.Path,
    language: str,
    project_files: dict[str, str],
    expected_error: str,
    wrong_root_errors: tuple[str, ...],
) -> None:
    project = tmp_path / f"{language}-project"
    project.mkdir()
    shutil.copy(ROOT / "scaffolds" / language / "justfile", project / "justfile")
    for relative_path, contents in project_files.items():
        target = project / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(contents)

    init_git_repo(project)
    (project / "broken.py").write_text("def broken(:\n")
    assert run_git(project, "add", "broken.py").returncode == 0
    env = os.environ.copy()
    if language == "sage":
        env.pop("SAGE_BIN", None)

    result = subprocess.run(
        ["just", "test-commit"],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert expected_error in output
    assert "SyntaxError" in output or "invalid syntax" in output
    for wrong_root_error in wrong_root_errors:
        assert wrong_root_error not in output


def test_bun_playwright_scaffold_delegates_app_boot_to_global_qc(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "bun-playwright-project"
    project.mkdir()

    result = subprocess.run(
        [
            "just",
            "--dry-run",
            "--justfile",
            str(ROOT / "scaffolds" / "bun-playwright" / "justfile"),
            "-d",
            str(project),
            "app-boot",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "just -f ~/ai-review-ci/justfiles/bun.just -d . app-boot" in output
    assert "bunx playwright" not in output


def test_bun_playwright_gate_requires_standard_config(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-playwright-project"
    project.mkdir()

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "bun.just"),
            "-d",
            str(project),
            "app-boot",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "playwright.config.ts" in output


@pytest.mark.parametrize(
    ("justfile_name", "recipes"),
    [
        ("bun.just", ("test-commit", "test-push", "test-ci")),
        ("python.just", ("test-commit", "test-push", "test-ci")),
        ("rust.just", ("test-commit", "test-push", "test-ci")),
        ("sage.just", ("test-commit", "test-push", "test-ci")),
    ],
)
def test_language_qc_delegates_nested_global_recipes_in_project_directory(
    tmp_path: pathlib.Path,
    justfile_name: str,
    recipes: tuple[str, ...],
) -> None:
    project = tmp_path / "project"
    project.mkdir()

    for recipe in recipes:
        result = subprocess.run(
            [
                "just",
                "--dry-run",
                "--justfile",
                str(ROOT / "justfiles" / justfile_name),
                "-d",
                str(project),
                recipe,
            ],
            cwd=project,
            text=True,
            capture_output=True,
            check=False,
        )

        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        expected_script = "ci-triage.py" if recipe == "test-ci" else "_local-check"
        assert expected_script in output
        assert "justfile_directory()" not in output


@pytest.mark.parametrize(
    ("justfile_name", "full_suite_recipe"),
    [
        ("python.just", "_pytest"),
        ("bun.just", "_bun-test"),
        ("rust.just", "_cargo-test"),
        ("sage.just", "_sage-pytest"),
    ],
)
def test_public_gate_composition_separates_immediate_checks_from_full_suite(
    justfile_name: str,
    full_suite_recipe: str,
) -> None:
    text = (ROOT / "justfiles" / justfile_name).read_text()
    commit = recipe_body(text, "test-commit")
    push = recipe_body(text, "test-push")
    ci = recipe_body(text, "test-ci")

    assert "_local-check" in commit and "_local-check" in push
    assert "ci-triage.py" in ci
    assert full_suite_recipe not in commit and full_suite_recipe not in push
    assert "_mypy" not in commit and "_mypy" not in push


def recipe_body(text: str, recipe: str) -> str:
    match = re.search(rf"(?ms)^{re.escape(recipe)}:\n(?P<body>.*?)(?=^\S|\Z)", text)
    assert match is not None, recipe
    return match.group("body")


@pytest.mark.parametrize(
    ("justfile_name", "push_suite_recipe", "coverage_recipe"),
    [
        ("python.just", "_pytest", "_pytest_with_coverage"),
        ("bun.just", "_bun-test", "_coverage"),
    ],
)
def test_ci_tier_runs_the_suite_once_under_coverage(
    justfile_name: str,
    push_suite_recipe: str,
    coverage_recipe: str,
) -> None:
    ci = recipe_body((ROOT / "justfiles" / justfile_name).read_text(), "test-ci")
    collector = (ROOT / "scripts" / "ci-triage.py").read_text()
    assert "ci-triage.py" in ci
    assert f'check("{justfile_name.split(".")[0]}-tests' in collector or coverage_recipe in collector
    assert push_suite_recipe not in ci
    assert "_ci-checks" not in ci


def test_bun_python_ci_runs_the_cross_language_stack_once() -> None:
    ci = recipe_body((ROOT / "justfiles" / "bun-python.just").read_text(), "test-ci")
    assert 'ci-triage.py" bun-python' in ci
    collector = (ROOT / "scripts" / "ci-triage.py").read_text()
    assert "return PYTHON + BUN + SHARED" in collector
    assert collector.count('check("python-tests"') == 1
    assert collector.count('check("bun-tests-and-coverage"') == 1


def test_bun_coverage_runs_a_playwright_projects_suite(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-playwright-project"
    project.mkdir()
    (project / "playwright.config.ts").write_text("export default {};\n")
    (project / "package.json").write_text(json.dumps({"scripts": {"test": "touch suite-ran"}}))

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_coverage")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (project / "suite-ran").exists()


@pytest.mark.parametrize(
    "path",
    [
        ROOT / "justfile",
        ROOT / "justfiles" / "python.just",
        ROOT / "justfiles" / "bun.just",
        ROOT / "justfiles" / "rust.just",
        ROOT / "justfiles" / "sage.just",
        ROOT / "justfiles" / "qc-tooling.just",
    ],
)
def test_old_test_gate_alias_is_removed(path: pathlib.Path) -> None:
    assert re.search(r"(?m)^test:", path.read_text()) is None


def test_tsc_removes_temp_output_on_success(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-project"
    project.mkdir()
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    (project / "package.json").write_text(json.dumps({"scripts": {"typecheck": "printf typecheck-ok"}}) + "\n")

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "bun.just"),
            "-d",
            str(project),
            "_tsc",
        ],
        cwd=project,
        env=os.environ | {"TMPDIR": str(tmpdir)},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert sorted(tmpdir.iterdir()) == []
    assert sorted(ROOT.glob(".tsc-output.*")) == []


def test_tsc_fails_when_declared_typecheck_command_is_missing(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "bun-project"
    project.mkdir()
    (project / "package.json").write_text(json.dumps({"scripts": {"typecheck": "missing-typecheck-command"}}) + "\n")

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_tsc")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "missing-typecheck-command" in output
    assert TRIAGE_MARKER in output


def test_pytest_installs_dependency_group_requirements(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "python-project"
    package_dir = project / "src" / "dependency_group_project"
    tests_dir = project / "tests"
    package_dir.mkdir(parents=True)
    tests_dir.mkdir()
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "dependency-group-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "",
                "[dependency-groups]",
                'dev = ["PyYAML"]',
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
                "[tool.setuptools.packages.find]",
                'where = ["src"]',
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text("VALUE = 1\n")
    (tests_dir / "test_dependency_group.py").write_text(
        "\n".join(
            [
                "import yaml",
                "",
                "",
                "def test_dependency_group_requirement_is_available() -> None:",
                '    assert yaml.safe_load("value: 1") == {"value": 1}',
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "python.just", project, "_pytest")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output


def test_pytest_profile_isolates_downstream_gh_boundary_tests(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "downstream-python-project"
    package_dir = project / "src" / "downstream_project"
    tests_dir = project / "tests"
    package_dir.mkdir(parents=True)
    tests_dir.mkdir()
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "downstream-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
                "[tool.setuptools.packages.find]",
                'where = ["src"]',
                "",
                "[tool.pytest.ini_options]",
                "markers = [",
                '    "gh_boundary: real GitHub API boundary tests; need GH_TOKEN, deselected by default",',
                "]",
                'addopts = ["-m", "not gh_boundary"]',
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text("")
    (tests_dir / "test_boundary_scope.py").write_text(
        "\n".join(
            [
                "import os",
                "",
                "import pytest",
                "",
                "",
                "def test_standard_suite_receives_no_github_token() -> None:",
                '    assert "GH_TOKEN" not in os.environ',
                "",
                "",
                "@pytest.mark.gh_boundary",
                "def test_boundary_suite_receives_its_token() -> None:",
                '    assert os.environ["GH_TOKEN"] == "boundary-token"',
                "",
            ]
        )
    )

    tokenless_env = {key: value for key, value in os.environ.items() if key != "GH_TOKEN"}
    standard = run_just(
        ROOT / "justfiles" / "python.just",
        project,
        "_pytest",
        env=tokenless_env,
    )
    boundary = run_just(
        ROOT / "justfiles" / "python.just",
        project,
        "test-gh-boundary",
        env=os.environ | {"GH_TOKEN": "boundary-token"},
    )

    assert standard.returncode == 0, standard.stdout + standard.stderr
    assert "1 passed, 1 deselected" in standard.stdout + standard.stderr
    assert boundary.returncode == 0, boundary.stdout + boundary.stderr
    assert "1 passed, 1 deselected" in boundary.stdout + boundary.stderr


def test_pytest_with_coverage_generates_xml_without_total_threshold(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "python-project"
    package_dir = project / "src" / "coverage_failure_project"
    tests_dir = project / "tests"
    package_dir.mkdir(parents=True)
    tests_dir.mkdir()
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "coverage-failure-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
                "[tool.setuptools.packages.find]",
                'where = ["src"]',
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text(
        "\n".join(
            [
                "def covered() -> int:",
                "    return 1",
                "",
                "",
                "def uncovered() -> int:",
                "    return 2",
                "",
            ]
        )
    )
    (tests_dir / "test_package.py").write_text(
        "\n".join(
            [
                "from coverage_failure_project import covered",
                "",
                "",
                "def test_covered() -> None:",
                "    assert covered() == 1",
                "",
            ]
        )
    )

    cache_home = tmp_path / "cache"
    result = run_just(
        ROOT / "justfiles" / "python.just",
        project,
        "_pytest_with_coverage",
        env=os.environ | {"XDG_CACHE_HOME": str(cache_home)},
    )

    output = result.stdout + result.stderr
    project_slug = re.sub(r"[^A-Za-z0-9._-]", "_", str(project.resolve()))
    coverage_xml = cache_home / "quality-control" / "coverage" / project_slug / "coverage.xml"
    assert result.returncode == 0, output
    assert coverage_xml.exists()
    assert "Coverage XML report:" in output


def test_diff_cover_resolves_local_and_remote_base_refs(tmp_path: pathlib.Path) -> None:
    """Exercise the shared recipe against a clone with only a remote-tracking base."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    init_git_repo(upstream)
    assert run_git(upstream, "branch", "-M", "main").returncode == 0
    (upstream / "pyproject.toml").write_text(
        '[project]\nname = "diff-cover-project"\nversion = "0.1.0"\n'
        'requires-python = ">=3.14"\n\n[build-system]\n'
        'requires = ["setuptools"]\nbuild-backend = "setuptools.build_meta"\n'
    )
    source = upstream / "diff_cover_project.py"
    source.write_text("def value() -> int:\n    return 1\n")
    (upstream / "tests").mkdir()
    test = upstream / "tests" / "test_value.py"
    test.write_text("from diff_cover_project import value\n\ndef test_value():\n    assert value() == 1\n")
    assert run_git(upstream, "add", ".").returncode == 0
    commit_without_hooks(upstream, "main baseline")
    assert run_git(upstream, "switch", "-c", "feature").returncode == 0
    source.write_text("def value() -> int:\n    return 2\n")
    test.write_text("from diff_cover_project import value\n\ndef test_value():\n    assert value() == 2\n")
    assert run_git(upstream, "add", ".").returncode == 0
    commit_without_hooks(upstream, "covered feature change")

    project = tmp_path / "clone"
    cloned = run_git(tmp_path, "clone", "--branch", "feature", str(upstream), str(project))
    assert cloned.returncode == 0, cloned.stderr
    assert run_git(project, "show-ref", "--verify", "refs/heads/main").returncode != 0
    assert run_git(project, "show-ref", "--verify", "refs/remotes/origin/main").returncode == 0
    env = os.environ | {"XDG_CACHE_HOME": str(tmp_path / "cache")}
    justfile = ROOT / "justfiles" / "python.just"
    coverage = run_just(justfile, project, "_pytest_with_coverage", env=env)
    assert coverage.returncode == 0, coverage.stdout + coverage.stderr

    remote = run_just(justfile, project, "_diff-cover", env=env)
    assert remote.returncode == 0, remote.stdout + remote.stderr
    assert "origin/main...HEAD" in remote.stdout
    assert "diff_cover_project.py (100%)" in remote.stdout

    assert run_git(project, "branch", "main", "HEAD").returncode == 0
    local = run_just(justfile, project, "_diff-cover", env=env)
    assert local.returncode == 0, local.stdout + local.stderr
    assert re.search(r"(?<!origin/)main\.\.\.HEAD", local.stdout)
    assert "No lines with coverage information in this diff" in local.stdout

    assert run_git(project, "branch", "-D", "main").returncode == 0
    assert run_git(project, "update-ref", "-d", "refs/remotes/origin/main").returncode == 0
    missing = run_just(justfile, project, "_diff-cover", env=env)
    assert missing.returncode != 0, missing.stdout + missing.stderr
    assert "'main'" in missing.stderr and "'origin/main'" in missing.stderr


def test_bun_coverage_consumes_declared_script_and_normalizes_lcov(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "bun-project"
    project.mkdir()
    (project / "package.json").write_text(
        json.dumps({"scripts": {"coverage": ("mkdir -p coverage && printf 'TN:\\nSF:source.ts\\nDA:1,1\\nend_of_record\\n' > coverage/lcov.info")}})
    )

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_coverage")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (project / "lcov.info").read_text() == ("TN:\nSF:source.ts\nDA:1,1\nend_of_record\n")


def test_bun_coverage_delivers_the_lcov_of_a_red_suite_and_keeps_its_status(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "bun-project"
    project.mkdir()
    (project / "package.json").write_text(
        json.dumps({"scripts": {"coverage": ("mkdir -p coverage && printf 'TN:\\nSF:source.ts\\nDA:1,0\\nend_of_record\\n' > coverage/lcov.info && exit 4")}})
    )

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_coverage")

    assert result.returncode == 4, result.stdout + result.stderr
    assert (project / "lcov.info").read_text() == ("TN:\nSF:source.ts\nDA:1,0\nend_of_record\n")


def write_import_linter_project(
    project: pathlib.Path,
    *,
    import_sibling: bool = False,
    local_importlinter_override: bool = False,
    unbuildable_dependency: bool = False,
) -> None:
    package_a = project / "src" / "import_linter_a"
    package_b = project / "src" / "import_linter_b"
    tests_dir = project / "tests"
    package_a.mkdir(parents=True)
    package_b.mkdir(parents=True)
    tests_dir.mkdir()
    pyproject_lines = [
        "[project]",
        'name = "import-linter-project"',
        'version = "0.1.0"',
        'requires-python = ">=3.14"',
    ]
    if unbuildable_dependency:
        pyproject_lines.append(
            'dependencies = ["ai-review-ci-unbuildable-fixture==0"]',
        )
    pyproject_lines.extend(
        [
            "",
            "[build-system]",
            'requires = ["setuptools"]',
            'build-backend = "setuptools.build_meta"',
            "",
            "[tool.setuptools.packages.find]",
            'where = ["src"]',
            "",
        ],
    )
    if local_importlinter_override:
        pyproject_lines.extend(
            [
                "[tool.importlinter]",
                'root_packages = ["import_linter_a"]',
                "",
            ]
        )
    (project / "pyproject.toml").write_text("\n".join(pyproject_lines))
    package_a_init = "from import_linter_b import VALUE as SIBLING_VALUE\nVALUE = SIBLING_VALUE\n" if import_sibling else "VALUE = 1\n"
    (package_a / "__init__.py").write_text(package_a_init)
    (package_b / "__init__.py").write_text("VALUE = 2\n")
    (tests_dir / "test_import_linter_project.py").write_text(
        "\n".join(
            [
                "from import_linter_a import VALUE",
                "",
                "",
                "def test_value() -> None:",
                "    assert VALUE",
                "",
            ]
        )
    )


def test_python_preflight_rejects_local_importlinter_pyproject_override(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "local-importlinter-project"
    project.mkdir()
    write_import_linter_project(project, local_importlinter_override=True)

    result = run_just(ROOT / "justfiles" / "python.just", project, "_check-python-project")
    output = result.stdout + result.stderr

    assert result.returncode != 0, output
    assert r"\[tool\.importlinter" in output
    assert TRIAGE_MARKER in output


def test_import_linter_uses_central_config_without_downstream_override(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "central-importlinter-project"
    project.mkdir()
    write_import_linter_project(project)

    result = run_just(ROOT / "justfiles" / "python.just", project, "_import-linter")
    output = result.stdout + result.stderr

    assert result.returncode == 0, output
    assert "First-party packages are independent KEPT" in output


def test_import_linter_single_package_has_no_independence_contract(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "single-package"
    project.mkdir()
    write_import_linter_project(project)
    shutil.rmtree(project / "src" / "import_linter_b")

    result = run_just(ROOT / "justfiles" / "python.just", project, "_import-linter")
    output = result.stdout + result.stderr

    assert result.returncode == 0, output
    assert "fewer than two first-party packages" in output


def test_import_linter_reads_sources_without_installing_runtime_dependencies(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "import-linter-unbuildable-dependency-project"
    project.mkdir()
    write_import_linter_project(project, unbuildable_dependency=True)

    result = run_just(ROOT / "justfiles" / "python.just", project, "_import-linter")
    output = result.stdout + result.stderr

    assert result.returncode == 0, output
    assert "First-party packages are independent KEPT" in output


def test_import_linter_blocks_sibling_imports_without_local_override(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "central-importlinter-failure-project"
    project.mkdir()
    write_import_linter_project(project, import_sibling=True)

    result = run_just(ROOT / "justfiles" / "python.just", project, "_import-linter")
    output = result.stdout + result.stderr

    assert result.returncode != 0, output
    assert "First-party packages are independent BROKEN" in output
    assert "import_linter_a is not allowed to import import_linter_b" in output
    assert TRIAGE_MARKER in output


def test_import_linter_ignores_local_override_when_recipe_is_called_directly(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "ignored-local-importlinter-project"
    project.mkdir()
    write_import_linter_project(
        project,
        import_sibling=True,
        local_importlinter_override=True,
    )

    result = run_just(ROOT / "justfiles" / "python.just", project, "_import-linter")
    output = result.stdout + result.stderr

    assert result.returncode != 0, output
    assert "First-party packages are independent BROKEN" in output
    assert "import_linter_a is not allowed to import import_linter_b" in output


def test_deptry_accepts_declared_distributions_with_different_import_names(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "mapped-dependency-project"
    package_dir = project / "src" / "mapped_dependency_project"
    package_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "mapped-dependency-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = [",
                '    "markdown-it-py>=3",',
                '    "python-frontmatter>=1.3",',
                '    "python-slugify>=8",',
                '    "PyYAML>=6",',
                '    "types-PyYAML>=6",',
                "]",
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text(
        "\n".join(
            [
                "import frontmatter",
                "import yaml",
                "from markdown_it import MarkdownIt",
                "from slugify import slugify",
                "",
                'VALUE = yaml.safe_dump({"html": MarkdownIt().render("# A"), "metadata": frontmatter.Post("").metadata, "slug": slugify("A B")})',
                "",
            ]
        )
    )

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            "_deptry",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("declared", [True, False])
def test_deptry_checks_sageparse_distribution_ownership(tmp_path: pathlib.Path, declared: bool) -> None:
    project = tmp_path / "compiler-consumer"
    package = project / "src" / "compiler_consumer"
    package.mkdir(parents=True)
    dependencies = ["tree-sitter-sage @ git+https://github.com/dzackgarza/tree-sitter-sage"] if declared else []
    (project / "pyproject.toml").write_text(
        f'[project]\nname = "compiler-consumer"\nversion = "0.1.0"\nrequires-python = ">=3.14"\ndependencies = {json.dumps(dependencies)}\n'
    )
    (package / "__init__.py").write_text("from sageparse import lower\nfrom sageparse.extensions.research import EXTENSION\n")
    result = run_just(ROOT / "justfiles" / "python.just", project, "_deptry")
    output = result.stdout + result.stderr
    if declared:
        assert result.returncode == 0, output
    else:
        assert result.returncode != 0, output
        assert "DEP001" in output and "sageparse" in output


@pytest.mark.parametrize("declared", [True, False])
def test_deptry_tracks_pytest_public_and_internal_modules(tmp_path: pathlib.Path, declared: bool) -> None:
    project = tmp_path / "pytest-consumer"
    project.mkdir()
    dependencies = ["pytest"] if declared else []
    (project / "pyproject.toml").write_text(f'[project]\nname = "pytest-consumer"\nversion = "0.1.0"\nrequires-python = ">=3.14"\ndependencies = {json.dumps(dependencies)}\n')
    (project / "collector.py").write_text("import pytest\nfrom _pytest.assertion.rewrite import rewrite_asserts\n")
    result = run_just(ROOT / "justfiles" / "python.just", project, "_deptry")
    output = result.stdout + result.stderr
    if declared:
        assert result.returncode == 0, output
    else:
        assert result.returncode != 0, output
        assert "DEP001" in output and "pytest" in output and "_pytest" in output


@pytest.mark.parametrize("declared", [True, False])
def test_deptry_tracks_shipped_sage_collector_dependencies(tmp_path: pathlib.Path, declared: bool) -> None:
    project = tmp_path / "collector-owner"
    plugins = project / "tool-artifacts" / "pytest_plugins"
    shutil.copytree(ROOT / "tool-artifacts" / "pytest_plugins", plugins, ignore=shutil.ignore_patterns("__pycache__"))
    dependencies = ["pytest"] if declared else []
    (project / "pyproject.toml").write_text(f'[project]\nname = "collector-owner"\nversion = "0.1.0"\nrequires-python = ">=3.14"\ndependencies = {json.dumps(dependencies)}\n')
    result = run_just(ROOT / "justfiles" / "python.just", project, "_deptry")
    output = result.stdout + result.stderr
    if declared:
        assert result.returncode == 0, output
    else:
        assert result.returncode != 0, output
        assert "DEP001" in output and "pytest" in output and "_pytest" in output


def test_deptry_allows_framework_required_import_invisible_dependencies(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "framework-runtime-dependency-project"
    package_dir = project / "src" / "framework_runtime_dependency_project"
    package_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "framework-runtime-dependency-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = [",
                '    "fastapi>=0.115",',
                '    "python-multipart>=0.0.20",',
                "]",
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text(
        "\n".join(
            [
                "from fastapi import FastAPI, File",
                "",
                "app = FastAPI()",
                "",
                '@app.post("/upload")',
                "async def upload(payload: bytes = File(...)) -> int:",
                "    return len(payload)",
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "python.just", project, "_deptry")
    output = result.stdout + result.stderr

    assert result.returncode == 0, output
    assert "DEP002" not in output


def test_deptry_still_blocks_missing_import_dependencies(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "missing-dependency-project"
    package_dir = project / "src" / "missing_dependency_project"
    package_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "missing-dependency-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text(
        "\n".join(
            [
                "import requests",
                "",
                'VALUE = requests.get("https://example.com", timeout=1).status_code',
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "python.just", project, "_deptry")
    output = result.stdout + result.stderr

    assert result.returncode != 0, output
    assert "DEP001" in output
    assert "missing/import dependency issues" in output
    assert TRIAGE_MARKER in output


def test_deptry_accepts_first_party_imports_in_src_layout(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "first-party-project"
    package_dir = project / "src" / "first_party_project"
    package_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "first-party-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
            ]
        )
    )
    (package_dir / "core.py").write_text("VALUE = 42\n")
    (package_dir / "__init__.py").write_text(
        "\n".join(
            [
                "from first_party_project.core import VALUE",
                "",
                "RESULT = VALUE",
                "",
            ]
        )
    )

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            "_deptry",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_deptry_checks_non_src_python_files_in_src_layout(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "mixed-root-project"
    package_dir = project / "src" / "mixed_root_project"
    tools_dir = project / "tools"
    package_dir.mkdir(parents=True)
    tools_dir.mkdir()
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "mixed-root-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text("VALUE = 42\n")
    (tools_dir / "uses_slugify.py").write_text(
        "\n".join(
            [
                "from slugify import slugify",
                "",
                'VALUE = slugify("A B")',
                "",
            ]
        )
    )

    result = run_just(ROOT / "justfiles" / "python.just", project, "_deptry")
    output = result.stdout + result.stderr

    assert result.returncode != 0, output
    assert TRIAGE_MARKER in output


def test_deptry_accepts_multiple_declared_first_party_modules(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "multi-first-party-project"
    app_dir = project / "src" / "multi_first_party_project"
    plugin_a_dir = project / "first_party" / "plugin_a"
    plugin_b_dir = project / "first_party" / "plugin_b"
    app_dir.mkdir(parents=True)
    plugin_a_dir.mkdir(parents=True)
    plugin_b_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "multi-first-party-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
                "[tool.hatch.build.targets.wheel]",
                'packages = ["first_party/plugin_a", "first_party/plugin_b"]',
                "",
            ]
        )
    )
    (app_dir / "__init__.py").write_text(
        "\n".join(
            [
                "from plugin_a import VALUE_A",
                "from plugin_b import VALUE_B",
                "",
                "RESULT = VALUE_A + VALUE_B",
                "",
            ]
        )
    )
    (plugin_a_dir / "__init__.py").write_text("VALUE_A = 20\n")
    (plugin_b_dir / "__init__.py").write_text("VALUE_B = 22\n")

    result = run_just(ROOT / "justfiles" / "python.just", project, "_deptry")

    assert result.returncode == 0, result.stdout + result.stderr


def test_deptry_treats_pep723_script_dependencies_as_script_owned(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "pep723-script-project"
    package_dir = project / "src" / "pep723_script_project"
    script_dir = project / "tool-artifacts" / "scripts"
    package_dir.mkdir(parents=True)
    script_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "pep723-script-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text("VALUE = 42\n")
    (script_dir / "make_slug.py").write_text(
        "\n".join(
            [
                "# /// script",
                '# dependencies = ["python-slugify>=8"]',
                "# ///",
                "",
                "from slugify import slugify",
                "",
                'VALUE = slugify("A B")',
                "",
            ]
        )
    )

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            "_deptry",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_mypy_recipe_fails_when_mypy_reports_type_errors(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "typed-failure-project"
    package_dir = project / "src" / "typed_failure_project"
    package_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "typed-failure-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
                "[tool.setuptools.packages.find]",
                'where = ["src"]',
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text('VALUE: int = "not an int"\n')

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            "_mypy",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "Incompatible types in assignment" in output
    assert "mypy type checking failed after mypy started" in output
    assert "mypy environment setup failed before type checking" not in output


@pytest.mark.parametrize(
    "recipe",
    ["_mypy", "_ast-grep", "_jscpd-python", "_lizard-python"],
)
def test_python_diff_scoped_recipes_accept_metadata_only_changes(
    tmp_path: pathlib.Path,
    recipe: str,
) -> None:
    project = tmp_path / "diff-scoped-python-project"
    package_dir = project / "src" / "diff_scoped_python_project"
    package_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "diff-scoped-python-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
                "[tool.setuptools.packages.find]",
                'where = ["src"]',
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text("VALUE: int = 1\n")
    (package_dir / "legacy.py").write_text('VALUE: int = "not an int"\n')

    subprocess.run(["git", "init", "-b", "main"], cwd=project, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "core.hooksPath", "/dev/null"],
        cwd=project,
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "config", "user.email", "qc@example.invalid"], cwd=project, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "QC Fixture"], cwd=project, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=project, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Initial commit"],
        cwd=project,
        check=True,
        text=True,
        capture_output=True,
    )
    subprocess.run(["git", "clone", "--bare", str(project), str(tmp_path / "remote.git")], check=True, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", str(tmp_path / "remote.git")], cwd=project, check=True, capture_output=True)
    subprocess.run(["git", "push", "-u", "origin", "main"], cwd=project, check=True, capture_output=True)

    (project / "README.md").write_text("metadata only\n")
    subprocess.run(["git", "add", "README.md"], cwd=project, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Change docs"],
        cwd=project,
        check=True,
        text=True,
        capture_output=True,
    )

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            recipe,
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output


def test_commit_gate_does_not_block_on_doctor_or_types(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "missing-pyproject-project"
    package_dir = project / "src" / "missing_pyproject_project"
    tests_dir = project / "tests"
    package_dir.mkdir(parents=True)
    tests_dir.mkdir()
    (package_dir / "__init__.py").write_text("import yaml\n")
    (tests_dir / "test_placeholder.py").write_text("def test_placeholder() -> None:\n    assert True\n")

    (project / "justfile").write_text((ROOT / "scaffolds" / "python" / "justfile").read_text())

    init_git_repo(project)
    result = run_just(ROOT / "justfiles" / "python.just", project, "test-commit")
    output = result.stdout + result.stderr

    assert result.returncode == 0, output
    assert "Staged syntax: 0 file(s) checked" in output
    assert "QC doctor preflight failed" not in output
    assert "Running: mypy type checking" not in output
    assert 'Library stubs not installed for "yaml"' not in output


def test_python_subgate_doctor_preflight_accepts_central_bun_python_profile(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "composite-project"
    project.mkdir()
    (project / "pyproject.toml").write_text('[project]\nname = "composite-project"\nversion = "0.1.0"\n')
    (project / "package.json").write_text('{"scripts": {}}\n')
    (project / "bun.lock").write_text("")
    (project / "justfile").write_text((ROOT / "scaffolds" / "bun-python" / "justfile").read_text())

    result = run_just(ROOT / "justfiles" / "python.just", project, "_doctor-preflight")
    output = result.stdout + result.stderr

    assert result.returncode == 0, output
    assert "QC doctor preflight passed" in output


def test_mypy_private_recipe_does_not_apply_python_project_preflight_to_sage_pass(
    tmp_path: pathlib.Path,
) -> None:
    project = project_with_sage_file(tmp_path)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "sage-support"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
            ]
        )
    )
    (project / "support.py").write_text("VALUE: int = 1\n")

    result = run_just(ROOT / "justfiles" / "python.just", project, "_mypy")
    output = result.stdout + result.stderr

    assert result.returncode == 0, output
    assert "Python project preflight check" not in output


def test_mypy_checks_project_code_and_never_a_test_file(
    tmp_path: pathlib.Path,
) -> None:
    """Test files are never mypy targets (#456); project code still is."""
    project = tmp_path / "typed-project"
    project.mkdir()
    (project / "pyproject.toml").write_text('[project]\nname = "typed-project"\nversion = "0.1.0"\nrequires-python = ">=3.14"\n')
    type_error = 'VALUE: int = "not an int"\n'
    test_files = [
        "tests/helpers.py",
        "pkg/test/support.py",
        "test_top.py",
        "pkg/parser_test.py",
        "conftest.py",
    ]
    for relative in ["pkg/module.py", *test_files]:
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(type_error)

    result = run_just(ROOT / "justfiles" / "python.just", project, "_mypy")
    output = result.stdout + result.stderr

    assert result.returncode != 0, output
    assert "pkg/module.py:1: error" in output, output
    assert [relative for relative in test_files if relative in output] == [], output


def test_mypy_uses_declared_dependency_group_type_stubs(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "stub-project"
    package_dir = project / "src" / "stub_project"
    package_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "stub-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                'dependencies = ["unidiff>=0.7.5"]',
                "",
                "[dependency-groups]",
                'dev = ["types-unidiff>=0.7.0.20260518"]',
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
                "[tool.setuptools.packages.find]",
                'where = ["src"]',
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text(
        "\n".join(
            [
                "from unidiff import PatchSet",
                "",
                "",
                "def parse_patch(text: str) -> int:",
                "    return len(PatchSet(text.splitlines(keepends=True)))",
                "",
            ]
        )
    )

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            "_mypy",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "Library stubs not installed" not in output


def test_mypy_uses_pep723_script_dependencies(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "script-typed-project"
    package_dir = project / "src" / "script_typed_project"
    script_dir = project / "tool-artifacts" / "scripts"
    package_dir.mkdir(parents=True)
    script_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "script-typed-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
                "[tool.setuptools.packages.find]",
                'where = ["src"]',
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text("VALUE = 42\n")
    (script_dir / "fetch_status.py").write_text(
        "\n".join(
            [
                "# /// script",
                '# dependencies = ["requests>=2", "types-requests>=2"]',
                "# ///",
                "",
                "import requests",
                "",
                "",
                "def fetch_status(url: str) -> int:",
                "    response = requests.get(url, timeout=3)",
                "    return response.status_code",
                "",
            ]
        )
    )

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            "_mypy",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert 'Cannot find implementation or library stub for module named "requests"' not in output
    assert 'Library stubs not installed for "requests"' not in output


def test_mypy_ignores_pep723_script_without_dependencies(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "empty-script-metadata-project"
    package_dir = project / "src" / "empty_script_metadata_project"
    script_dir = project / "tool-artifacts" / "scripts"
    package_dir.mkdir(parents=True)
    script_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "empty-script-metadata-project"',
                'version = "0.1.0"',
                'requires-python = ">=3.14"',
                "dependencies = []",
                "",
                "[build-system]",
                'requires = ["setuptools"]',
                'build-backend = "setuptools.build_meta"',
                "",
                "[tool.setuptools.packages.find]",
                'where = ["src"]',
                "",
            ]
        )
    )
    (package_dir / "__init__.py").write_text("VALUE: int = 42\n")
    (script_dir / "read_config.py").write_text(
        "\n".join(
            [
                "# /// script",
                "# ///",
                "",
                "from pathlib import Path",
                "",
                "",
                "def read_config(path: Path) -> str:",
                "    return path.read_text()",
                "",
            ]
        )
    )

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "python.just"),
            "-d",
            str(project),
            "_mypy",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "Unexpected '\"'" not in output


def test_rust_preflight_accepts_nested_cargo_manifest_and_routes_missing_tests(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "tauri-project"
    source_dir = project / "src-tauri" / "src"
    source_dir.mkdir(parents=True)
    (project / "src-tauri" / "Cargo.toml").write_text(
        "\n".join(
            [
                "[package]",
                'name = "tauri-project"',
                'version = "0.1.0"',
                'edition = "2021"',
                "",
            ]
        )
    )
    (source_dir / "lib.rs").write_text("pub fn value() -> u8 { 42 }\n")

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "rust.just"),
            "-d",
            str(project),
            "_check-rust-project",
        ],
        cwd=project,
        env=os.environ | {"AI_REVIEW_CI_FAILURE_MODE": "triage"},
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert "Rust project must have a Cargo.toml file" not in output
    assert "QC FAILURE — CI recorded missing project-test coverage" in output
    assert "development diagnostic" in output
    assert "SUBAGENT" not in output


def test_rust_normalization_formats_nested_manifest_project(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "rust-project"
    source_dir = project / "src-tauri" / "src"
    source_dir.mkdir(parents=True)
    (project / "src-tauri" / "Cargo.toml").write_text(
        "\n".join(
            [
                "[package]",
                'name = "rust-project"',
                'version = "0.1.0"',
                'edition = "2021"',
                "",
            ]
        )
    )
    (source_dir / "lib.rs").write_text("pub fn value()->u8{42}\n")

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "rust.just"),
            "-d",
            str(project),
            "_normalize",
            "_rustfmt",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert (source_dir / "lib.rs").read_text() == "pub fn value() -> u8 {\n    42\n}\n"


def test_rust_normalization_formats_a_workspace_and_its_members(
    tmp_path: pathlib.Path,
) -> None:
    project = tmp_path / "rust-workspace"
    project.mkdir(parents=True)
    (project / "Cargo.toml").write_text('[workspace]\nmembers = ["server", "desktop"]\nresolver = "2"\n')
    for member in ("server", "desktop"):
        (project / member / "src").mkdir(parents=True)
        (project / member / "Cargo.toml").write_text(f'[package]\nname = "{member}"\nversion = "0.1.0"\nedition = "2021"\n')
        (project / member / "src" / "lib.rs").write_text("pub fn value()->u8{42}\n")

    result = subprocess.run(
        [
            "just",
            "--justfile",
            str(ROOT / "justfiles" / "rust.just"),
            "-d",
            str(project),
            "_normalize",
            "_rustfmt",
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    for member in ("server", "desktop"):
        formatted = (project / member / "src" / "lib.rs").read_text()
        assert formatted == "pub fn value() -> u8 {\n    42\n}\n"


SCAFFOLD_DELEGATES = {
    "python": ("python.just",),
    "rust": ("rust.just",),
    "bun": ("bun.just",),
    "bun-playwright": ("bun.just",),
    "bun-python": ("bun-python.just",),
    "sage": ("sage.just",),
}


def test_direct_failure_mode_forbids_review_ceremony() -> None:
    result = subprocess.run(
        [str(ROOT / "tool-artifacts" / "scripts" / "emit-triage-directive.sh")],
        env=os.environ | {"AI_REVIEW_CI_FAILURE_MODE": "direct"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "explicitly invoked check returned a nonzero result" in result.stdout
    assert "does not change the current work objective" in result.stdout
    assert "TRIAGE REQUIRED" not in result.stdout
    assert "subagent" not in result.stdout.lower()


def test_ci_failure_mode_does_not_redirect_implementation() -> None:
    result = subprocess.run(
        [str(ROOT / "tool-artifacts" / "scripts" / "emit-triage-directive.sh")],
        env=os.environ | {"AI_REVIEW_CI_FAILURE_MODE": "triage"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "QC FAILURE — CI diagnostic recorded" in result.stdout
    assert "development publication is nonblocking" in result.stdout
    assert "does not redirect the current implementation task" in result.stdout
    assert "TRIAGE REQUIRED" not in result.stdout
    assert "subagent" not in result.stdout.lower()


@pytest.mark.parametrize("language", sorted(SCAFFOLD_DELEGATES))
@pytest.mark.parametrize("recipe", ["test-commit", "test-push", "test-ci"])
def test_scaffold_bare_just_entrypoint_survives_working_directory_binding(
    tmp_path: pathlib.Path,
    language: str,
    recipe: str,
) -> None:
    """A bare `just <recipe>` in a scaffold consumer parses and routes under
    just >= 1.46 without a JUST_WORKING_DIRECTORY export (#17)."""
    project = tmp_path / f"{language}-project"
    project.mkdir()
    (project / "justfile").write_text((ROOT / "scaffolds" / language / "justfile").read_text())

    clean_env = {k: v for k, v in os.environ.items() if k != "JUST_WORKING_DIRECTORY"}
    result = subprocess.run(
        ["just", "--dry-run", recipe],
        cwd=project,
        env=clean_env,
        text=True,
        capture_output=True,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    for justfile_name in SCAFFOLD_DELEGATES[language]:
        assert f"-f ~/ai-review-ci/justfiles/{justfile_name}" in output
    assert "-d ." in output
    assert recipe in output


@pytest.mark.parametrize("language", sorted(SCAFFOLD_DELEGATES))
def test_scaffold_does_not_export_working_directory_routing_hint(language: str) -> None:
    """No scaffold may reintroduce a JUST_WORKING_DIRECTORY export: under just
    >= 1.46 that env var alone breaks bare `just` argument parsing (#17)."""
    scaffold = (ROOT / "scaffolds" / language / "justfile").read_text()
    assert "JUST_WORKING_DIRECTORY" not in scaffold


def test_docs_and_configs_qc_routes_formatting_and_link_validation(tmp_path: pathlib.Path) -> None:
    commit = subprocess.run(
        [
            "just",
            "--dry-run",
            "--justfile",
            str(ROOT / "justfiles" / "docs-and-configs.just"),
            "-d",
            str(tmp_path),
            "test-commit",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    push = subprocess.run(
        [
            "just",
            "--dry-run",
            "--justfile",
            str(ROOT / "justfiles" / "docs-and-configs.just"),
            "-d",
            str(tmp_path),
            "test-push",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    links = subprocess.run(
        [
            "just",
            "--dry-run",
            "--justfile",
            str(ROOT / "justfiles" / "docs-and-configs.just"),
            "-d",
            str(tmp_path),
            "_check-links",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    profile_justfile = str(ROOT / "justfiles" / "docs-and-configs.just")

    assert commit.returncode == 0, commit.stderr
    assert "_local-check" in commit.stderr
    assert "_format-structured-text" not in commit.stderr
    assert push.returncode == 0, push.stderr
    assert "_local-check" in push.stderr
    assert "_check-links" not in push.stderr
    ci = recipe_body((ROOT / "justfiles" / "docs-and-configs.just").read_text(), "test-ci")
    assert "ci-triage.py" in ci
    assert links.returncode == 0, links.stderr
    assert "lychee --no-progress" in links.stderr


LOCAL_QC_OVERRIDE_FILES = (
    "biome.json",
    "biome.jsonc",
    ".biome.json",
    ".biome.jsonc",
    "eslint.config.js",
    "eslint.config.mjs",
    "eslint.config.cjs",
    "eslint.config.ts",
    "eslint.config.mts",
    "eslint.config.cts",
    "knip.json",
    "knip.jsonc",
    ".knip.json",
    ".knip.jsonc",
    "knip.ts",
    "knip.js",
    "knip.config.ts",
    "knip.config.js",
    "lint-staged.config.js",
    "lint-staged.config.cjs",
    "lint-staged.config.mjs",
    ".lintstagedrc",
    ".lintstagedrc.js",
    ".lintstagedrc.cjs",
    ".lintstagedrc.mjs",
    ".lintstagedrc.json",
    ".lintstagedrc.yaml",
    ".lintstagedrc.yml",
)


def compliant_bun_project(tmp_path: pathlib.Path, manifest: dict[str, Any] | None = None) -> pathlib.Path:
    """A bun project that satisfies every _check-ts-project rule except QC config isolation."""
    project = tmp_path / "bun-project"
    (project / "tests").mkdir(parents=True)
    (project / "package.json").write_text(json.dumps(manifest or {"name": "ts-preflight-fixture", "version": "1.0.0"}) + "\n")
    (project / "bun.lock").write_text("{}\n")
    (project / "tests" / "app.test.ts").write_text("import { expect, test } from 'bun:test';\ntest('t', () => expect(1).toBe(1));\n")
    return project


def test_ts_preflight_accepts_a_project_with_no_local_qc_config(tmp_path: pathlib.Path) -> None:
    """Positive control: the detector must not reject a project that owns no QC tool config."""
    project = compliant_bun_project(tmp_path)

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_check-ts-project")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output


@pytest.mark.parametrize("config", LOCAL_QC_OVERRIDE_FILES)
def test_ts_preflight_rejects_every_discoverable_local_qc_config(tmp_path: pathlib.Path, config: str) -> None:
    """A project-local config any QC tool would load diverges local QC from canonical CI (#292)."""
    project = compliant_bun_project(tmp_path)
    (project / config).write_text("{}\n")

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_check-ts-project")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert config in output, output


@pytest.mark.parametrize("key", ["knip", "lint-staged"])
def test_ts_preflight_rejects_qc_config_embedded_in_the_package_manifest(tmp_path: pathlib.Path, key: str) -> None:
    """knip and lint-staged also load config from a package.json key, not just a config file (#292)."""
    project = compliant_bun_project(tmp_path, {"name": "manifest-config-fixture", "version": "1.0.0", key: {}})

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_check-ts-project")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert f"package.json#{key}" in output, output


SHARED_MANIFEST_OVERRIDES = (
    ("setup.cfg", "[mypy]\nwarn_return_any = True\n"),
    ("setup.cfg", "[coverage:run]\nbranch = True\n"),
    ("setup.cfg", "[importlinter]\nroot_package = app\n"),
    ("tox.ini", "[coverage:run]\nbranch = True\n"),
)


def compliant_python_project(tmp_path: pathlib.Path) -> pathlib.Path:
    """A python project that satisfies every _check-python-project rule except QC config isolation."""
    project = tmp_path / "python-project"
    (project / "tests").mkdir(parents=True)
    (project / "pyproject.toml").write_text('[project]\nname = "preflight-fixture"\nrequires-python = ">=3.14"\n')
    (project / "tests" / "test_app.py").write_text("def test_app() -> None:\n    assert 1 == 1\n")
    return project


def test_python_preflight_accepts_a_project_with_no_local_qc_config(tmp_path: pathlib.Path) -> None:
    """Positive control: a project owning no QC tool config must pass."""
    project = compliant_python_project(tmp_path)

    result = run_just(ROOT / "justfiles" / "python.just", project, "_check-python-project")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output


@pytest.mark.parametrize(("manifest", "body"), SHARED_MANIFEST_OVERRIDES)
def test_python_preflight_rejects_qc_config_in_shared_manifests(tmp_path: pathlib.Path, manifest: str, body: str) -> None:
    """mypy, coverage, and import-linter all read setup.cfg/tox.ini, which went unaudited (#292)."""
    project = compliant_python_project(tmp_path)
    (project / manifest).write_text(body)

    result = run_just(ROOT / "justfiles" / "python.just", project, "_check-python-project")

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert manifest in output, output


def test_python_preflight_allows_pytest_config_global_qc_does_not_supply(tmp_path: pathlib.Path) -> None:
    """Global QC passes pytest no config, so a project-local one overrides nothing (#292 part 2)."""
    project = compliant_python_project(tmp_path)
    (project / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n")

    result = run_just(ROOT / "justfiles" / "python.just", project, "_check-python-project")

    output = result.stdout + result.stderr
    assert result.returncode == 0, output


def test_every_generated_qc_config_matches_its_generator(tmp_path: pathlib.Path) -> None:
    """qc-excludes.toml is the single owner of QC directory exclusions (#375).

    The knip check above proves this for one file. The invariant covers every
    config sync_qc_excludes.py writes: a hand edit, or a qc-excludes.toml change
    that was never synced out, silently desynchronises what QC actually scans.
    """
    qc_root = tmp_path / "tool-configs"
    shutil.copytree(ROOT / "tool-configs", qc_root)
    result = subprocess.run(
        ["uv", "run", str(ROOT / "tool-artifacts" / "scripts" / "sync_qc_excludes.py"), str(qc_root / "qc-excludes.toml")],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    drifted = [path.name for path in sorted(qc_root.iterdir()) if path.is_file() and path.read_bytes() != (ROOT / "tool-configs" / path.name).read_bytes()]
    assert drifted == [], drifted


def test_global_stub_library_resolves_from_a_downstream_project(tmp_path: pathlib.Path) -> None:
    """typings/ is the shared stub library; it must resolve from any project's cwd.

    mypy_path entries are cwd-relative, so a bare `mypy_path = typings` resolves to
    <project>/typings downstream and the global stubs never load. A downstream repo
    then grows its own typings/ — the splintering the shared library exists to prevent.
    """
    project = tmp_path / "downstream"
    project.mkdir()
    (project / "pyproject.toml").write_text('[project]\nname = "downstream"\nversion = "0.1.0"\nrequires-python = ">=3.14"\n')
    (project / "uses_stub.py").write_text("from sarif_pydantic import Sarif\n\n__all__ = ['Sarif']\n")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "add", "-A"], cwd=project, check=True)

    result = run_just(ROOT / "justfiles" / "python.just", project, "_mypy")

    output = result.stdout + result.stderr
    assert 'named "sarif_pydantic"' not in output, output


def test_shared_pycodestyle_stubs_check_report_boundary(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "style-consumer"
    project.mkdir()
    (project / "pyproject.toml").write_text('[project]\nname = "style-consumer"\nversion = "0.1.0"\nrequires-python = ">=3.14"\ndependencies = ["pycodestyle==2.15.0"]\n')
    source = project / "style_consumer.py"
    valid = """from collections.abc import Callable
from optparse import Values
from pycodestyle import BaseReport, Checker, StyleGuide

class Report(BaseReport):
    def __init__(self, options: Values) -> None:
        super().__init__(options)
        self.findings: list[str] = []

    def error(self, line_number: int, offset: int, text: str, check: Callable[..., object]) -> str | None:
        code = super().error(line_number, offset, text, check)
        if code is not None:
            self.findings.append(code)
        return code

style = StyleGuide(reporter=Report)
report = Report(style.options)
checker = Checker(lines=["x=1\\n"], options=style.options, report=report)
assert checker.check_all() == 1
assert report.findings == ["E225"]
"""
    source.write_text(valid)
    run_git(project, "init", "-q").check_returncode()
    run_git(project, "add", "-A").check_returncode()
    execution = subprocess.run(
        ["uv", "run", "--no-project", "--python", "3.14", "--with", "pycodestyle==2.15.0", "python", str(source)],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )
    assert execution.returncode == 0, execution.stdout + execution.stderr
    result = run_just(ROOT / "justfiles" / "python.just", project, "_mypy")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Success: no issues found" in result.stdout
    source.write_text(valid + '\nreport.error("bad line", 0, "E225 invalid", lambda: None)\n')
    run_git(project, "add", "-A").check_returncode()
    result = run_just(ROOT / "justfiles" / "python.just", project, "_mypy")
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert 'Argument 1 to "error"' in output and "incompatible type" in output


def test_biome_recipes_pin_the_config_schema_version(tmp_path: pathlib.Path) -> None:
    config = json.loads((ROOT / "tool-configs" / "biome.json").read_text())
    version = config["$schema"].split("/")[-2]
    result = subprocess.run(
        ["just", "--justfile", str(ROOT / "justfiles" / "bun.just"), "-d", str(tmp_path), "--dry-run", "_biome", "_normalize"],
        text=True,
        capture_output=True,
        check=True,
    )
    commands = [line for line in (result.stdout + result.stderr).splitlines() if "with-central-biome-config.sh" in line and "biome check" in line]
    assert len(commands) == 2, commands
    for command in commands:
        assert f"bun x --package @biomejs/biome@{version} biome check" in command, command


def test_biome_applies_central_parser_options_to_project_files(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "biome-project"
    (project / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    (project / "src" / "app.css").write_text('@import "tailwindcss";\n\n@theme {\n  --color-ink: #111;\n}\n\n.a {\n  @apply flex;\n}\n')

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_biome")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "configuration schema version does not match" not in result.stdout + result.stderr
    assert not (project / "biome.json").exists()


@pytest.mark.parametrize("write", [False, True])
def test_biome_preserves_structured_text_and_fixture_inputs(tmp_path: pathlib.Path, write: bool) -> None:
    project = tmp_path / "bun-project"
    project.mkdir()
    init_git_repo(project)
    frontmatter = "---\ntitle: Coble surfaces\n---\n\n# Coble surfaces\n"
    protected = {
        "src/book.md": frontmatter,
        "src/book.markdown": frontmatter,
        "src/book.qmd": frontmatter,
        "src/settings.yaml": "key:    value\n",
        "src/settings.yml": "key:    value\n",
        "src/test/fixtures/example.ts": "export const bad={x:1}\n",
        "tests/fixtures/example.ts": "export const bad={x:1}\n",
        "test/fixtures/example.ts": "export const bad={x:1}\n",
    }
    for name, content in protected.items():
        file = project / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
    owned = project / "src" / "owned.ts"
    formatted = "export const a = { b: 1 };\n"
    owned.write_text("export const a={b:1}\n" if write else formatted)

    if write:
        config = ROOT / "tool-configs" / "biome.json"
        version = json.loads(config.read_text())["$schema"].split("/")[-2]
        result = subprocess.run(
            [
                str(ROOT / "tool-artifacts" / "scripts" / "with-central-biome-config.sh"),
                str(config),
                "bun",
                "x",
                "--package",
                f"@biomejs/biome@{version}",
                "biome",
                "check",
                "--write",
                ".",
            ],
            cwd=project,
            text=True,
            capture_output=True,
            check=False,
        )
    else:
        result = run_just(ROOT / "justfiles" / "bun.just", project, "_biome")

    assert result.returncode == 0, result.stdout + result.stderr
    for name, content in protected.items():
        assert (project / name).read_text() == content, name
    assert owned.read_text() == formatted
    assert not (project / "biome.json").exists()


@pytest.mark.parametrize("include_authored", [False, True])
def test_bun_normalize_preserves_generator_output(tmp_path: pathlib.Path, include_authored: bool) -> None:
    project = tmp_path / "bun-project"
    generated = project / "src" / "generated" / "openapi.ts"
    generated.parent.mkdir(parents=True)
    init_git_repo(project)
    spec = project / "openapi.json"
    spec.write_text(
        json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "Fixture", "version": "1.0.0"},
                "paths": {
                    "/version": {
                        "get": {
                            "responses": {
                                "200": {
                                    "description": "OK",
                                    "content": {"application/json": {"schema": {"type": "string"}}},
                                }
                            }
                        }
                    }
                },
            }
        )
    )
    generator = [
        "bun",
        "x",
        "--package",
        "openapi-typescript@7.13.0",
        "openapi-typescript",
        str(spec),
        "--default-non-nullable=false",
    ]
    before = subprocess.check_output(generator, cwd=project)
    generated.write_bytes(before)
    authored = project / "src" / "generated-client.js"
    if include_authored:
        authored.write_text("export const value={x:1}\n")
    assert run_git(project, "add", ".").returncode == 0

    commit_check = run_just(ROOT / "justfiles" / "bun.just", project, "test-commit")
    assert commit_check.returncode == 0, commit_check.stdout + commit_check.stderr
    assert generated.read_bytes() == before
    result = run_just(ROOT / "justfiles" / "bun.just", project, "_normalize")

    assert generated.read_bytes() == before, result.stdout + result.stderr
    assert result.returncode == 0, result.stdout + result.stderr
    assert subprocess.check_output(generator, cwd=project) == generated.read_bytes()
    assert run_git(project, "diff", "--exit-code", "--", str(generated)).returncode == 0
    if include_authored:
        assert authored.read_text() == "export const value = { x: 1 };\n"
        result = run_just(ROOT / "justfiles" / "bun.just", project, "_biome")
        assert result.returncode == 0, result.stdout + result.stderr
        authored.write_text("export const value={x:1}\n")
        result = run_just(ROOT / "justfiles" / "bun.just", project, "_biome")
        assert result.returncode != 0
        assert "generated-client.js format" in result.stdout + result.stderr


@pytest.mark.parametrize("directory", [".claude/worktrees", ".worktrees"])
def test_biome_checks_current_worktree_but_excludes_nested_worktrees(tmp_path: pathlib.Path, directory: str) -> None:
    project = tmp_path / "project"
    project.mkdir()
    init_git_repo(project)
    formatted = "export const value = { x: 1 };\n"
    unformatted = "export const value={x:1}\n"
    (project / "app.ts").write_text(formatted)
    assert run_git(project, "add", "app.ts").returncode == 0
    commit_without_hooks(project, "base")
    worktree = project / directory / "feature"
    added = run_git(project, "-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(worktree))
    assert added.returncode == 0, added.stdout + added.stderr

    result = run_just(ROOT / "justfiles" / "bun.just", worktree, "_biome")
    assert result.returncode == 0, result.stdout + result.stderr
    (worktree / "app.ts").write_text(unformatted)
    result = run_just(ROOT / "justfiles" / "bun.just", worktree, "_biome")
    assert result.returncode != 0
    assert "app.ts format" in result.stdout + result.stderr
    assert not (worktree / "biome.json").exists()

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_biome")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (worktree / "app.ts").read_text() == unformatted
    assert not (project / "biome.json").exists()

    assert run_git(worktree, "add", "app.ts").returncode == 0
    config = ROOT / "tool-configs" / "biome.json"
    version = json.loads(config.read_text())["$schema"].split("/")[-2]
    normalized = subprocess.run(
        [
            str(ROOT / "tool-artifacts" / "scripts" / "with-central-biome-config.sh"),
            str(config),
            "bun",
            "x",
            "--package",
            f"@biomejs/biome@{version}",
            "biome",
            "check",
            "--write",
            "--unsafe",
            "app.ts",
        ],
        cwd=worktree,
        text=True,
        capture_output=True,
        check=False,
    )
    assert normalized.returncode == 0, normalized.stdout + normalized.stderr
    assert (worktree / "app.ts").read_text() == formatted
    assert not (worktree / "biome.json").exists()


def test_biome_still_blocks_unformatted_files(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "biome-project"
    (project / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    (project / "src" / "app.ts").write_text("export const a = {b:1}\n")

    result = run_just(ROOT / "justfiles" / "bun.just", project, "_biome")

    assert result.returncode != 0
    assert "app.ts format" in result.stdout + result.stderr
    assert not (project / "biome.json").exists()


def g04_finding(project: pathlib.Path, content: str) -> dict[str, Any]:
    return {
        "rule_id": "G04",
        "name": "eval() with variable",
        "severity": "critical",
        "category": "security",
        "file": str(project / "tests" / "e2e.test.ts"),
        "line": 1,
        "content": content,
        "notes": "eval() with a variable argument runs arbitrary code",
        "two_pass": False,
        "co_occurrence": False,
    }


def test_vibecheck_ignores_g04_puppeteer_member_eval(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "vibe-project"
    project.mkdir()
    payload = vibecheck_payload(
        g04_finding(project, "expect(await page.$eval(field, (input) => input.value)).toBe(1);"),
        g04_finding(project, "const n = await page.$$eval(rows, (all) => all.length);"),
    )
    env = os.environ | {"PATH": f"{write_fake_uvx_vibecheck(tmp_path, payload, exit_code=1)}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_vibecheck", env=env)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "ignored 2 G04 $eval/$$eval member-call false-positive finding(s)" in output


def test_vibecheck_still_blocks_g04_bare_eval(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "vibe-project"
    project.mkdir()
    payload = vibecheck_payload(g04_finding(project, "await page.$eval(field, () => eval(code));"))
    env = os.environ | {"PATH": f"{write_fake_uvx_vibecheck(tmp_path, payload, exit_code=1)}:{os.environ['PATH']}"}

    result = run_just(ROOT / "justfiles" / "shared.just", project, "_vibecheck", env=env)

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "eval() with variable" in output
