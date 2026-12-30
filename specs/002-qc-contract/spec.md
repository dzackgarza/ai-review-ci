# Feature Specification: Central QC contract (baseline)

**Feature directory**: `specs/002-qc-contract`
**Status**: Baseline specification of existing behavior
**Input**: `README.md` (Install, QC contract, Global Git hooks, Focused development tests, Hook timing, Pytest timing history), `AGENTS.md` (QC Delegation, Hook and CI boundaries, False-Positive Triage), `CONTRIBUTING.md` (authority test, sanctioned exceptions, source file length, in-progress database field defaults), `ARCHITECTURE.md`.

This spec states the behavior that governed repositories rely on, with the test module that proves each story. The README remains the operator reference; this spec cites it rather than copying command forms. `specs/001-commit-run-gate` specifies the Spec Kit run gate in the pre-commit hook.

## User Scenarios & Testing

### User Story 1 — Install a governed repository (Priority: P1)

An owner installs QC into a repository with one of the profiles `python`, `bun`, `bun-playwright`, `bun-python`, `docs-and-configs`, `rust`, `sage`. The installer writes the root justfile delegation block, the development workflow, the ambient workflow (all profiles but `docs-and-configs`) and scanner configuration, and never overwrites a repository-owned file.

**Independent Test**: `tests/test_install.py`, `tests/test_labels.py`.

### User Story 2 — The doctor checks the contract (Priority: P1)

`ai-review-ci doctor --target .` checks the declared profile and release reference, the development workflow and delegation, each reusable-workflow caller's `with:` keys against the callee's `workflow_call.inputs`, a Sage repository's acceptance workflow, and rejects tracked consumer suppression files (except frozen `archives/provenance/`). An unresolvable contract is an error.

**Independent Test**: `tests/test_doctor.py`.

### User Story 3 — Local gates delegate and check only their scope (Priority: P1)

A consumer's `test-commit`/`test-push` run `ai-review-ci local-check --scope staged|push` or the central `_local-check`, from the caller root (`-d .`), and check only the staged index or the outgoing commits: syntax, then the defects that the change introduces, and at push the tests of the change, within the time budget of constitution R5. Changed `.sage` blobs are preparsed and syntax-compiled, never executed; a Sage launcher failure is a runtime diagnostic, not a syntax error. Changed Lean files are compiled and linted by Lake together with their direct importers at commit and all their importers at push; unprepared Lake dependencies are a runtime diagnostic, not a source defect.

**Independent Test**: `tests/test_hooks.py`, `tests/test_gates.py`, `tests/test_local_check_scope.py`, `tests/test_sage_local_check.py`, `tests/test_local_lean.py`, `tests/test_installed_local_delegation.py`.

### User Story 4 — CI separates correctness from debt (Priority: P1)

`test-ci` runs the complete suite and independent checks, records each result as JSON, an individual log and a job summary, gives recognized findings stable IDs, computes burndown against a branch-scoped prior snapshot (a missing baseline is reported as unavailable), blocks on correctness and retains quality debt without blocking. `ambient` reports whole-tree debt on a schedule. A Sage repository's `tests/acceptance/` runs in a separate sharded acceptance workflow.

**Independent Test**: `tests/test_development_tiers.py`, `tests/test_acceptance_tier.py`.

### User Story 5 — Focused runner for every consumer (Priority: P1)

`ai-test-focus` runs one literal file or exact case for pytest, bun, mocha, vitest, playwright or a node script, with prepared dependencies only, a 60 s default bound, native status and full output, native JUnit, a nonblocking repository lock and retained logs.

**Independent Test**: `tests/test_focused_test.py`.

### User Story 6 — Sanctioned exceptions expire (Priority: P2)

A red proof test may carry `@pytest.mark.xfail(reason="... #N", strict=True)` while issue N is open; the plugin loaded by every pytest recipe rejects the marker once N closes.

**Independent Test**: `tests/test_qc_xfail_issues.py`.

### User Story 7 — Hook timing (Priority: P2)

**Independent Test**: `tests/test_hook_timing.py` (see `specs/000-feedback-loop`).

### Edge Cases

- A central justfile invoked without `-d .` scans the wrong repository; tests use a fixture caller whose preflight failure differs from one inside `justfiles/` (constitution R6).
- A project tagged `in-progress-database` is exempt from `no-field-default` only through the live GitHub topic; a failed lookup fails the scan.
- One-off computation directories are excluded centrally in `tool-configs/qc-excludes.toml`, never by the consumer.

## Requirements

- **FR-001** Gates MUST run from the caller root and scan only the caller's files (constitution R2).
- **FR-002** No consumer-writable surface MAY silence, relax or skip a rule (constitution R3).
- **FR-003** Hook tiers MUST keep the scopes of constitution R5.
- **FR-004** A gate recipe rename or scaffold change MUST be rolled out to every governed default branch before global hooks call it (constitution R2).
- **FR-005** The source-file-length gate MUST warn at 500 and fail above 700 lines of source code, with the central recipe owning language selection (CONTRIBUTING *Source file length*).
- **FR-006** Every push MUST remove stale scratch, cache and build output that Git ignores in the caller repository (`ai-review-ci repo-sweep`, run by the global pre-push hook before any exemption or gate). It MUST NOT touch tracked files, unignored files, dependency trees (`.venv`, `node_modules` other than `node_modules/.cache`) or the latest build in a build output directory.

