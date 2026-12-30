# QC gate remediation [dzackgarza/ai-review-ci#565](https://github.com/dzackgarza/ai-review-ci/issues/565)
<!-- GENERATED FROM plan.json — DO NOT EDIT -->

- **Feature:** `006-qc-gate-remediation`
- **Workflow:** `owner-sdd`

<!-- itree-task-document:v1:start -->
## Milestone v1.0: Generated outputs stop accumulating (#570)
Deliverable: A push from a registered repository removes its generated release and test outputs that are older than seven days and nothing else.
Inspect: specs/006-qc-gate-remediation/quickstart.md
Acceptance: just test-file tests/test_artifact_retention.py

### Unit U01: T001
Paths: src/ai_review_ci/artifact_retention.py, src/ai_review_ci/local_check.py, tests/test_artifact_retention.py, README.md, specs/006-qc-gate-remediation/tasks.md
Budget: 3h
Agent: standard
- [ ] T001 id = "T001"
    order = 0
    prerequisites = []
    requirements = ["FR-001", "FR-002", "FR-003", "FR-004"]
    evidence = {"pending": "focused retention fixture through both push entry points and README contract check"}
    goals = []
    description = "Implement bounded push-time retention (#570): add src/ai_review_ci/artifact_retention.py with the exact centrally registered roots dzackgarza/zettlr-pandoc:release/, dzackgarza/visual-tikz-editor:test-results/, dzackgarza/math-flashcards:desktop/test-artifacts/ and XDG $XDG_DATA_HOME/math-flashcards/releases/release-* with active pointer $XDG_DATA_HOME/math-flashcards/active and owned release shape (bin/desktop, launch, dispatch, environment/, lib/); require caller origin identity to match an exact registered origin; apply Git ignored/untracked checks only to repo-relative candidates and owned-shape/active-pointer/live-process/seven-day checks to XDG releases; protect active/running/recent/tracked/unignored content, symlink escapes, nested Git and invalid/missing active pointers; invoke cleanup from the shared local_check push implementation after syntax succeeds so both central _local-check and direct ai-review-ci local-check --scope push run it; add real throwaway consumer fixture tests in tests/test_artifact_retention.py and document the finite seven-day contract in README.md."
    acceptance = "just test-file tests/test_artifact_retention.py passes against real temporary consumers through both the shared push recipe and direct local-check: exact registered origin/root entries are asserted; stale repo-relative output and an obsolete inactive XDG release (>7 days, valid active pointer, owned shape, no live process) are removed and reported in stdout/stderr; recent/active/running/tracked/unignored/symlink/nested-Git/invalid-pointer content survives; foreign unregistered origins and XDG release protection are untouched; tracked files/index/refs stay unchanged; syntax failure skips cleanup; repeated push is idempotent; and README.md states the same finite contract."

## Milestone v1.1: Doctor reads recipes from Just (#566)
Deliverable: Doctor takes recipes, attributes, aliases and the default from the compiled model of Just; its own recipe parser is gone.
Inspect: specs/006-qc-gate-remediation/quickstart.md
Acceptance: just test-file tests/test_doctor.py

### Unit U02: T002
Paths: src/ai_review_ci/doctor.py, tests/test_doctor.py, specs/006-qc-gate-remediation/tasks.md
Budget: 3h
Agent: standard
- [ ] T002 id = "T002"
    order = 1
    prerequisites = []
    requirements = ["FR-005", "FR-006"]
    evidence = {"pending": "focused doctor fixture cases on Just parsed semantics"}
    goals = []
    description = "Replace doctor policy decisions (#566) in src/ai_review_ci/doctor.py with Just's compiled --dump --dump-format json model: use explicit recipes.<name>.attributes entries for [doc(\"...\")] and [private], use first/aliases/imports for default selection, retain downstream doctor contract checks and existing root-location evidence, and add real fixture cases in tests/test_doctor.py for comment-only, underscore-only, combined attributes, aliases and selected default without executing recipe bodies."
    acceptance = "just test-file tests/test_doctor.py passes the explicit-attribute and default-selection fixture cases at the real doctor/check-justfile boundary with no recipe body execution."

### Unit U03: T003
Paths: src/ai_review_ci/doctor.py, tests/test_doctor.py, specs/006-qc-gate-remediation/tasks.md
Budget: 1h
Agent: standard
- [ ] T003 id = "T003"
    order = 2
    prerequisites = ["T002"]
    requirements = ["FR-007"]
    evidence = {"pending": "focused imported-recipe provenance-gap doctor case"}
    goals = []
    description = "Keep the pinned Just 1.59.0 file/line contract for #566 while reporting imported-recipe policy violations from Just's compiled semantic model without fabricating a root-file location: add a real fixture imported-violation case in tests/test_doctor.py that reports the violation and explicit provenance capability gap, preserve existing root recipe locations, record the unsupported upstream native provenance route as remaining debt, and do not add another Just grammar or change the Just pin."
    acceptance = "just test-file tests/test_doctor.py passes an imported recipe violation case reporting the violation without a fabricated root-file location and recording the provenance gap, while root recipe location evidence and existing tests remain intact."

