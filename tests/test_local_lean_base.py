"""The local gates compare the findings of a change with those of its base."""

import shutil
from pathlib import Path

import pytest

from tests.conftest import LEAN_PROJECT as PROJECT
from tests.test_development_tiers import LOCAL_COMMIT, git
from tests.test_local_feedback import commit, gate, put

pytestmark = pytest.mark.lean_boundary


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


def test_repair_of_an_old_error_does_not_answer_for_the_warnings_behind_it(project: Path) -> None:
    near = "import Demo.Base\n\ndef near : Nat := base 2\n\ndef first (n m : Nat) : Nat := n\n"
    commit(project, {"Demo/Base.lean": 'def base (n : Nat) : Nat := "x"\n', "Demo/Near.lean": near})
    git(project, "update-ref", "refs/remotes/origin/main", "HEAD")
    repair = PROJECT["Demo/Base.lean"]
    put(project, {"Demo/Base.lean": repair})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "Not counted: 1 warning(s) on unchanged lines of files that did not compile at the base: Demo/Near.lean" in output
    put(project, {"Demo/Base.lean": repair + "\ndef other (k l : Nat) : Nat := k\n"})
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


def test_failing_lean_test_is_a_reproduction(project: Path) -> None:
    put(project, {"tests/Proof.lean": "import Demo\n\nexample : near = 4 := rfl\n"})
    status, output = gate(project, LOCAL_COMMIT)
    assert status == 0, output
    assert "tests/Proof.lean:3: error" in output
    assert "reproduction" in output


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