## Key Entities

- **Profile**: the language profile a repository declares in its root justfile.
- **Gate tier**: commit, push, CI, ambient, acceptance.
- **Finding**: a check result with a stable ID in `results.json`.

## Success Criteria

- **SC-001** Every P1 Independent Test passes in this repository's CI.

## Open decisions (tracked)

[Feature 006](../006-qc-gate-remediation/spec.md) plans #565 (reduce downstream gate tests), #566 (use Just's parsed recipes) and #570 (remove obsolete generated outputs at push). Open separately: #567 (use uv's native requirements), #414 (formatter mutations), #478 (Sage acceptance tier), #353 (polyglot monorepos), #269 (typed tripwire registry), #294 (golden-repo guidance), #188 (ledger).

## Planned shared timing interface

The public timing interface consumed by governed repositories is specified once
in [feature000 FR-004–FR-010](../000-feedback-loop/spec.md#completing-the-shared-timing-requirement).
Its concrete implementation decomposition is [feature000 T001–T012](../000-feedback-loop/tasks.md).
That owner covers all current native profiles and all actual test, build, setup,
fixture, construction and nested feedback work, with source/input/environment
context and durable repository-carried history. The focused runner, hooks and
CI here consume that same interface; this feature does not define a second
timing rule.

This is planned completion of the observed ai#84 conflict, not a claim that the
baseline already implements it. Independent feedback engineering may proceed
alongside core development. The complete shared record/publication capability
for actual Lean/Lake and Python/Sage/libgap core work is published by feature000
T009 after T001/T002/T003/T006/T008 and consumed before the first core feedback
invocation. Complete T011 is a prerequisite for native Lean bootstrap under that
same authority. Producers required for the selected core precede cas-dsl T172;
Cargo and the Rust/full-profile closure follow it. T010 retains the complete
all-profile matrix and later full consumer integrations. Unselected profile
adapters do not block the first-core capability. This product contract references
that one timing authority rather than restating a separate rule.


## Planned prepared-libtest interface after the core gate

Feature000 T012, after CAS T172 and the published T002/T011 base, extends the same focused entry for Cargo's real prepared native cases. It publishes:

`ai-test-focus --runner libtest --file <repo-local.rs> --case <literal-native-name> --prepared-executable <absolute-binary> --prepared-executable-sha256 <expected-digest>`

The source file supplies provenance; native `--exact` selects the literal case. The verified prepared executable runs directly with the qualified nightly native JSON reporter, retaining the existing lock,60s default, native output/status and shared history. Exactly one nonignored matching native dispatch/terminal plus a complete consistent suite/process result is required; malformed, missing, zero, multiple, ignored or wrong-case reports cannot pass. Native expected-panic classification is preserved. Harness/producer preparation occurs privately before this entry.

The same report validator is publicly reusable without launch through `ai-test-focus --runner libtest --file <repo-local.rs> --case <literal-native-name> --check-libtest-report <captured-native-report> --native-status <actual-status>`. This mutually exclusive mode rejects execution-only options and performs no preparation, process launch or observation ingestion. It never creates or duplicates history. Before execution, existing private Rust/CI acceptance registers its live native source with the same released T002 ingress, then retains its original execution policy/budget and verified harness/source/compiler identity. Designated private single-case controls validate the retained report/status through this entry; full native suites retain every case, concurrency and their original complete acceptance. A small privately rustc-prepared fixture qualifies this interface independently. The complete T012 actual-Cargo feature/native qualification and Cargo001 T001–T004 producer unit are co-developed by separate implementers and close jointly after all existing acceptance; real ingress, test-support hooks and native producer sources precede the first affected invocation. Cargo T005 publication follows that complete tuple, then QC T005; the later profile consumer is never a prerequisite. This is planned implementation, not baseline functionality.

Public execution likewise registers its real native source with the already-running T002 reader before invocation. The common decoder records dispatch, actual native case exec_time, separate suite duration, native outcome and available unmatched/interrupted observations. A libtest started event is dispatch, not body entry; receipt time and enclosing elapsed time cannot replace native case duration. Completed measured controls require actual exec_time; absent terminals do not acquire invented durations. Actual owned fixture/nested observations use the same published ingress at their own entry/return-or-unwind before first exercise, including Cargo T001's existing test-support attachments before its first C01. A real latched fixture demonstrates dispatch and completed setup/nested observations through the ordinary reader before finishing; native terminal duration is checked only afterward. Recording failure remains distinct from native outcomes. The pure report-only check cannot backfill missing first-use history.
