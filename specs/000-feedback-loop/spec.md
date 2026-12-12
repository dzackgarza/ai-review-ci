# Feature Specification: Development feedback loop

**Feature directory**: `specs/000-feedback-loop`
**Status**: Baseline specification of the existing loop and its unmet requirements
**Governing sources**: constitution R5, R6, E2; `README.md` *Focused development tests*, *Hook timing*, *Pytest timing history*; `AGENTS.md` *Hook and CI boundaries*; global *Constitution defaults* in `dzackgarza/ai` `spec-kit/workflows/README.md`.

This is the repository's one feedback-loop specification (constitution E2). It is the only spec here that states timing. It covers this repository's own development; the focused-runner contract that consumers use is specified in `specs/002-qc-contract`.

## Current state (measured from `justfile` at the commit that added this spec)

| Recipe | Visibility | What it runs |
| --- | --- | --- |
| `test-file FILE [CASE]` | public | `scripts/test-focus.py --runner pytest` for `.py`, `--runner bun` for `.ts`; one literal file or exact case, 60 s default bound, nonblocking repository lock, output and JUnit under `<git-common-dir>/ai-review-ci/test-focus/`. Pytest uses the prepared `.venv/bin/python`. |
| `test-commit` / `test-push` | private | `justfiles/qc-tooling.just` → `shared.just _local-check staged` / `push`. |
| `test-ci` / `ambient` | private | `scripts/ci-triage.py qc-tooling` (CI tier, ambient tier). |
| `test-gh-boundary` | private | Real GitHub API tests through the Python profile; `GH_TOKEN` scoped to that CI step. |
| `install-global-hooks`, `install-repo-hooks` | private | Run `uv sync --locked` (the scanner environment and `.venv`) and install hooks. |

`check` and `check-skill-links` are private parse and link checks. Hook runs append to `<git-common-dir>/ai-review-ci/timing/hooks.jsonl`. Focused runs keep logs under `<git-common-dir>/ai-review-ci/test-focus/`. Pytest history from the central recipes stays in ignored `.ai-review-ci/*/pytest-history/` locally and in 90-day CI artifacts.

## User Scenarios & Testing

### User Story 1 — One test file or case on a fixture caller (Priority: P1)

A developer changing a central recipe or checker runs one test in `tests/` that drives the recipe against a fixture caller repository (constitution R6) and gets the native result within 60 s.

**Independent Test**: `just test-file tests/test_focused_test.py` on a prepared checkout finishes within the bound and retains its log and JUnit; a title matching no case fails. *Current state: met for selection and retention (README); per-file durations of the 58 test modules are not recorded in the repository.*

### User Story 2 — Hooks check exactly the staged index and the outgoing refs (Priority: P1)

**Independent Test**: `tests/test_local_check_scope.py` and `tests/test_staged_bypass_git_diff.py`. *Current state: met.*

### User Story 3 — Every hook run is timed (Priority: P1)

**Independent Test**: `tests/test_hook_timing.py`. *Current state: met; a failure to record fails the hook.*

## Requirements

- **FR-001** `just --list` MUST expose only focused checks; `test-file` is the only public test recipe. *Current state: met.*
- **FR-002** Focused and hook recipes MUST NOT install, synchronize or build; preparation runs in a private recipe. *Current state: met — `test-file` performs no install; the only preparation path is `install-global-hooks`/`install-repo-hooks`, which also install hooks.*
- **FR-003** Focused runs MUST reject directories, invalid selectors and zero-test selections, kill the owned process group on timeout (exit 124), and log the exact command, working directory, bound, exit status and elapsed time. *Current state: met (README).*
- **FR-004** Each focused, hook and CI record MUST identify the tested revision. *Current state: partially met — pytest-history session records carry the commit (a dirty session records its base HEAD); focused-run logs and `hooks.jsonl` records do not carry the revision.*
- **FR-005** Timing history MUST be kept where the ecosystem decision places it. *Current state: conflict — README *Pytest timing history* keeps timing out of Git ("timings are observations of executions, not source files"), while the global default says to ship timing history with the repository; the decision is open in [dzackgarza/ai#84](https://github.com/dzackgarza/ai/issues/84).*

## Success Criteria

- **SC-001** A central-recipe change is checked by one fixture-caller test in under 60 s without installs.
- **SC-002** FR-004 and FR-005 are met once ai#84 is decided.

## Open decisions

- Timing-history location and revision field: [dzackgarza/ai#84](https://github.com/dzackgarza/ai/issues/84).
