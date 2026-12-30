"""The local gates compile and lint the Lean part of a change with the real Lake."""

import sys
from pathlib import Path

import pytest

from tests.test_development_tiers import LOCAL_COMMIT, LOCAL_PUSH, git
from tests.test_local_feedback import commit, gate, put
from tests.test_measure_lean_tiers import measure

pytestmark = pytest.mark.lean_boundary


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


def test_the_tests_of_a_push_take_no_time_from_the_lean_check(project: Path) -> None:
    commit(project, {"justfile": "test-file file:\n    @sleep 5\n", "area.py": "VALUE = 1\n"})
    git(project, "update-ref", "refs/remotes/origin/main", "HEAD")
    commit(project, {
        "Demo/Near.lean": "import Demo.Base\n\ndef near : Nat := base 1 + 1\n",
        "area.py": "VALUE = 2\n",
        "tests/test_area.py": "VALUE = 1\n",
        "tests/test_near.py": "VALUE = 3\n",
    })
    status, output = gate(project, ["env", "AI_REVIEW_CI_LOCAL_BUDGET=8", *LOCAL_PUSH])
    assert status == 0, output
    assert "Test passed: tests/test_near.py" in output
    assert "Lean: Lake compiled" in output


def test_removed_module_breaks_its_importer(project: Path) -> None:
    git(project, "mv", "Demo/Base.lean", "Demo/Moved.lean")
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 1, output
    assert "Demo/Near.lean" in output
    assert "bad import 'Demo.Base'" in output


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
