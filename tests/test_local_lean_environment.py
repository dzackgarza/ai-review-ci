"""The local gates refuse a change that the prepared tools, the locked dependencies or the time budget do not let them judge."""

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from ai_review_ci.local_lean import Unavailable, pinned_toolchain
from tests.conftest import LEAN_PROJECT as PROJECT
from tests.test_development_tiers import LOCAL_COMMIT, LOCAL_PUSH, git
from tests.test_local_feedback import commit, gate, published, put

pytestmark = pytest.mark.lean_boundary


def test_missing_dependency_is_an_environment_failure(project: Path) -> None:
    manifest = json.loads((project / "lake-manifest.json").read_text())
    package = {
        "name": "dependency",
        "type": "git",
        "url": "https://example.org/dependency",
        "rev": "0" * 40,
        "subDir": None,
        "manifestFile": "lake-manifest.json",
        "configFile": "lakefile.toml",
        "inherited": False,
    }
    commit(project, {"lake-manifest.json": json.dumps({**manifest, "packages": [package]})})
    put(project, {"tests/Proof.lean": "example : 1 = 1 := rfl\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert "ERROR: check unavailable" in output
    assert "dependency is not checked out at the locked revision" in output
    assert "_lean-build" in output


def test_locked_dependency_serves_the_worktree_and_the_snapshot(project: Path, tmp_path: Path) -> None:
    library = tmp_path / "library"
    library.mkdir()
    published(library, {"lakefile.toml": 'name = "library"\n[[lean_lib]]\nname = "Library"\n', "Library.lean": "def seven : Nat := 7\n"})
    require = f'[[require]]\nname = "library"\ngit = "{library}"\nrev = "main"\n'
    commit(project, {"lakefile.toml": PROJECT["lakefile.toml"] + require})
    status, output = gate(project, ["lake", "update"])
    assert status == 0, output
    commit(project, {"lake-manifest.json": (project / "lake-manifest.json").read_text()})
    put(project, {"Demo/User.lean": "import Library\n\ntheorem user : seven = 7 := rfl\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    (project / "Demo/User.lean").write_text("import Library\n")
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "snapshot of the candidate" in output
    assert "Lake compiled 1 changed" in output


def test_missing_lake_is_an_environment_failure(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("just", "git", "python3", "bash", "sh", "env"):
        (tools / name).symlink_to(shutil.which(name) or name)
    monkeypatch.setenv("PATH", str(tools))
    put(project, {"Demo/New.lean": "def new : Nat := 1\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert "ERROR: check unavailable: lake is not on PATH" in output


def test_pinned_toolchain_is_used_instead_of_another_lake(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    release = gate(project, ["lake", "--version"])[1].partition("(Lean version ")[2].partition(")")[0]
    other = tmp_path / "bin/lake"
    other.parent.mkdir()
    other.write_text("#!/bin/sh\necho 'Lake version 5.0.0 (Lean version 4.0.0)'\nexit 1\n")
    other.chmod(0o755)
    monkeypatch.setenv("PATH", f"{other.parent}:{os.environ['PATH']}")
    put(project, {"Demo/New.lean": "def new : Nat := 1\n", "lean-toolchain": f"leanprover/lean4:v{release}\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "Lake compiled" in output
    put(project, {"lean-toolchain": "leanprover/lean4:v4.0.1\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert "elan toolchain install leanprover/lean4:v4.0.1" in output


def test_pinned_toolchain_is_found_when_one_launcher_provides_elan_and_lake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A host can provide elan and lake as links to one launcher, for example into a container. Elan then says what is installed."""
    tools = tmp_path / "bin"
    tools.mkdir()
    launcher = tmp_path / "launcher"
    launcher.write_text('#!/bin/sh\n[ "${0##*/} $*" = "elan toolchain list" ] && echo "leanprover/lean4:v4.99.0 (default)"\n')
    launcher.chmod(0o755)
    for name in ("elan", "lake"):
        (tools / name).symlink_to(launcher)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    monkeypatch.setenv("ELAN_HOME", str(tmp_path / "elan"))
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.99.0\n")
    assert pinned_toolchain(tmp_path) == str(tools)
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.98.0\n")
    with pytest.raises(Unavailable, match="elan toolchain install leanprover/lean4:v4.98.0"):
        pinned_toolchain(tmp_path)


def test_slow_build_ends_at_the_budget_and_refuses(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_REVIEW_CI_LOCAL_BUDGET", "5")
    put(project, {"Demo/Slow.lean": "#eval IO.sleep 60000\n", "Demo/Wrong.lean": 'def wrong : Nat := "x"\n'})
    started = time.monotonic()
    status, output = gate(project, LOCAL_COMMIT)
    assert time.monotonic() - started < 15
    assert "No result: Lean" in output
    assert status == 1, output
    assert "Demo/Wrong.lean:1: error" in output
    git(project, "rm", "-qf", "Demo/Wrong.lean")
    status, output = gate(project, LOCAL_COMMIT)
    print(output)
    found = re.search(r"^No result: Lean: the time budget ended before Lake compiled .* \((\d+\.\d) s of 5 s\)$", output, re.MULTILINE)
    assert found is not None, output
    assert float(found[1]) <= 5.5, output
    assert "1 Lean step(s) without a result refuse the change" in output
    assert status == 1, output
    commit(project, {})
    status, output = gate(project, LOCAL_PUSH)
    assert re.search(r"^No result: Lean: the time budget ended before Lake compiled .* \(\d+\.\d s of 5 s\)$", output, re.MULTILINE), output
    assert "1 Lean step(s) without a result refuse the change" in output
    assert status == 1, output


def test_held_machine_refuses(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    locks = tmp_path / "locks"
    locks.mkdir()
    monkeypatch.setenv("AI_REVIEW_CI_HEAVY_GATE_LOCK_DIR", str(locks))
    monkeypatch.setenv("AI_REVIEW_CI_LOCAL_BUDGET", "5")
    put(project, {"Demo/Base.lean": "def base (n : Nat) : Nat := 1 + n\n"})
    holder = subprocess.Popen(["flock", str(locks / "slot-1.lock"), "sh", "-c", "echo held; sleep 20"], stdout=subprocess.PIPE, text=True)
    assert holder.stdout is not None
    assert holder.stdout.readline() == "held\n"
    try:
        status, output = gate(project, LOCAL_COMMIT)
    finally:
        holder.kill()
        holder.wait()
    assert re.search(r"^No result: Lean: another heavy gate held the machine .* \(\d+\.\d s of 5 s\)$", output, re.MULTILINE), output
    assert "1 Lean step(s) without a result refuse the change" in output
    assert status == 1, output


def test_result_separates_the_wait_for_another_gate_from_the_build(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    locks = tmp_path / "locks"
    locks.mkdir()
    monkeypatch.setenv("AI_REVIEW_CI_HEAVY_GATE_LOCK_DIR", str(locks))
    put(project, {"Demo/Base.lean": "def base (n : Nat) : Nat := 1 + n\n"})
    holder = subprocess.Popen(["flock", str(locks / "slot-1.lock"), "sh", "-c", "echo held; sleep 5"], stdout=subprocess.PIPE, text=True)
    assert holder.stdout is not None
    assert holder.stdout.readline() == "held\n"
    status, output = gate(project, LOCAL_COMMIT)
    holder.wait()
    assert status == 0, output
    assert "s waiting for another heavy gate" in output
