# Implementation Plan: QC gate remediation

**Branch**: no feature branch; native workflow on main | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)
**Input**: Owner assignment for `dzackgarza/ai-review-ci` issues #565, #566, #567 and #570.

## Summary

Deliver canonical remediation artifacts for four central QC work items. The
plan orders six units across bounded implementation areas for #570, #566 and
#565, and records #567's already-published native uv resolution as existing
behavior with external acceptance retained by its active owner. The shared push gate gains a
bounded post-syntax retention step; doctor derives recipe semantics from Just's
compiled JSON output while preserving root locations and reporting an explicit
provenance gap for imported recipes; the large
downstream gate test suite is collapsed into a real-repository fixture boundary
with at most 10% of the baseline test definitions retained and the deleted
fixture/policy-check census recorded. No consumer recipe rename, dependency
install, or broad build is required.

## Technical Context

**Language/Version**: Python 3.14 for repository Python tooling; Just 1.59.0 is
the CI-pinned recipe engine; uv manages the project environment.

**Primary Dependencies**: Python standard library, Git, Just, uv, and pytest
already used by the repository. No new runtime dependency is planned.

**Storage**: Filesystem and Git repositories, including throwaway fixture
checkouts under temporary directories. No database or external service is added.

**Testing**: Focused pytest files through the existing `just test-file FILE`
recipe; real throwaway Git repositories for downstream gate boundaries; existing
locked-workspace regression for #567. Full suites remain CI work.

**Target Platform**: Linux developer hosts and GitHub Actions CI.

**Project Type**: Central QC CLI and shared Justfile tooling repository.

**Performance Goals**: Not stated by the request. Existing focused test behavior
and 60-second local runner bounds remain unchanged.

**Constraints**: Push/commit gates must not install dependencies or run suites;
retention must not change tracked files, index entries or refs; Just inspection
must not execute target recipe bodies; existing explicit-attribute and
caller-root policies remain binding; no broad local test campaign or heavy
container build is part of this planning/feedback loop.

**Scale/Scope**: Three named test files at baseline (208 test functions, 7,119
lines), one doctor parser boundary, one shared local-check push implementation,
and four issues.

## Constitution Check

- R1 (development default): implementation units deliver requested capability
  and focused proof; no unsolicited stabilization cleanup.
- R2 (central QC, caller-root delegation): retention runs centrally from the
  shared local-check push implementation in the caller root, covering both
  central and installed delegation; no consumer recipe rename or simultaneous
  roll-out is introduced.
- R3 (no consumer silence): no new config, whitelist, exception, or downstream
  opt-out is introduced.
- R4 (strictify vs relax): no policy is relaxed; explicit `[doc]`/`[private]`
  and caller-root behavior are preserved or strictified.
- R5 (gate tiers): commit/push remain syntax checks; retention runs only after
  successful push syntax validation and installs nothing.
- R6 (fixture callers): every behavior test drives a real temporary caller
  repository through the real central hook/recipe/doctor boundary.
- R7 (triage ownership): not applicable to new policy suppression; no new
  suppression surface.
- R8/R9 (established tools): Git's own classification, Just's compiled dump and
  uv's native resolver are used; no second grammar/resolver/cleanup language is
  added.

No constitution violation requires justification.

## Project Structure

### Documentation (this feature)

```text
specs/004-qc-gate-remediation/
├── spec.md
├── plan.md
├── research.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md
```

The existing `specs/002-qc-contract/spec.md` open-decisions entry gains the
cross-reference to this feature and records #567's implementation status without
changing its open external acceptance.

### Source paths

```text
src/ai_review_ci/artifact_retention.py   # new bounded shared cleanup module (#570)
src/ai_review_ci/local_check.py          # run retention from shared push check (#570)
src/ai_review_ci/doctor.py             # Just JSON semantics + imported provenance gap (#566)
tests/test_doctor.py                   # downstream doctor fixture cases (#566)
tests/test_artifact_retention.py       # real fixture consumer retention tests (#570)
tests/qc_downstream_fixture.py         # reusable throwaway repo gate fixture and shared helper exports (#565)
tests/test_justfiles.py                # collapsed recipe boundary cases (#565)
tests/test_hooks.py                    # collapsed hook boundary cases (#565)
tests/test_sage_local_check.py         # collapsed Sage gate cases (#565)
tests/test_qc_native_dependencies.py,
tests/test_python_gate_history.py,
tests/test_knip_static_site_islands.py,
tests/test_slop_torture.py             # consumers of shared test_justfiles helpers (#565)
tests/test_hook_prepared_runtime.py,
tests/test_staged_language_comments.py,
tests/test_lfs_hooks.py,
tests/test_specify_bootstrap_comments.py,
tests/test_red_commit.py,
tests/test_hook_timing.py              # consumers of shared test_hooks helpers (#565)
README.md                              # finite retention contract (#570)
```

