"""The local gates follow a change through the Lake packages, consumers and excluded directories of a repository."""

import json
import os
import shutil
from pathlib import Path

import pytest

from tests.conftest import LEAN_PROJECT as PROJECT
from tests.test_development_tiers import LOCAL_COMMIT, LOCAL_PUSH, git
from tests.test_local_feedback import commit, gate, published, put
from tests.test_timing_history import require_command

pytestmark = pytest.mark.lean_boundary


def test_configuration_change_builds_the_default_targets(project: Path) -> None:
    put(project, {"lakefile.toml": PROJECT["lakefile.toml"] + "[leanOptions]\nautoImplicit = false\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "default targets" in output
    put(project, {"lakefile.toml": "name = \n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output


def test_package_in_a_subdirectory(tmp_path: Path) -> None:
    require_command("lake")
    published(tmp_path, {f"worker/{name}": content for name, content in PROJECT.items()})
    put(tmp_path, {"worker/Demo/Base.lean": "def base (n : String) : String := n\n"})
    status, output = gate(tmp_path, LOCAL_COMMIT)
    assert status == 1, output
    assert "worker/Demo/Near.lean:3: error" in output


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