## Milestone v1.2: Downstream gate tests at 10 percent (#565)
Deliverable: At most 20 test functions cover each failure class of the three downstream gate test files.
Inspect: specs/006-qc-gate-remediation/quickstart.md
Acceptance: just test-file tests/test_justfiles.py; just test-file tests/test_hooks.py; just test-file tests/test_sage_local_check.py

### Unit U04: T004
Paths: tests/qc_downstream_fixture.py, tests/test_justfiles.py, tests/test_qc_native_dependencies.py, tests/test_python_gate_history.py, tests/test_knip_static_site_islands.py, tests/test_slop_torture.py, specs/006-qc-gate-remediation/research.md, specs/006-qc-gate-remediation/tasks.md
Budget: 4h
Agent: standard
- [ ] T004 id = "T004"
    order = 3
    prerequisites = []
    requirements = ["FR-008", "FR-009", "FR-010"]
    evidence = {"pending": "focused recipe gate matrix, named baseline witness census, consumer import collection, and deletion census"}
    goals = []
    description = "Add tests/qc_downstream_fixture.py for real throwaway Git repositories with installed scaffolds/hooks/recipes, move or stably re-export shared helpers ROOT/run_just/init_git_repo/run_git/commit_without_hooks, update the four consumer test modules, collapse tests/test_justfiles.py (#565) onto the parameterized downstream gate matrix covering every baseline test function and distinct failure class rows R01-R24, update the research.md Test reduction census (definitions, fixture code/lines, custom policy checks with before/after counts), and delete superseded bespoke fixtures and custom policy checks."
    acceptance = "just test-file tests/test_justfiles.py and just test-file tests/test_qc_native_dependencies.py pass, the four affected consumer modules import/collect without error, every test_justfiles.py baseline test function and every distinct failure class R01-R24 has a named retained witness assertion in research.md, and the census is updated with before/after categories."

### Unit U05: T005
Paths: tests/qc_downstream_fixture.py, tests/test_hooks.py, tests/test_hook_prepared_runtime.py, tests/test_staged_language_comments.py, tests/test_lfs_hooks.py, tests/test_specify_bootstrap_comments.py, tests/test_red_commit.py, tests/test_hook_timing.py, specs/006-qc-gate-remediation/research.md, specs/006-qc-gate-remediation/tasks.md
Budget: 4h
Agent: standard
- [ ] T005 id = "T005"
    order = 4
    prerequisites = ["T004"]
    requirements = ["FR-008", "FR-009", "FR-010"]
    evidence = {"pending": "focused real hook boundary matrix, named baseline witness census, consumer import collection, and deletion census"}
    goals = []
    description = "Collapse tests/test_hooks.py (#565) onto tests/qc_downstream_fixture.py, retaining real installed-hook eligibility, staged/push Git content, caller-root, fork/wiki, open-run and LFS/failure-propagation witnesses H01-H24 with named witness assertions; move or stably re-export write_open_run/git_test_env/path_with_only/delegating_justfile/hook_source_repo, update affected consumer test modules, and update the research.md Test reduction census."
    acceptance = "just test-file tests/test_hooks.py passes, the affected consumer modules import/collect without error, every hook baseline test function and distinct failure class H01-H24 has a named retained witness assertion in research.md, and the census is updated with before/after categories."

### Unit U06: T006
Paths: tests/qc_downstream_fixture.py, tests/test_sage_local_check.py, tests/test_justfiles.py, tests/test_hooks.py, specs/006-qc-gate-remediation/research.md, specs/006-qc-gate-remediation/tasks.md
Budget: 3h
Agent: standard
- [ ] T006 id = "T006"
    order = 5
    prerequisites = ["T004", "T005"]
    requirements = ["FR-008", "FR-009", "FR-010"]
    evidence = {"pending": "focused Sage gate matrix, hosted sage_boundary acceptance, final named-witness census"}
    goals = []
    description = "Collapse tests/test_sage_local_check.py (#565) onto tests/qc_downstream_fixture.py preserving syntax gate, missing-runtime environment failure, non-execution, Sage typing/coverage cases S01-S12 and all sage_boundary markers; adjust the three reduced test files if needed to reach the ceiling, remove remaining bespoke downstream gate test/fixture/policy code, update the research.md Test reduction census with before/after counts and named witness assertions for every baseline function/class row R01-R24/H01-H24/S01-S12, and verify at most 20 top-level test functions across the three files."
    acceptance = "just test-file tests/test_sage_local_check.py (unmarked local cases), just test-file tests/test_justfiles.py, and just test-file tests/test_hooks.py (rerun when changed) pass; markers remain preserved and the existing hosted ci.yml sage-syntax-boundary job (container ghcr.io/dzackgarza/sage:develop, just -f ci/runner.just setup-infra, coverage installed in the Sage interpreter, pytest -m sage_boundary) passes for the marked selection; the final AST census over tests/test_justfiles.py, tests/test_hooks.py, tests/test_sage_local_check.py and tests/qc_downstream_fixture.py reports at most 20 top-level test functions across the three test files, the research.md census records before/after definitions/fixture-code/custom-policy-check categories, and every baseline test function and distinct class/row has a named retained witness assertion."

<!-- itree-task-document:v1:end -->