**Structure Decision**: Keep behavior in the existing central doctor, shared
local-check and test boundaries. Add only one new retention module and one
shared test fixture module. #567 needs no source edit; its published behavior in
`justfiles/python.just`, `justfiles/sage.just`,
`tool-artifacts/scripts/qc-python-environment.sh`,
`tool-artifacts/scripts/python_qc_metadata.py` and
`tests/test_qc_native_dependencies.py` remains the reference.

## Phases

### Phase 0 - Research complete

`research.md` records decisions for retention scope and age, Just JSON
semantics versus provenance, the baseline census and failure-class matrix, and
#567 ownership. No unresolved clarification remains.

### Phase 1 - Design and contracts

This is internal tooling with no external API contract. The spec defines the
operator-visible behavior and the existing CLI/doctor outputs remain the
contracts. Validation scenarios are in `quickstart.md`.

## Proposed Implementation Units

Ordered by first ready unit; task IDs are materialized in `tasks.md`.

### Unit 1: T001 - Bounded push retention (#570)

- **Paths**: `src/ai_review_ci/artifact_retention.py`,
  `src/ai_review_ci/local_check.py`, `tests/test_artifact_retention.py`,
  `README.md`, `specs/004-qc-gate-remediation/tasks.md`.
- **Change**: Add the central cleanup module and call it from the shared
  `local_check` push implementation after syntax succeeds, covering both the
  central `_local-check` recipe and direct `ai-review-ci local-check --scope
  push`. Require caller origin identity to match the exact registered origins
  (`dzackgarza/zettlr-pandoc` -> `release/`,
  `dzackgarza/visual-tikz-editor` -> `test-results/`,
  `dzackgarza/math-flashcards` -> `desktop/test-artifacts/` and XDG
  `$XDG_DATA_HOME/math-flashcards/releases/release-*` with active pointer
  `active`); apply Git tracked/ignored checks only to repo-relative candidates
  and owned-shape/active-pointer/live-process/seven-day checks to XDG installed
  releases; protect active/running/recent/tracked/unignored paths, symlink
  escapes, nested Git and invalid/missing active pointers; print removals and
  failures; change no tracked file/index/ref; document the finite seven-day
  contract.
- **Acceptance**: `just test-file tests/test_artifact_retention.py` passes with
  real temporary consumers through both entry points: exact registered entries
  asserted, stale repo-relative output and an obsolete inactive XDG release
  (>7 days, valid active pointer, no live process) removed and reported;
  recent/active/running/tracked/unignored/symlink/nested-Git/invalid-pointer
  and foreign unregistered origins untouched; removed/failure output asserted;
  tracked/index/refs unchanged; failed syntax skips cleanup; repeated push
  idempotent; README contract matches.
- **Execution order**: No prerequisites; independent of other units.

### Unit 2: T002 - Just JSON semantics for doctor policy (#566)

- **Paths**: `src/ai_review_ci/doctor.py`, `tests/test_doctor.py`,
  `specs/004-qc-gate-remediation/tasks.md`.
- **Change**: Replace policy decisions based on handwritten recipe/attribute
  scanning with Just's compiled JSON representation (`attributes`, `first`,
  aliases/imports) while retaining the explicit-attribute predicates and the
  downstream doctor output contract. Keep useful locations during this unit.
- **Acceptance**: `just test-file tests/test_doctor.py` passes the fixture cases
  for comment-only, underscore-only, combined attributes, aliases and selected
  default with no arbitrary recipe execution.
- **Execution order**: No prerequisites; uses and preserves the existing root
  location contract while T003 adds honest imported-recipe gap behavior.

### Unit 3: T003 - Imported-recipe diagnostics and recorded Just provenance gap (#566)

- **Paths**: `src/ai_review_ci/doctor.py`, `tests/test_doctor.py`,
  `specs/004-qc-gate-remediation/tasks.md`.
- **Change**: With pinned Just 1.59.0 (the latest release) exposing no recipe
  source tokens or import offsets, keep the existing root-recipe file/line
  contract and report imported-recipe policy violations from Just's compiled
  semantic model with an explicit provenance capability gap instead of a
  fabricated root-file location. Record the upstream native provenance route as
  remaining debt; do not add another Just grammar or change the Just pin.
- **Acceptance**: `just test-file tests/test_doctor.py` passes an imported
  recipe violation case that reports the violation without a fabricated
  root-file location and records the provenance gap, while root recipe location
  evidence and existing tests remain intact.
- **Execution order**: Requires T002 because both edit doctor diagnostics and
  test fixtures; T002 is already ready. No external provenance provider is
  required for this unit; the unsupported replacement promise is removed.

### Unit 4: T004 - Shared downstream gate fixture and recipe test reduction (#565)

