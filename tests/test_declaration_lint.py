"""The local Lean tiers run the linters of Batteries for finished declarations on the changed modules."""

import os
from pathlib import Path

import pytest

from ai_review_ci.local_feedback import Finding
from ai_review_ci.local_lean import Unavailable, declarations_source, pinned_toolchain, read_declarations
from tests.test_development_tiers import LOCAL_COMMIT, LOCAL_PUSH, git
from tests.test_local_feedback import commit, gate, published, put

FIXTURE = Path(__file__).parent / "fixtures" / "mathlib-project"
LINTERS = "simpNF simpComm checkType synTaut unusedHavesSuffices impossibleInstance nonClassInstance"
SIMP_HEADING = (
    "/- The `simpNF` linter reports:\n"
    "SOME SIMP LEMMAS ARE NOT IN SIMP-NORMAL FORM.\n"
    "Please change the lemma to make sure their left-hand sides are in simp normal form.\n"
    "This linter can be disabled with `@[nolint simpNF]`. -/\n"
)
PROVABLE = (
    "simp can prove this:\n"
    "  by simp only [*, @zero_add]\n"
    "One of the lemmas above could be a duplicate."
)
MODULES = {"Demo.Base": "Demo/Base.lean", "Demo.New": "Demo/New.lean", "Demo.New.X": "Demo/New/X.lean", "Demo.1-cells": "Demo/1-cells.lean"}


def test_the_generated_file_imports_each_module_and_lints_it() -> None:
    assert declarations_source(["Demo/Base.lean", "Demo/1-cells.lean"]) == (
        "import Batteries.Linter\n"
        "import Demo.Base\n"
        "import Demo.«1-cells»\n"
        f"#lint- only {LINTERS} in Demo.Base\n"
        f"#lint- only {LINTERS} in Demo.«1-cells»\n"
    )


def test_each_entry_of_a_report_is_one_finding_of_its_module() -> None:
    output = (
        f"/tmp/declarations-x/declarations.lean:4:0: error: {SIMP_HEADING}"
        "-- Demo.Base\n"
        f"#check zero_add_add /- {PROVABLE} -/\n"
        "\n"
        "/- The `synTaut` linter reports:\n"
        "THE FOLLOWING DECLARATIONS ARE SYNTACTIC TAUTOLOGIES.\n"
        "This linter can be disabled with `@[nolint synTaut]`. -/\n"
        "-- Demo.Base\n"
        "#check same /- LHS equals RHS syntactically -/\n"
        f"/tmp/declarations-x/declarations.lean:5:0: error: {SIMP_HEADING}"
        "-- Demo.«1-cells»\n"
        f"#check Cells.cell_add /- {PROVABLE} -/\n"
    )
    assert read_declarations(1, output, MODULES) == [
        Finding("Demo/Base.lean", 0, "linter.declaration.simpNF", f"zero_add_add: {PROVABLE}"),
        Finding("Demo/Base.lean", 0, "linter.declaration.synTaut", "same: LHS equals RHS syntactically"),
        Finding("Demo/1-cells.lean", 0, "linter.declaration.simpNF", f"Cells.cell_add: {PROVABLE}"),
    ]


def test_a_finding_under_a_module_and_its_submodule_is_given_once() -> None:
    nested = f"-- Demo.New.X\n#check nested /- {PROVABLE} -/\n"
    output = (
        f"declarations.lean:3:0: error: {SIMP_HEADING}-- Demo.New\n#check outer /- {PROVABLE} -/\n\n{nested}"
        f"declarations.lean:4:0: error: {SIMP_HEADING}{nested}"
    )
    findings = read_declarations(1, output, MODULES)
    assert [(item.path, item.message.partition(":")[0]) for item in findings] == [("Demo/New.lean", "outer"), ("Demo/New/X.lean", "nested")]


def test_a_finding_outside_the_changed_modules_is_dropped() -> None:
    output = f"declarations.lean:3:0: error: {SIMP_HEADING}-- Demo.Base.Unchanged\n#check other /- {PROVABLE} -/\n"
    assert read_declarations(1, output, MODULES) == []


def test_a_private_declaration_keeps_its_mark() -> None:
    output = f"declarations.lean:3:0: error: {SIMP_HEADING}-- Demo.Base\n#check hidden✝ /- {PROVABLE} -/\n"
    assert read_declarations(1, output, MODULES) == [Finding("Demo/Base.lean", 0, "linter.declaration.simpNF", f"hidden✝: {PROVABLE}")]


def test_an_output_without_a_report_has_no_finding() -> None:
    assert read_declarations(0, "", MODULES) == []


def test_a_failure_without_a_report_is_unavailable() -> None:
    output = "declarations.lean:2:0: error: object file 'Demo/Base.olean' of module Demo.Base does not exist\n"
    with pytest.raises(Unavailable, match="object file 'Demo/Base.olean'"):
        read_declarations(1, output, MODULES)


UNNORMAL = "@[simp] public theorem zero_add_add (a b : ℕ) : 0 + a + b = a + b := by simp\n"
HEADER = "module\npublic import Mathlib.Algebra.Group.Nat.Defs\n\n"


