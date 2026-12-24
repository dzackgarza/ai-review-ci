# ai-review-ci: source architecture

Inspected commit: [`4641edf73a5d5ff2f27d8fc618dc945e47b67b32`](https://github.com/dzackgarza/ai-review-ci/tree/4641edf73a5d5ff2f27d8fc618dc945e47b67b32). Inspection date: **2026-12-11**.

ai-review-ci implements a shared development infrastructure product: installed Python command contracts, caller-root Just checks, managed Git hooks, reusable GitHub CI workflows, scanner-result adapters, pytest integrations, an OpenCode issue worker, Sage container launchers, review-skill tooling and a small Lean elaborator dependency. These surfaces have different state, privilege and execution boundaries; no single application server owns them.

This document describes the checked-in implementation and configuration. The canonical model is [model.c4](docs/architecture/model.c4); [rendered views](docs/architecture/README.md), [native JSON](docs/architecture/model.json), and the [tracked source census](docs/architecture/source-files.csv) accompany it.

## Entrypoints and implemented scope

`ai-review-ci` dispatches the Python management/check commands, and `ai-test-focus` dispatches one-file test execution. Managed hooks, root Just installers and language Just profiles are additional process entrypoints. [pyproject.toml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/pyproject.toml); [src/ai_review_ci/cli.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/cli.py); [justfile](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfile)

The reusable `_qc`, `_acceptance` and `_opencode` workflows accept consumer inputs. The repository itself wires push/PR CI, weekly ambient checks and a two-hour issue-worker schedule; these schedules are source configuration, not evidence that a run occurred. [.github/workflows/ci.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/ci.yml); [.github/workflows/ambient.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/ambient.yml); [.github/workflows/issue-worker.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/issue-worker.yml)

The Sage launcher, PR-triage state script, skill evaluation preparer and Lean `answer(...)` module are independently invocable/consumable code. [scripts/sage-docker](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/sage-docker); [skills/pr-feedback-triage/scripts/triage_state.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/skills/pr-feedback-triage/scripts/triage_state.py); [skills/pr-feedback-triage/evaluation/prefilter/evaluate.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/skills/pr-feedback-triage/evaluation/prefilter/evaluate.py); [lean/AiReviewCi/Answer.lean](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/lean/AiReviewCi/Answer.lean)

## Subsystems and ownership

Each element below has a semantic responsibility. Multiple elements may cite one large implementation file; the census assigns that file one primary owner, while the model records its internal responsibilities and calls.

### `project.commands` — Installed command API

Cyclopts exposes install, contract diagnosis, label reconciliation, staged-bypass inspection, profile checks, red-commit proof, and tripwire indexing. ai-test-focus is a separately installed focused-runner entrypoint.

Implementation: [src/ai_review_ci/cli.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/cli.py); [pyproject.toml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/pyproject.toml).

### `project.contract` — Consumer installation and contract diagnosis

Scaffold installation, declared/effective profile, delegation, workflow-input compatibility, label alignment, suppression configuration and invalidation evidence form a versioned downstream contract.

Implementation: [src/ai_review_ci/install.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/install.py); [src/ai_review_ci/doctor.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/doctor.py).

### `project.contract.install` — Scaffolds and reusable workflow installation

Validates a known profile, requires a Git root, writes only absent Just/workflow/aislop files, and finishes with doctor_report. Brownfield skip-scaffold only defers named Just contract/delegation findings; it is not blanket acceptance. Wheel resources contain seven profile scaffolds and workflow templates.

Implementation: [src/ai_review_ci/install.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/install.py); [src/ai_review_ci/templates/development.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/templates/development.yml); [src/ai_review_ci/scaffolds/python/justfile](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/scaffolds/python/justfile).

### `project.contract.doctor` — Versioned conformance evidence

Builds typed reports with observed manifests, workflow refs and schemas, Just dry-run delegation, labels, tracked suppressions, target revision and hashes. main reusable schemas come from bundled/source resources; other refs use gh contents. doctor rejects all noncurrent status; doctor-ci rejects stale/misconfigured; preflight checks initialization before code checks.

Implementation: [src/ai_review_ci/doctor.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/doctor.py); [schemas/doctor-report.schema.json](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/schemas/doctor-report.schema.json).

### `project.contract.labels` — Canonical taxonomy reconciliation

Loads unique typed label definitions, plans creates/updates/unchanged entries, rejects case-variant misalignment before writes, leaves unrelated labels, and performs explicit gh label effects.

Implementation: [src/ai_review_ci/labels.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/labels.py); [src/ai_review_ci/data/labels.json](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/data/labels.json).

### `project.hooks` — Git integration gates

Managed pre/post hooks combine an open-workflow guard, candidate-based source checks, configured exemption logic, staged-comment policy, LFS forwarding, and durable timing.

Implementation: [repo-hooks/pre-commit](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/pre-commit); [repo-hooks/pre-push](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/pre-push); [repo-hooks/post-checkout](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/post-checkout).

### `project.hooks.syntax` — Literal candidate syntax inspection

Reads index blobs for staged scope and outgoing committed trees for push scope, preserving index selection. Parses Python/JSON/TOML and delegates Sage parsing to the prepared interpreter. local_feedback then reports the linter findings that the change introduces and, for push scope, runs the tests of the change; local_lean compiles the changed Lean files and their importers with Lake and reports the introduced errors and linter warnings, all within the time budget. Reports unsupported file kinds and distinguishes unavailable runtimes from syntax failures. Native Tree-sitter fixture exclusions depend on tracked grammar/query declarations.

Implementation: [src/ai_review_ci/local_check.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/local_check.py); [scripts/check-sage-syntax.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/check-sage-syntax.py); [src/ai_review_ci/gates.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/gates.py).

### `project.hooks.authorization` — Workflow and candidate recipe guards

check_open_run delegates protected native-Git repositories to the external Spec Kit git-stage guard; other governed commits require an open run or explicit trivial declaration. qc-exempt classifies origins/forks and invokes qc-fork-snapshot: literal candidate Just imports are materialized and their graph must match the working graph before a wired fork gate runs.

Implementation: [scripts/check_open_run.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/check_open_run.py); [repo-hooks/qc-exempt.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/qc-exempt.sh); [scripts/qc-fork-snapshot.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/qc-fork-snapshot.py).

### `project.hooks.comments` — Staged language comment inspection

Inspects staged regular-file blobs using Pygments/Lean tokenization, including staged LFS payloads. Handles merge-parent identity, exact upstream asset hashes, unchanged legal headers, shebangs, PEP 723 metadata, Haskell pragmas and Cython/Just directives before reporting the first prohibited comment per file.

Implementation: [scripts/check_staged_comments.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/check_staged_comments.py).

### `project.hooks.lifecycle` — Timing and LFS lifecycle

Records hook duration, exit status, worktree and timestamp in common Git metadata; post-checkout/post-commit/post-merge and pre-push preserve Git LFS hooks when installed, and reject configured LFS without the executable.

Implementation: [scripts/hook-timing.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/hook-timing.py); [repo-hooks/hook-timing.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/hook-timing.sh); [repo-hooks/lfs-hooks.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/lfs-hooks.sh); [repo-hooks/lfs-post-hook](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/lfs-post-hook).

### `project.hooks.closure` — Standalone closing-reference acknowledgement

A separately supplied global-hooks script examines outgoing default-branch closing references and requires an issue-body acknowledgement stored under Git metadata. The current repo-hooks/pre-push does not invoke this script.

Implementation: [global-hooks/confront_closes.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/global-hooks/confront_closes.py); [repo-hooks/pre-push](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/pre-push).

### `project.execution` — Focused tests and red-stage evidence

Prepared-runtime test execution and isolated staged-tree failure proof share repository-owned execution/JUnit evidence utilities in focused_test.py; neither creates dependency environments for ordinary local hooks.

Implementation: [src/ai_review_ci/focused_test.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/focused_test.py); [src/ai_review_ci/red_commit.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/red_commit.py).

### `project.execution.focus` — Focused runner and process cleanup

Restricts execution to one existing literal test file inside the Git root and optional exact case across pytest, Bun, Mocha, Vitest, Playwright and node-script. Uses a nonblocking common-Git lock, unique logs/artifacts, process-group timeouts and native JUnit validation; Vitest checks JSON assertions against JUnit.

Implementation: [src/ai_review_ci/focused_test.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/focused_test.py).

### `project.execution.red` — Isolated failing-test commit proof

Captures HEAD and staged tree, constructs a detached candidate worktree, strips Git-local environment, runs the literal command with prepared interpreter/PYTHONPATH, and requires fresh native failing-case evidence. Rechecks HEAD and index identity before a normal-hook Git commit with proof trailers; removes the candidate in cleanup.

Implementation: [src/ai_review_ci/red_commit.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/red_commit.py).

### `project.profiles` — Language and project execution profiles

Just profiles own downstream caller-root execution. Local tiers delegate the budgeted checks of the change; CI routes independently logged correctness/debt checks through ci-triage. Central configurations and adapters remain in this repository.

Implementation: [justfiles/shared.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/shared.just); [scripts/ci-triage.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/ci-triage.py).

### `project.profiles.shared` — Shared selection, formatting and scanning orchestration

Checks environment/config ownership, formats and conditionally restages fully staged files, selects authored sources, coordinates heavy scans, creates base worktrees for changed-domain comparison, and invokes central scanners. Temporary ignore/config files are restored by traps.

Implementation: [justfiles/shared.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/shared.just); [scripts/source-paths.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/source-paths.py); [tool-artifacts/scripts/semgrep-with-qc-ignores.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/semgrep-with-qc-ignores.sh).

### `project.profiles.python` — Python analysis and test integration

Selects authored Python/Sage sources, invokes syntax/Ruff/mypy, coverage and changed-line coverage, dependency/import boundaries, dead-code and complexity analysis. Builds package/module metadata and dependency-group requirements for isolated tool environments; PEP 723 scripts have separate declared requirements. CodeQL is an available optional recipe, not the default profile checklist.

Implementation: [justfiles/python.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/python.just); [tool-artifacts/scripts/python_qc_metadata.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/python_qc_metadata.py); [tool-artifacts/scripts/vulture-frameworks.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/vulture-frameworks.py).

### `project.profiles.sage` — Sage syntax, collection, lowering and shards

Runs native Sage preparsing and Python compilation, separates ordinary tests from acceptance tests, installs pytest collection hooks, and shards acceptance execution. For type analysis it copies tracked sources into a derived snapshot, delegates ordinary .sage lowering to tree-sitter-sage and special startup lowering to Sage, then uses external Sage mypy support.

Implementation: [justfiles/sage.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/sage.just); [tool-artifacts/scripts/lower_sage_sources.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/lower_sage_sources.py).

### `project.profiles.bun` — JavaScript and browser application checks

Chooses caller test scripts or Bun tests; Playwright projects require root configuration and app-boot execution. Owns type-check selection, ESLint batching and diff scope, Biome temporary central config, Knip, AST rules, coverage/diff coverage, duplication and optional CodeQL recipes. bun-python composes Bun and Python checks.

Implementation: [justfiles/bun.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/bun.just); [justfiles/bun-python.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/bun-python.just); [scripts/run-eslint-batched.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/run-eslint-batched.sh); [tool-artifacts/scripts/with-central-biome-config.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/with-central-biome-config.sh).

### `project.profiles.rust` — Cargo multi-manifest checks

Discovers nonexcluded Cargo manifests and Rust sources, checks test presence, runs Cargo tests, clippy and rustfmt per manifest, and offers CodeQL/complexity scans.

Implementation: [justfiles/rust.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/rust.just).

### `project.profiles.lean` — Lean build and lexical checks

Delegates compilation and linting to Lake, optionally fetches Mathlib cache, uses a lexical sorry scanner that skips strings/comments, and requires a caller-owned private axiom-audit recipe. The local tiers compile only the changed Lean files and their importers (local_lean).

Implementation: [justfiles/lean.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/lean.just); [tool-artifacts/scripts/lean_sorry_scan.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/lean_sorry_scan.py).

### `project.profiles.docs` — Documentation and QC-tooling profiles

Documentation profile selects tracked Markdown/HTML outside tests for lychee fragment checks. QC-tooling and mixed-language profiles dispatch their explicit ci-triage lists while keeping staged/push syntax delegation.

Implementation: [justfiles/docs-and-configs.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/docs-and-configs.just); [justfiles/qc-tooling.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/qc-tooling.just).

### `project.scanners` — Central diagnostic configuration and evidence

Central rules, exclusion inventory, policy indexing and scanner-result adapters translate external detector output into source-grounded comparable findings.

Implementation: [tool-configs/semgrep.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-configs/semgrep.yml); [src/ai_review_ci/tripwire_index.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/tripwire_index.py).

### `project.scanners.rules` — Rule and scanner configuration

Owns Semgrep, ast-grep, ESLint, Ruff, mypy, coverage, duplication, dependency and related scanner configuration. ESLint loads central TOML excludes, optional diff plugin and Vue processing. Registered syntax rules route through POLICY codes; remediation prose is delegated to automated-reviews.

Implementation: [tool-configs/semgrep.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-configs/semgrep.yml); [tool-configs/eslint.config.js](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-configs/eslint.config.js); [tool-configs/ast-grep/sgconfig.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-configs/ast-grep/sgconfig.yml); [tool-configs/pyproject.toml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-configs/pyproject.toml).

### `project.scanners.scope` — Exclusions and repository policy

Reads central exclusion TOML, discovers nested repositories and gitlinks without following symlink trees, emits scanner-specific formats and synchronizes derived configs. Repository topics are read using gh or a validated token-free CI snapshot; in-progress-database supplies the explicit ast-grep field-default exception.

Implementation: [tool-artifacts/scripts/read_qc_excludes.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/read_qc_excludes.py); [tool-artifacts/scripts/sync_qc_excludes.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/sync_qc_excludes.py); [src/ai_review_ci/project_policy.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/project_policy.py).

### `project.scanners.results` — Native report reconciliation and changed-result gates

Validates Semgrep structure/severity and source offsets, applies exact repo/path/rule exceptions only while the linked QC issue is open, and compares finding multisets across revisions. Vibecheck has source-aware reconciliation; aislop verifies reported imports against standard-library/direct-dependency metadata; lizard compares function/location warnings. All retain independently meaningful warnings and distinguish tool failure.

Implementation: [tool-artifacts/scripts/semgrep_report.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/semgrep_report.py); [tool-artifacts/scripts/semgrep_exceptions.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/semgrep_exceptions.py); [tool-artifacts/scripts/semgrep_diff_gate.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/semgrep_diff_gate.py); [tool-artifacts/scripts/aislop_gate.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/aislop_gate.py); [tool-artifacts/scripts/vibecheck_gate.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/vibecheck_gate.py); [tool-artifacts/scripts/lizard_diff_gate.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/lizard_diff_gate.py).

### `project.scanners.catalog` — Policy/tripwire inventory and isolation checks

Builds an index from registered Semgrep/ast-grep rules and lexical added-line rules, checks policy codes against external canonical resources, rejects conflicting identities/signals, derives overlaps and coverage, and checks policy/QC surface isolation. This is executable catalog validation, not a historical audit report.

Implementation: [src/ai_review_ci/tripwire_index.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/tripwire_index.py); [src/ai_review_ci/gates.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/gates.py).

### `project.scanners.coordination` — Machine-wide scan lock and model training

A sourced flock helper limits heavy check slots with a queue timeout and nested-lock marker. A separate training script delegates synthetic data generation and classifier fitting to ai-slop-detector and writes generated model/data artifacts.

Implementation: [tool-artifacts/scripts/heavy-gate-lock.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/heavy-gate-lock.sh); [tool-artifacts/scripts/train_slop_model.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/train_slop_model.py).

### `project.pytest` — Test collection and execution plugins

Plugins consumed by downstream Python/Sage tests provide issue-gated strict xfail, Sage collection/rewrite, full inventory caching and per-test execution history. These are product integrations rather than this repository’s own tests.

Implementation: [tool-artifacts/pytest_plugins/qc_xfail_issues.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/pytest_plugins/qc_xfail_issues.py); [tool-artifacts/pytest_plugins/qc_test_history.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/pytest_plugins/qc_test_history.py).

### `project.pytest.sage` — Native Sage collection and rewrite cache

Prepares Sage test modules after conftest with Sage builtins and rewritten assertions. Bytecode cache identity includes lowered source/path, Python ABI, pytest compiler configuration and implementation; altered rewriters bypass the cache. Module execution itself is not cached.

Implementation: [tool-artifacts/pytest_plugins/qc_sage_session/__init__.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/pytest_plugins/qc_sage_session/__init__.py); [tool-artifacts/pytest_plugins/qc_sage_session/rewrite.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/pytest_plugins/qc_sage_session/rewrite.py).

### `project.pytest.policy` — Collection policy and persistent timing

Rejects skip markers and requires strict xfail with a currently open issue, using a repository-bound prefetched issue snapshot in CI. Full-inventory collection cache avoids repeated directory enumeration. JSONL events flush test starts/finishes; the history reader distinguishes unfinished tests and interrupted sessions.

Implementation: [tool-artifacts/pytest_plugins/qc_xfail_issues.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/pytest_plugins/qc_xfail_issues.py); [tool-artifacts/pytest_plugins/qc_unique_inventory.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/pytest_plugins/qc_unique_inventory.py); [tool-artifacts/pytest_plugins/qc_test_history.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/pytest_plugins/qc_test_history.py); [tool-artifacts/scripts/pytest_history.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/pytest_history.py).

### `project.ci` — Reusable workflow execution and artifacts

GitHub reusable workflows provision caller environments, run checks/shards/workers, isolate token-bearing fetches, retain logs, and publish job summaries. Local consumer workflow templates provide the interface.

Implementation: [.github/workflows/_qc.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_qc.yml); [.github/workflows/_acceptance.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_acceptance.yml); [.github/workflows/_opencode.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_opencode.yml).

### `project.ci.triage` — Independent checks and debt comparison

Runs each declared profile check sequentially while retaining every result, separates correctness from debt, writes results/burndown/Markdown and compares a matching prior profile/tier baseline. Enforcement none/correctness/all controls aggregate exit status without discarding reports.

Implementation: [scripts/ci-triage.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/ci-triage.py).

### `project.ci.quality` — Reusable quality provisioning

Validates profile/ref/recipe inputs, checks out full history, installs central tooling, caches environments by recipe/key content and optional ISO week, resolves diff base, fetches topics/issues in token-scoped steps, runs the selected tier, and retains independent results/history/scanner artifacts plus branch baseline cache.

Implementation: [.github/workflows/_qc.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_qc.yml); [ci/runner.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/ci/runner.just).

### `project.ci.acceptance` — Sage acceptance shard accounting

Derives a bounded positive shard matrix from literal acceptance filenames, runs each Sage shard with a long per-shard budget, preserves revision/JUnit/log/history and aggregates expected-versus-observed outcomes. Missing reports, failures, errors or skipped cases fail the summary.

Implementation: [.github/workflows/_acceptance.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_acceptance.yml); [tool-artifacts/scripts/acceptance_matrix.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/acceptance_matrix.py); [tool-artifacts/scripts/acceptance_summary.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/acceptance_summary.py).

### `project.worker` — OpenCode issue worker supervision

Selects itree work, prepares branch/work package, chooses an enabled nondeprecated free catalog model when auto, starts a private loopback OpenCode server, and supervises a goal session under a shared 330-minute budget.

Implementation: [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts); [.github/workflows/_opencode.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_opencode.yml).

### `project.worker.selection` — Work and model selection

itree next supplies a qualified candidate; existing branch/PR state is checked before execution. itree work produces the objective artifact. Automatic model selection requires zero input/output cost; explicit model selection bypasses that choice.

Implementation: [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts).

### `project.worker.supervision` — Authenticated server and goal lifecycle

Starts OpenCode with a random Basic-auth password on a random loopback port, waits for API readiness, subscribes to matching session events, redacts exact supplied secret values, and retains event JSONL. Paused or incomplete attempts use bounded exponential retries and up to three salvage sessions; cleanup aborts subscriptions and reaps the server.

Implementation: [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts).

### `project.worker.handoff` — PR completion classification and continuation

Worker completion requires a complete goal plus an open PR on the branch. The objective asks for verified work and a closing PR body, but this classifier does not independently inspect semantic completeness or that body. At handoff it stages/commits dirty work, pushes the branch and emits outputs; the reusable workflow’s separate permission-bearing job comments and redispatches.

Implementation: [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts); [.github/workflows/_opencode.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_opencode.yml).

### `project.operations` — Shared developer operational adapters

Provides a persistent Sage research-container launcher and review-skill tooling alongside the checking implementation.

Implementation: [scripts/sage-docker](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/sage-docker); [skills/pr-feedback-triage/scripts/triage_state.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/skills/pr-feedback-triage/scripts/triage_state.py).

### `project.operations.container` — Sage container and host command launchers

Installs symlink launchers, checks image digests, guards dirty source before volume revision updates, replaces image-derived products, maintains persistent Sage/repos/Julia volumes and checkout links, and forwards math/document/Jupyter commands. Translates volume workdirs, scopes environment forwarding, binds Jupyter to host loopback, and uses PID files/process groups to propagate termination.

Implementation: [scripts/sage-docker](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/sage-docker).

### `project.operations.triage` — Resumable review-thread state tool

Standalone skill script identifies the checkout PR, paginates GitHub threads/comments/commits, derives stable finding keys, validates structured dispositions and commit/path anchors, and stores repository/PR-bound state under Git metadata. NEW/RE-RAISED/OPEN-PENDING/CLOSED classification only claims inline-thread convergence. This map was derived from the script, without reading live review discussions.

Implementation: [skills/pr-feedback-triage/scripts/triage_state.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/skills/pr-feedback-triage/scripts/triage_state.py).

### `project.operations.skills` — Agent instructions and evaluation preparation

Ships fixing-slop, git integration, label routing, PR triage/scoping, quality-control and environment-provisioning instructions. The evaluation script builds treatment/control copies from a pinned Git archive and removes a selected card section; fixtures are evaluation data, not architecture evidence. Link validation checks checkout-relative skill references.

Implementation: [skills/pr-feedback-triage/SKILL.md](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/skills/pr-feedback-triage/SKILL.md); [skills/pr-feedback-triage/evaluation/prefilter/evaluate.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/skills/pr-feedback-triage/evaluation/prefilter/evaluate.py); [tool-artifacts/scripts/check_skill_links.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/check_skill_links.py).

### `project.answer` — Lean answer elaborator dependency

Adapted from DeepMind formal-conjectures: answer(e) adds an answer annotation; answer(sorry) at expected Prop yields True, at another known type creates an annotated canonical sorryAx, and otherwise postpones elaboration. findAnswerExpr locates the metadata. This is a separately consumed Lake library, not a proof checker.

Implementation: [lean/AiReviewCi/Answer.lean](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/lean/AiReviewCi/Answer.lean); [lean/lakefile.toml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/lean/lakefile.toml).

### `project.build` — Packaging, installers and validation

Hatch builds the Python wheel with selected script/workflow resources; uv and Bun lockfiles bind development dependencies. Root Just recipes install managed hook/skill symlinks with collision checks and invoke syntax/fixture checks. Repository CI has Python, real OpenCode, and Sage boundary jobs; tests/ and worker tests cover contracts, hooks, scanners, candidate isolation, process cleanup and container adapters.

Implementation: [pyproject.toml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/pyproject.toml); [justfile](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfile); [.github/workflows/ci.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/ci.yml); [tests/conftest.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tests/conftest.py); [worker/itree-worker.test.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.test.ts).

### `project.workflow` — Installed Spec Kit development workflow

Installed command prompts, shell/Python prerequisite and feature setup scripts, templates, integration state, and workflow gates support repository development. These are inherited developer tools; they are not application execution modules.

Implementation: [.specify/scripts/bash/common.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.specify/scripts/bash/common.sh); [.specify/workflows/speckit/workflow.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.specify/workflows/speckit/workflow.yml); [.specify/integration.json](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.specify/integration.json).

## Runtime and data flows

### Consumer contract and candidate gate

Installation selects packaged profile resources and then diagnoses the resulting downstream declaration. During commit/push, managed hooks first check workflow authorization and candidate applicability; staged comment checks run at commit, while the delegated local-check parser reads the index or outgoing commit objects. It reports its checked/unexamined domain. It does not run the full CI scanner suites. [src/ai_review_ci/install.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/install.py); [src/ai_review_ci/doctor.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/doctor.py); [repo-hooks/pre-commit](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/pre-commit); [repo-hooks/pre-push](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/pre-push); [src/ai_review_ci/local_check.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/local_check.py)

### CI diagnostics and evidence

The reusable quality workflow validates inputs, provisions/caches the declared caller environment and fetches token-scoped repository state. ci-triage dispatches each profile check independently, retaining per-check logs and writing a results/burndown summary even when checks fail. Scanner adapters validate native output and optionally compare a base revision; correctness/all/none chooses the final enforcement mode. Actions retains result, history and scanner artifacts plus a previous-results baseline. [.github/workflows/_qc.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_qc.yml); [scripts/ci-triage.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/ci-triage.py); [tool-artifacts/scripts/semgrep_diff_gate.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/semgrep_diff_gate.py)

### Focused and red-stage test lifecycle

Focused execution takes a common-Git lock, runs exactly one test file/case in a process group and preserves native evidence under a unique run directory. Red-commit separately snapshots the index into an isolated worktree, requires fresh genuine failing-case JUnit/Vitest evidence, verifies the original HEAD/index have not changed, and invokes ordinary Git commit with evidence trailers. [src/ai_review_ci/focused_test.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/focused_test.py); [src/ai_review_ci/red_commit.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/red_commit.py)

### Issue worker and continuation

itree chooses the work unit and renders a package; Git/PR state prevents duplicating an existing branch PR. The worker creates an authenticated local OpenCode server and observes matching-session goal events. Retry/salvage counts and the total deadline bound the run. Completed goal plus open PR is the implemented success predicate. Exhaustion saves and pushes a handoff; a separate reusable-workflow job publishes its comment and redispatches. [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts); [.github/workflows/_opencode.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_opencode.yml)

### Sage container lifecycle

The update mode compares registry/image revision and configuration identity, refuses to advance dirty volume source, updates derived image products and ensures the named container exists/runs. Host launcher names choose a tool, translate the working directory into named-volume paths and forward selected environment. Each command runs under setsid with a PID file; signal/exit traps ask the container to terminate its process group. This adapter delegates all mathematical computation to the image. [scripts/sage-docker](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/sage-docker)

### Verified interfaces

| Source → destination | Actual interface and evidence |
| --- | --- |
| `project.commands` → `project.contract.install` | Dispatches install. cli.py registers the imported command callable. [src/ai_review_ci/cli.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/cli.py) |
| `project.commands` → `project.contract.doctor` | Dispatches doctor commands. cli.py registers the imported command callable. [src/ai_review_ci/cli.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/cli.py) |
| `project.commands` → `project.contract.labels` | Dispatches install_labels. cli.py registers the imported command callable. [src/ai_review_ci/cli.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/cli.py) |
| `project.commands` → `project.hooks.syntax` | Dispatches local_check. cli.py registers the imported command callable. [src/ai_review_ci/cli.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/cli.py) |
| `project.commands` → `project.execution.red` | Dispatches red_commit. cli.py registers the imported command callable. [src/ai_review_ci/cli.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/cli.py) |
| `project.commands` → `project.scanners.catalog` | Dispatches tripwire_index. cli.py registers the imported command callable. [src/ai_review_ci/cli.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/cli.py) |
| `project.contract.install` → `project.contract.doctor` | Proves the resulting contract. install calls doctor_report after writing selected packaged resources. [src/ai_review_ci/install.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/install.py) |
| `project.contract.doctor` → `project.contract.labels` | Checks taxonomy alignment. doctor calls load_taxonomy and compute_label_actions against fetched labels. [src/ai_review_ci/doctor.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/doctor.py) |
| `project.contract.doctor` → `github` | Uses the declared GitHub interface. Reads workflow schemas at declared refs and label state. [src/ai_review_ci/doctor.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/doctor.py) |
| `project.contract.labels` → `github` | Uses the declared GitHub interface. Runs gh label list/create/edit using the planned taxonomy changes. [src/ai_review_ci/labels.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/labels.py) |
| `project.scanners.scope` → `github` | Uses the declared GitHub interface. Fetches repository topics or consumes the CI-bound topic snapshot. [src/ai_review_ci/project_policy.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/project_policy.py) |
| `project.operations.triage` → `github` | Uses the declared GitHub interface. gh_graphql paginates PR threads and commit identities. [skills/pr-feedback-triage/scripts/triage_state.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/skills/pr-feedback-triage/scripts/triage_state.py) |
| `project.hooks.authorization` → `workflow_engine` | Delegates protected Git-stage authorization. check_open_run invokes ~/ai/spec-kit/workflows/git-stage.py guard-commit or guard-push. [scripts/check_open_run.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/check_open_run.py) |
| `project.execution.red` → `project.execution.focus` | Runs and validates isolated red proof. Imports git_path, junit_counts and run_logged from ai_review_ci.focused_test. [src/ai_review_ci/red_commit.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/red_commit.py) |
| `project.execution.red` → `project.hooks.authorization` | Checks managed-hook applicability. red_commit consults qc-exempt before attempting proof/commit. [src/ai_review_ci/red_commit.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/red_commit.py) |
| `project.profiles.shared` → `project.hooks.syntax` | Runs local syntax tiers. _local-check invokes the installed local-check command with staged or push scope. [justfiles/shared.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/shared.just) |
| `project.profiles.python` → `project.ci.triage` | Selects the CI check inventory. test-ci invokes scripts/ci-triage.py with the declared profile. [justfiles/python.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/python.just) |
| `project.profiles.python` → `scanners` | Executes prepared language-specific tools. Recipes explicitly invoke external test, parse, type or diagnostic commands. [justfiles/python.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/python.just) |
| `project.profiles.sage` → `project.ci.triage` | Selects the CI check inventory. test-ci invokes scripts/ci-triage.py with the declared profile. [justfiles/sage.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/sage.just) |
| `project.profiles.sage` → `scanners` | Executes prepared language-specific tools. Recipes explicitly invoke external test, parse, type or diagnostic commands. [justfiles/sage.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/sage.just) |
| `project.profiles.bun` → `project.ci.triage` | Selects the CI check inventory. test-ci invokes scripts/ci-triage.py with the declared profile. [justfiles/bun.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/bun.just) |
| `project.profiles.bun` → `scanners` | Executes prepared language-specific tools. Recipes explicitly invoke external test, parse, type or diagnostic commands. [justfiles/bun.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/bun.just) |
| `project.profiles.rust` → `project.ci.triage` | Selects the CI check inventory. test-ci invokes scripts/ci-triage.py with the declared profile. [justfiles/rust.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/rust.just) |
| `project.profiles.rust` → `scanners` | Executes prepared language-specific tools. Recipes explicitly invoke external test, parse, type or diagnostic commands. [justfiles/rust.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/rust.just) |
| `project.profiles.lean` → `project.ci.triage` | Selects the CI check inventory. test-ci invokes scripts/ci-triage.py with the declared profile. [justfiles/lean.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/lean.just) |
| `project.profiles.lean` → `scanners` | Executes prepared language-specific tools. Recipes explicitly invoke external test, parse, type or diagnostic commands. [justfiles/lean.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/lean.just) |
| `project.profiles.docs` → `project.ci.triage` | Selects the CI check inventory. test-ci invokes scripts/ci-triage.py with the declared profile. [justfiles/docs-and-configs.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/docs-and-configs.just) |
| `project.profiles.docs` → `scanners` | Executes prepared language-specific tools. Recipes explicitly invoke external test, parse, type or diagnostic commands. [justfiles/docs-and-configs.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/docs-and-configs.just) |
| `project.profiles.shared` → `project.scanners.results` | Normalizes and compares scanner reports. Semgrep/vibecheck/aislop recipes invoke the report, exception and diff adapter scripts. [justfiles/shared.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/shared.just) |
| `project.profiles.shared` → `project.scanners.scope` | Selects central exclusions. Calls read_qc_excludes.py and temporary-ignore helper for scanner scope. [justfiles/shared.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/shared.just) |
| `project.profiles.shared` → `project.scanners.coordination` | Acquires bounded scan slots. Heavy scanner recipes source heavy-gate-lock.sh. [justfiles/shared.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/shared.just) |
| `project.scanners.catalog` → `project.scanners.rules` | Indexes registered rule sources. tripwire_index loads Semgrep YAML and ruleDirs registered by sgconfig files. [src/ai_review_ci/tripwire_index.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/tripwire_index.py) |
| `project.scanners.catalog` → `policies` | Resolves policy and remediation ownership. Imports load_policy_index and skills_path from automated_reviews. [src/ai_review_ci/tripwire_index.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/tripwire_index.py) |
| `project.scanners.results` → `github` | Verifies active exact exception issue. semgrep_exceptions fetches the cited issue state before removing a blocking exact-match finding. [tool-artifacts/scripts/semgrep_exceptions.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/semgrep_exceptions.py) |
| `project.profiles.python` → `project.pytest.policy` | Loads test-policy and history plugins. Python pytest recipes pass central plugin paths and history settings. [justfiles/python.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/python.just) |
| `project.profiles.sage` → `project.pytest.sage` | Loads native Sage test integration. Sage pytest recipes load qc_sage_session and central assertion rewriting. [justfiles/sage.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/sage.just) |
| `project.profiles.sage` → `project.pytest.policy` | Records and checks full test execution. Sage recipes load xfail, history and full-inventory plugins. [justfiles/sage.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/sage.just) |
| `project.pytest.policy` → `github` | Verifies xfail issue state. Uses prefetched repository-scoped TSV in CI or issue HTTP state outside CI. [tool-artifacts/pytest_plugins/qc_xfail_issues.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/pytest_plugins/qc_xfail_issues.py) |
| `project.ci.quality` → `project.ci.triage` | Runs the caller selected tier. _qc runs just for the requested tier after provisioning; profile recipes dispatch ci-triage. [.github/workflows/_qc.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_qc.yml); [scripts/ci-triage.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/ci-triage.py) |
| `project.ci.quality` → `github` | Fetches scoped state and retains artifacts. Dedicated token-bearing fetches create topic/issue snapshots; upload/cache steps retain logs/results/baselines. [.github/workflows/_qc.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_qc.yml) |
| `project.ci.acceptance` → `project.profiles.sage` | Executes isolated acceptance shards. Workflow invokes Sage acceptance shard recipe with matrix arguments. [.github/workflows/_acceptance.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_acceptance.yml) |
| `project.worker.selection` → `itree` | Selects and loads a work package. Runs itree next --json and itree work before creating the objective. [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts) |
| `project.worker.selection` → `project.worker.supervision` | Supplies the selected objective and model. run calls prepareWork/selection then starts the authenticated OpenCode goal session. [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts) |
| `project.worker.supervision` → `opencode` | Starts and watches goal sessions. Spawns opencode serve; @opencode/client creates sessions and watches goal.changed events. [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts) |
| `project.worker.supervision` → `project.worker.handoff` | Classifies completed or exhausted runs. Goal completion checks open PR; exhaustion saves handoff and outputs. [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts) |
| `project.worker.handoff` → `github` | Publishes continuation state. Git branch push and workflow comment/dispatch steps carry handoff forward. [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts); [.github/workflows/_opencode.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_opencode.yml) |
| `project.operations.container` → `docker` | Maintains container and executes tools. sage-docker uses image inspection/pull, named volumes, docker exec, setsid and PID-file cleanup. [scripts/sage-docker](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/sage-docker) |
| `project.build` → `project.hooks` | Installs managed hooks. install-global-hooks checks executable sources, refuses regular-file collisions, symlinks hooks and sets core.hooksPath. [justfile](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfile) |
| `project.build` → `project.operations.skills` | Installs shared skill links. install-skills links maintained skills into AI_SKILLS_DIR and prunes owned dangling links. [justfile](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfile) |
| `project.workflow` → `workflow_engine` | Provides installed development commands. Installed workflow and integration manifest are interpreted by external Specify. [.specify/workflows/speckit/workflow.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.specify/workflows/speckit/workflow.yml) |

## Persistence, configuration, and lifecycle

State is distributed: common-Git hook timing JSONL; focused-run logs/JUnit and locks; temporary red-proof worktrees; retained CI results/baselines/artifacts; scanner caches and temporary base worktrees; OpenCode event/work-package artifacts; and repository/PR-bound triage JSON. There is no central application database in this repository. [scripts/hook-timing.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/hook-timing.py); [src/ai_review_ci/focused_test.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/focused_test.py); [src/ai_review_ci/red_commit.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/red_commit.py); [scripts/ci-triage.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/ci-triage.py); [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts); [skills/pr-feedback-triage/scripts/triage_state.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/skills/pr-feedback-triage/scripts/triage_state.py)

Token-bearing GitHub reads are isolated in CI fetch steps before token-free test/scanner execution where configured. The worker uses random Basic credentials on loopback and redacts exact configured secret strings from recorded events. These are explicit implemented controls, not a claim of a general sandbox for agent code. [.github/workflows/_qc.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/_qc.yml); [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts)

Sage launchers retain named Docker volumes and a revision marker. The scan-slot lock is machine-wide and bounds queue waiting, not the scanner’s own execution duration. [scripts/sage-docker](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/scripts/sage-docker); [tool-artifacts/scripts/heavy-gate-lock.sh](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tool-artifacts/scripts/heavy-gate-lock.sh)

## External delegation and inherited behavior

External scanners/runtimes own analysis and test execution. This repository owns invocation, source selection, policy configuration, result validation and CI enforcement. automated-reviews owns policy/remediation resources; itree owns work selection/package; OpenCode owns goal execution. [src/ai_review_ci/tripwire_index.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/tripwire_index.py); [src/ai_review_ci/focused_test.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/focused_test.py); [worker/itree-worker.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.ts); [justfiles/shared.just](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfiles/shared.just)

Installed .specify content is inherited developer tooling. The Lean answer elaborator carries explicit formal-conjectures provenance and local reduction; its Prop/unknown-answer behavior must not be read as proof of an unresolved mathematical claim. [lean/AiReviewCi/Answer.lean](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/lean/AiReviewCi/Answer.lean); [.specify/integration.json](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.specify/integration.json)

The standalone closing-reference acknowledgement script coexists with the managed hook implementation but is not called by current pre-push. Legacy scaffold copies and packaged install resources both remain tracked; the Python installer selects the packaged resources. [global-hooks/confront_closes.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/global-hooks/confront_closes.py); [repo-hooks/pre-push](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/repo-hooks/pre-push); [src/ai_review_ci/install.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/src/ai_review_ci/install.py)

## Build, test, and deployment ownership

Python tests and scanner-language fixtures cover source selection, policy rules, contract schema/install, staged index/push behavior, red-proof isolation, evidence counting, lock/cleanup and container launchers. Worker tests exercise real OpenCode boundary behavior and selection/cleanup; CI declares a dedicated OpenCode boundary job for each push, and `sage-boundary.yml` runs the tests against a real Sage once a day. These tests were inspected, not executed for this documentation task. [tests/test_local_check_scope.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tests/test_local_check_scope.py); [tests/test_red_commit_isolation.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tests/test_red_commit_isolation.py); [tests/test_semgrep_severity.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tests/test_semgrep_severity.py); [tests/test_sage_docker_termination.py](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/tests/test_sage_docker_termination.py); [worker/itree-worker.test.ts](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/worker/itree-worker.test.ts); [.github/workflows/ci.yml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/.github/workflows/ci.yml)

Only native LikeC4 validation and documentation export are performed for this bundle. No hook installation, agent execution, container update, remote label mutation, scanner workload or test suite was run. [justfile](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/justfile); [pyproject.toml](https://github.com/dzackgarza/ai-review-ci/blob/4641edf73a5d5ff2f27d8fc618dc945e47b67b32/pyproject.toml)

## Source coverage

The pinned tracked tree contains **379 paths**. The source census contains **367 implementation, configuration, build, test, and runtime-content paths**. The remaining **12 paths** are classified explicitly below. Counts come from the complete tracked tree before source filtering; this is ownership coverage, not a claim that every line was executed or individually inspected.

| Included role | Paths |
| --- | ---: |
| build-configuration | 12 |
| deployment-configuration | 4 |
| implementation | 76 |
| inherited-development-tooling | 30 |
| runtime-configuration | 41 |
| runtime-content | 37 |
| schema | 2 |
| test | 113 |
| test-fixture | 42 |
| typing-contract | 5 |
| upstream-adapter | 5 |

| Excluded path or prefix/pattern | Paths | Classification and reason |
| --- | ---: | --- |
| `root guidance, .pr/, specs/` | 9 | documentation: Repository guidance, architecture context, or frozen planning/proposal prose; not runtime implementation. |
| `tool-artifacts/models/` | 3 | generated-data: Generated classifier/data/report consumed or produced by the external training pipeline; not implementation source. |

The census pins each tracked blob and assigns one fully qualified model owner. Generated implementation remains included with its own role. External libraries and services are boundary elements, not counted as repository-owned source. Historical issue discussions, pull-request discussion, complaints, and earlier audits were not used as architectural evidence.

## Regenerating the standard views

From the repository root:

```bash
npx --yes likec4@1.61.1 validate --max-warnings 0 docs/architecture
npx --yes likec4@1.61.1 export markdown docs/architecture
npx --yes likec4@1.61.1 export json --pretty --skip-layout -o docs/architecture/model.json docs/architecture
```

Validation for this documentation change checks the LikeC4 model and its exports. No application workload or live service operation is needed to regenerate these views.