- **Paths**: `tests/qc_downstream_fixture.py`, `tests/test_justfiles.py`,
  `tests/test_qc_native_dependencies.py`, `tests/test_python_gate_history.py`,
  `tests/test_knip_static_site_islands.py`, `tests/test_slop_torture.py`,
  `specs/004-qc-gate-remediation/research.md`,
  `specs/004-qc-gate-remediation/tasks.md`.
- **Change**: Add one reusable throwaway-Git-repository fixture family, move
  shared helper exports (`ROOT`, `run_just`, `init_git_repo`, `run_git`,
  `commit_without_hooks` or stable re-exports) to the fixture module, update the
  four consumer test modules that import them, and collapse
  `tests/test_justfiles.py` to the parameterized downstream gate matrix covering
  baseline rows R01-R24. Delete superseded bespoke fixture code and policy
  checks; update the `research.md` test-reduction census with before/after
  counts.
- **Acceptance**: `just test-file tests/test_justfiles.py` and
  `just test-file tests/test_qc_native_dependencies.py` pass, the four affected
  consumer modules import/collect without error, every `test_justfiles.py`
  baseline test function and every distinct failure class row R01-R24 has a
  named retained witness assertion in `research.md` (no generic row-only
  substitute), and the census is updated.
- **Execution order**: No prerequisites; provides the fixture module used by
  T005 and T006.

### Unit 5: T005 - Collapse hook gate tests onto the real repository fixture (#565)

- **Paths**: `tests/qc_downstream_fixture.py`, `tests/test_hooks.py`,
  `tests/test_hook_prepared_runtime.py`,
  `tests/test_staged_language_comments.py`, `tests/test_lfs_hooks.py`,
  `tests/test_specify_bootstrap_comments.py`, `tests/test_red_commit.py`,
  `tests/test_hook_timing.py`, `specs/004-qc-gate-remediation/research.md`,
  `specs/004-qc-gate-remediation/tasks.md`.
- **Change**: Collapse hook eligibility, staged/push content, root/fork/wiki and
  open-run cases onto the shared throwaway repository fixture, retaining every
  distinct hook failure class H01-H24. Move shared helper exports
  (`write_open_run`, `git_test_env`, `path_with_only`, `delegating_justfile`,
  `hook_source_repo` or stable re-exports) to the fixture module and update
  affected consumer test modules; update the census.
- **Acceptance**: `just test-file tests/test_hooks.py` passes, the affected
  consumer modules import/collect without error, every hook baseline test
  function and distinct row H01-H24 has a named retained witness assertion in
  `research.md`, and the census is updated.
- **Execution order**: Requires T004 for the shared fixture module.

### Unit 6: T006 - Collapse Sage gate tests and verify final census (#565)

- **Paths**: `tests/qc_downstream_fixture.py`, `tests/test_sage_local_check.py`,
  `tests/test_justfiles.py`, `tests/test_hooks.py`,
  `specs/004-qc-gate-remediation/research.md`,
  `specs/004-qc-gate-remediation/tasks.md`.
- **Change**: Collapse Sage syntax/gate cases onto the real repository fixture
  while preserving missing-runtime versus invalid-source and no-execution
  semantics and all `sage_boundary` markers/selection. Verify and record that the
  three test files contain at most 20 top-level test functions, adjust the three
  reduced test files if necessary to reach that ceiling, update the census, and
  preserve every baseline row R01-R24/H01-H24/S01-S12 mapping with named witness
  assertions. The hosted prepared owner `ci.yml` job `sage-syntax-boundary`
  (container `ghcr.io/dzackgarza/sage:develop`, `setup-infra`, coverage installed
  in the Sage interpreter, `pytest -m sage_boundary`) owns the marked boundary
  selection; no local Sage preparation recipe is added.
- **Acceptance**: `just test-file tests/test_sage_local_check.py` (unmarked
  local cases), `just test-file tests/test_justfiles.py`, and
  `just test-file tests/test_hooks.py` (rerun when changed) pass; markers stay
  preserved and the existing hosted `ci.yml` `sage-syntax-boundary` job passes
  for the marked `-m sage_boundary` selection with its documented container and
  coverage setup; the final census over the three reduced test files and fixture
  module verifies at most 20 maintained top-level test functions, records the
  before/after categories in `research.md`, and names a retained witness for
  every baseline function and distinct class/row.
- **Execution order**: Requires T004 and T005; T005 is independent but listed earlier. Sage boundary execution uses the existing hosted prepared CI owner, not a local unprepared focused run.
- **Existing #567**: no implementation unit is added. The existing focused
  regression remains the acceptance reference and external acceptance stays
  with run `409ac9e8`.

## Complexity Tracking

No constitution violations. The only new support code is the single retention
module and the shared test fixture module; no new workflow gate or
configuration surface is added.