@pytest.fixture
def mathlib_project(tmp_path: Path) -> Path:
    """A repository with a copy of the fixture project that links its prepared packages."""
    packages = FIXTURE / ".lake" / "packages"
    assert (packages / "mathlib" / ".lake" / "build" / "lib").is_dir(), "prepare the fixture with: just _prepare-mathlib-fixture"
    repo = tmp_path / "repo"
    (repo / ".lake").mkdir(parents=True)
    (repo / ".lake" / "packages").symlink_to(packages.resolve())
    tracked = git(FIXTURE, "ls-files", "-z").stdout.decode().split("\0")
    published(repo, {name: (FIXTURE / name).read_text() for name in tracked if name})
    return repo


def publish(repo: Path, files: dict[str, str]) -> None:
    """Commit a change of the project as the published base."""
    commit(repo, files)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")


@pytest.mark.mathlib_boundary
def test_commit_refuses_a_simp_lemma_that_is_not_in_normal_form(mathlib_project: Path) -> None:
    put(mathlib_project, {"MathlibProbe/New.lean": HEADER + UNNORMAL})
    status, output = gate(mathlib_project, LOCAL_COMMIT)
    print(output)
    assert "MathlibProbe/New.lean:0: linter.declaration.simpNF: zero_add_add: simp can prove this:" in output
    assert status == 1, output
    git(mathlib_project, "commit", "-qm", "a simp lemma that simp proves")
    status, output = gate(mathlib_project, LOCAL_PUSH)
    assert "MathlibProbe/New.lean:0: linter.declaration.simpNF: zero_add_add: simp can prove this:" in output
    assert status == 1, output
    put(mathlib_project, {"MathlibProbe/New.lean": HEADER + UNNORMAL.removeprefix("@[simp] ")})
    status, output = gate(mathlib_project, LOCAL_COMMIT)
    assert "linter.declaration" not in output
    assert "Lean: declaration linters on 1 changed module(s) in " in output
    assert status == 0, output


@pytest.mark.mathlib_boundary
def test_a_finding_that_the_base_has_does_not_block(mathlib_project: Path) -> None:
    publish(mathlib_project, {"MathlibProbe/New.lean": HEADER + UNNORMAL})
    put(mathlib_project, {"MathlibProbe/New.lean": HEADER + UNNORMAL + "\npublic theorem later : (1 : ℕ) + 1 = 2 := rfl\n"})
    status, output = gate(mathlib_project, LOCAL_COMMIT)
    assert "linter.declaration" not in output
    assert "Not compared" not in output
    assert status == 0, output
    second = UNNORMAL.replace("zero_add_add", "zero_add_more")
    put(mathlib_project, {"MathlibProbe/New.lean": HEADER + UNNORMAL + "\n" + second})
    status, output = gate(mathlib_project, LOCAL_COMMIT)
    assert "linter.declaration.simpNF: zero_add_more" in output
    assert "linter.declaration.simpNF: zero_add_add" not in output
    assert status == 1, output


@pytest.mark.mathlib_boundary
def test_an_old_error_in_an_importer_does_not_stop_the_linters(mathlib_project: Path) -> None:
    user = HEADER + "public import MathlibProbe.New\n\npublic def broken : Nat := \"x\"\n"
    publish(mathlib_project, {"MathlibProbe/New.lean": HEADER, "MathlibProbe/User.lean": user})
    put(mathlib_project, {"MathlibProbe/New.lean": HEADER + UNNORMAL})
    status, output = gate(mathlib_project, LOCAL_COMMIT)
    print(output)
    assert "Lean: Lake compiled 1 changed and 1 importing file(s) in " in output
    assert "MathlibProbe/New.lean:0: linter.declaration.simpNF: zero_add_add: simp can prove this:" in output
    assert "MathlibProbe/User.lean" not in output
    assert status == 1, output
    put(mathlib_project, {"MathlibProbe/New.lean": HEADER + 'public def wrong : Nat := "x"\n' + UNNORMAL})
    status, output = gate(mathlib_project, LOCAL_COMMIT)
    assert "declaration linters" not in output
    assert "linter.declaration" not in output
    assert status == 1, output


@pytest.mark.mathlib_boundary
def test_a_budget_that_ends_in_the_declaration_linters_refuses(mathlib_project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    programs = pinned_toolchain(mathlib_project)
    pinned = (mathlib_project / "lean-toolchain").read_text().strip().replace("/", "--").replace(":", "---")
    home = tmp_path / "elan"
    stand_in = home / "toolchains" / pinned / "bin"
    stand_in.mkdir(parents=True)
    restore = f"export ELAN_HOME='{os.environ['ELAN_HOME']}'" if "ELAN_HOME" in os.environ else "unset ELAN_HOME"
    script = f'#!/bin/sh\nif [ "$1" = env ]; then sleep 60; fi\n{restore}\nPATH="{programs}:$PATH" exec "{programs}/lake" "$@"\n'
    (stand_in / "lake").write_text(script)
    (stand_in / "lake").chmod(0o755)
    monkeypatch.setenv("ELAN_HOME", str(home))
    monkeypatch.setenv("AI_REVIEW_CI_LOCAL_BUDGET", "8")
    put(mathlib_project, {"MathlibProbe/New.lean": HEADER + UNNORMAL})
    status, output = gate(mathlib_project, LOCAL_COMMIT)
    print(output)
    assert "Lean: Lake compiled 1 changed and 0 importing file(s) in " in output
    assert "No result: Lean: the time budget ended before the declaration linters finished on 1 changed module(s) (" in output
    assert " s of 8 s)" in output
    assert "1 Lean step(s) without a result refuse the change" in output
    assert status == 1, output
