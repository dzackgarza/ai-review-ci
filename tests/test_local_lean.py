"""The local gates compile and lint the Lean part of a change with the real Lake."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.test_development_tiers import LOCAL_COMMIT, LOCAL_PUSH, git
from tests.test_local_feedback import commit, gate, published, put
from tests.test_measure_lean_tiers import measure
from tests.test_timing_history import require_command

pytestmark = pytest.mark.lean_boundary

PROJECT = {
    ".gitignore": ".lake/\n",
    "lakefile.toml": 'name = "demo"\ndefaultTargets = ["Demo"]\n[[lean_lib]]\nname = "Demo"\n',
    "Demo.lean": "import Demo.Far\n",
    "Demo/Base.lean": "def base (n : Nat) : Nat := n + 1\n",
    "Demo/Near.lean": "import Demo.Base\n\ndef near : Nat := base 2\n",
    "Demo/Far.lean": "import Demo.Near\n\ntheorem far : near = 3 := rfl\n",
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    require_command("lake")
    repo = tmp_path / "repo"
    repo.mkdir()
    published(repo, PROJECT)
    status, output = gate(repo, ["lake", "build"])
    assert status == 0, output
    put(repo, {"lake-manifest.json": (repo / "lake-manifest.json").read_text()})
    commit(repo, {})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


@pytest.mark.parametrize(
    ("name", "source", "expected"),
    [
        ("Demo/Base.lean", 'def base (n : Nat) : Nat := "x"\n', "Demo/Base.lean:1: error"),
        ("Demo/Base.lean", "def base (n : String) : String := n\n", "Demo/Near.lean:3: error"),
        ("Demo/Base.lean", "def base (n : Nat) : Nat := n + 1\n\ndef first (n m : Nat) : Nat := n\n", "Demo/Base.lean:3: linter.unusedVariables"),
        ("Demo/Base.lean", "def base (n : Nat) : Nat := n + 1\n\ntheorem hard : 1 = 2 := by sorry\n", "Demo/Base.lean:3: sorry"),
        ("Demo/New.lean", "import Demo.Absent\n", "bad import 'Demo.Absent'"),
        ("scripts/Report.lean", "def main : IO Unit := IO.println (1 : String)\n", "scripts/Report.lean:1: error"),
    ],
)
def test_commit_refuses_an_introduced_lean_defect(project: Path, name: str, source: str, expected: str) -> None:
    put(project, {name: source})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert expected in output
    assert "bad import 'Demo.Base'" not in output


def test_commit_accepts_correct_lean_code_and_keeps_the_build(project: Path) -> None:
    put(project, {"Demo/Base.lean": "def base (n : Nat) : Nat := Nat.succ n\n", "scripts/Report.lean": "import Demo\n\n#eval near\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "Lake compiled 2 changed and 1 importing file(s)" in output
    assert gate(project, ["lake", "build", "--no-build", "+Demo.Near"])[0] == 0


def test_push_compiles_the_indirect_importers(project: Path) -> None:
    change = {"Demo/Base.lean": "def base (n : Nat) : Nat := n + 2\n"}
    put(project, change)
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    commit(project, change)
    status, output = gate(project, LOCAL_PUSH)
    assert status == 1, output
    assert "Demo/Far.lean:3: error" in output


def test_removed_module_breaks_its_importer(project: Path) -> None:
    git(project, "mv", "Demo/Base.lean", "Demo/Moved.lean")
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert "Demo/Near.lean" in output
    assert "bad import 'Demo.Base'" in output


def test_older_findings_do_not_block(project: Path) -> None:
    old = "def base (n : Nat) : Nat := n + 1\n\ndef first (n m : Nat) : Nat := n\n\ntheorem hard : 1 = 2 := by sorry\n"
    commit(project, {"Demo/Base.lean": old, "Demo/Broken.lean": 'import Demo.Base\n\ndef broken : Nat := "x"\n'})
    git(project, "update-ref", "refs/remotes/origin/main", "HEAD")
    put(project, {"Demo/Base.lean": "\n\n" + old + "\ndef third : Nat := 3\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "Not compared" not in output
    put(project, {"Demo/Base.lean": old + "\ndef other (k l : Nat) : Nat := k\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert "`l` is not explicitly referenced" in output
    assert "`m`" not in output


def test_gate_judges_the_index_when_the_worktree_differs(project: Path) -> None:
    put(project, {"Demo/Base.lean": 'def base (n : Nat) : Nat := "x"\n'})
    (project / "Demo/Base.lean").write_text(PROJECT["Demo/Base.lean"])
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    put(project, {"Demo/Base.lean": "def base (n : Nat) : Nat := Nat.succ n\n", "Demo/User.lean": "import Demo.Local\n"})
    (project / "Demo/Local.lean").write_text("def here : Nat := 1\n")
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert "bad import 'Demo.Local'" in output
    assert "Demo/Base.lean" not in output
    assert gate(project, ["lake", "build", "--no-build", "+Demo.Far"])[0] == 3
    assert not list((project / ".git/ai-review-ci").glob("lean-*"))


def test_snapshot_leaves_the_build_of_the_worktree_valid(project: Path) -> None:
    put(project, {"Demo/Base.lean": "def base (n : Nat) : Nat := n + 1\n\ndef first (n m : Nat) : Nat := n\n"})
    git(project, "restore", "--worktree", "--source=HEAD", "Demo/Base.lean")
    assert gate(project, LOCAL_COMMIT)[0] == 1
    assert gate(project, ["lake", "build", "--no-build"])[0] == 0


def test_fresh_checkout_builds_what_the_change_needs(project: Path) -> None:
    shutil.rmtree(project / ".lake")
    put(project, {"Demo/Near.lean": 'import Demo.Base\n\ndef near : Nat := base "x"\n'})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert "Demo/Near.lean:3: error" in output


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


def test_failing_lean_test_is_a_reproduction(project: Path) -> None:
    put(project, {"tests/Proof.lean": "import Demo\n\nexample : near = 4 := rfl\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "tests/Proof.lean:3: error" in output
    assert "reproduction" in output


def test_configuration_change_builds_the_default_targets(project: Path) -> None:
    put(project, {"lakefile.toml": PROJECT["lakefile.toml"] + "[leanOptions]\nautoImplicit = false\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "default targets" in output
    put(project, {"lakefile.toml": "name = \n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output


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


def test_package_in_a_subdirectory(tmp_path: Path) -> None:
    require_command("lake")
    published(tmp_path, {f"worker/{name}": content for name, content in PROJECT.items()})
    put(tmp_path, {"worker/Demo/Base.lean": "def base (n : String) : String := n\n"})
    status, output = gate(tmp_path, LOCAL_COMMIT)
    assert status == 1, output
    assert "worker/Demo/Near.lean:3: error" in output


def test_style_finding_is_advice(project: Path) -> None:
    linter = (
        "import Lean\nopen Lean Elab Command\n\n"
        'register_option linter.style.demo : Bool := { defValue := true, descr := "" }\n\n'
        'initialize addLinter { run := fun stx => Linter.logLint linter.style.demo stx "style" }\n'
    )
    commit(project, {"Demo/Style.lean": linter})
    put(project, {"Demo/User.lean": "import Demo.Style\n\ndef user : Nat := 1\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert "advice: Demo/User.lean" in output
    assert status == 0, output


CONSUMER = {
    "consumer/lakefile.toml": 'name = "consumer"\n[[require]]\nname = "demo"\ngit = "https://example.org/demo"\nrev = "main"\n[[lean_lib]]\nname = "Consumer"\n',
    "consumer/Consumer.lean": "import Demo.Base\n\ndef consumer : Nat := base 1\n",
}


def consumer_manifest(entry: dict[str, object]) -> str:
    common = {"scope": "", "name": "demo", "manifestFile": "lake-manifest.json", "inherited": False, "configFile": "lakefile.toml"}
    return json.dumps({"version": "1.1.0", "packagesDir": ".lake/packages", "packages": [{**common, **entry}], "name": "consumer", "lakeDir": ".lake"})


LOCKED = {"type": "git", "url": "https://example.org/demo", "rev": "0123456789abcdef0123456789abcdef01234567", "subDir": None, "inputRev": "main"}


def published_change(project: Path, files: dict[str, str]) -> None:
    commit(project, files)
    git(project, "update-ref", "refs/remotes/origin/main", "HEAD")


def test_nested_consumer_is_named(project: Path) -> None:
    published_change(project, {**CONSUMER, "consumer/lake-manifest.json": consumer_manifest(LOCKED)})
    commit(project, {"Demo/Base.lean": "def base (n : Nat) : Nat := Nat.succ n\n"})
    status, output = gate(project, LOCAL_PUSH)
    print(output)
    assert "Not checked (consumer takes demo from git at 0123456789ab): consumer/Consumer.lean" in output
    assert "Lake compiled 1 changed and 3 importing file(s)" in output
    assert status == 0, output
    commit(project, {"Demo/Near.lean": 'import Demo.Base\n\ndef near : Nat := base "x"\n'})
    status, output = gate(project, LOCAL_PUSH)
    assert "Demo/Near.lean:3: error" in output
    assert status == 1, output


def test_consumer_by_path_is_checked(project: Path) -> None:
    lakefile = 'name = "consumer"\n[[require]]\nname = "demo"\npath = ".."\n[[lean_lib]]\nname = "Consumer"\n'
    entry = {"type": "path", "dir": ".."}
    published_change(project, {**CONSUMER, "consumer/lakefile.toml": lakefile, "consumer/lake-manifest.json": consumer_manifest(entry)})
    put(project, {"Demo/Base.lean": "def base (n : Nat) : Bool := n == 1\n", "Demo/Near.lean": "import Demo.Base\n\ndef near : Nat := if base 2 then 0 else 3\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert "consumer/Consumer.lean:3: error" in output
    assert "Not checked" not in output
    assert status == 1, output


def test_change_in_the_consumer_needs_its_dependencies(project: Path) -> None:
    published_change(project, {**CONSUMER, "consumer/lake-manifest.json": consumer_manifest(LOCKED)})
    put(project, {"consumer/Consumer.lean": "import Demo.Base\n\ndef consumer : Nat := base 2\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert "ERROR: check unavailable" in output
    assert "_lean-build" in output
    assert status == 1, output


def test_unrelated_package_without_a_manifest_is_named(project: Path) -> None:
    files = {**CONSUMER, "consumer/lakefile.toml": 'name = "consumer"\n[[lean_lib]]\nname = "Consumer"\n'}
    published_change(project, files)
    before = sorted(path.relative_to(project) for path in (project / "consumer").rglob("*"))
    commit(project, {"Demo/Base.lean": "def base (n : Nat) : Nat := Nat.succ n\n"})
    status, output = gate(project, LOCAL_PUSH)
    assert "Not checked (consumer does not depend on the package of the changed module): consumer/Consumer.lean" in output
    assert status == 0, output
    assert sorted(path.relative_to(project) for path in (project / "consumer").rglob("*")) == before


def test_importer_in_an_excluded_directory_is_counted(project: Path) -> None:
    published_change(project, {"archives/Old.lean": 'import Demo.Base\n\ndef old : Nat := base "x"\n'})
    put(project, {"Demo/Base.lean": "def base (n : Nat) : Nat := Nat.succ n\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert "Not checked (excluded directory archives): 1 importing file(s)" in output
    assert "archives/Old.lean:3" not in output
    assert status == 0, output


def test_configuration_in_an_excluded_directory_changes_nothing(project: Path) -> None:
    old = "def base (n : Nat) : Nat := n + 1\n\ndef first (n m : Nat) : Nat := n\n"
    published_change(project, {"Demo/Base.lean": old})
    put(project, {"Demo/Base.lean": old + "\ndef third : Nat := 3\n", "tests/fixtures/other/lakefile.toml": 'name = "other"\n'})
    status, output = gate(project, LOCAL_COMMIT)
    assert "Not compared" not in output
    assert "default targets" not in output
    assert status == 0, output


def test_package_moved_to_an_excluded_directory_builds_nothing(project: Path) -> None:
    published_change(project, {**CONSUMER, "consumer/lake-manifest.json": consumer_manifest(LOCKED)})
    (project / "archives").mkdir()
    git(project, "mv", "consumer", "archives/consumer")
    status, output = gate(project, LOCAL_COMMIT)
    assert "default targets" not in output
    assert status == 0, output


def test_files_outside_the_library_cost_one_call_each_message(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = shutil.which("lake")
    assert real is not None
    calls = tmp_path / "calls"
    wrapper = tmp_path / "bin/lake"
    wrapper.parent.mkdir()
    wrapper.write_text(f'#!/bin/sh\necho "$*" >> {calls}\nexec {real} "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{wrapper.parent}:{os.environ['PATH']}")
    outside = {"Report.lean": "def r : Nat := 1\n", "scripts/A.lean": "def a : Nat := 1\n", "scripts/B.lean": "def b : Nat := 1\n", "tests/deep/C.lean": "def c : Nat := 1\n"}
    put(project, {**outside, "Demo/Base.lean": "def base (n : Nat) : Nat := Nat.succ n\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    commands = [line.split()[0] for line in calls.read_text().splitlines()]
    assert commands == ["build"] * 4 + ["lean"] * 4, calls.read_text()
    put(project, {name: 'def wrong : Nat := "x"\n' for name in outside})
    status, output = gate(project, LOCAL_COMMIT)
    for name in outside:
        assert f"{name}:1: error" in output
    assert status == 1, output


def test_a_measurement_in_pieces_numbers_its_runs(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> None:
    (project / ".lake/packages/mathlib").mkdir(parents=True)
    record = tmp_path / "tier-timing.tsv"
    monkeypatch.setattr(measure, "RECORD", record)
    monkeypatch.setattr(sys, "argv", ["measure_lean_tiers.py", str(project), "--runs", "1", "--first-run", "2"])
    assert measure.main() == 0
    rows = [line.split("\t") for line in record.read_text().splitlines()[1:]]
    assert [(row[1], row[3], row[4], row[6]) for row in rows] == [("repo", "commit", "2", "result"), ("repo", "push", "2", "result")]
    assert "\n1 run: commit tier median " in "\n" + capfd.readouterr().out
    assert "timingProbe" not in (project / "Demo/Base.lean").read_text()
