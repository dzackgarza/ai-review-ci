# Feature Specification: Measured Lean tiers and a guard for sealed test suites

**Feature Directory**: `specs/005-lean-tiers-and-suite-guard`
**Status**: Draft
**Input**: The requirements register of cas-dsl ([owner-requirements.md](https://github.com/dzackgarza/cas-dsl/blob/main/docs/owner-requirements.md)), entries R12 and R17 (fast feedback at a commit, shared quality control) and R43, R44 and R60 (tests are written in advance, never change and cannot be gamed).

## Purpose and design rationale

Three Lean-related repositories use the shared commit and push tiers: `cas-dsl`, `lean-categories` and `lean-cas-dsl-leaf-contracts`; the watch of User Story 3 also covers `lean-cas-dsl-leaves`. Two things are missing for them.

1. **Measured times.** The shared tiers stop at a budget and print `No result` when it ends. Nobody has measured whether a one-line change in a project that depends on Mathlib finishes within it. If the push tier regularly ends without a result, it gives no evidence at all.
2. **A guard outside the guarded repository.** cas-dsl holds a test suite whose files, once sealed, may never change. Its own checks run from its own files, which a worker can edit. This repository adds a check that is run from here: once at each push of cas-dsl, and hourly from a schedule that no commit in the four repositories can switch off.

Everything is public and owned by one account. The guard therefore detects; it does not prevent. A holder of the account's token can also edit this repository. Such an edit is a commit here, in another history than the one that it is meant to hide.

| Question | Selected | Rejected |
| --- | --- | --- |
| Commit tier | Keeps its 60 seconds for all checks together. | A larger limit from the measurement: feedback at a commit must stay fast, and the push tier covers all importers. |
| Push tier for Lean | Its own budget, set once from the measurement: twice the median, rounded up to 10 seconds, at least 60 and at most 600. | One variable for each consumer: every consumer would maintain a number. No limit: a push could hang behind a full rebuild. |
| What a change must look like when it is timed | A new `public` theorem at the end of the file. An exported declaration changes what importers see, so Lake builds them again, as for an ordinary change of a statement. | A comment, a changed proof or a theorem without `public`: in a file with `module`, names are private by default outside a `public section`, and a change of non-exported information builds no importer again ([Lean reference, Source Files and Modules](https://lean-lang.org/doc/reference/latest/Source-Files-and-Modules/)). Measured on the fixture pair: a private theorem rebuilt only the leaf, a `public` one also its importers. `public` is accepted in a file without `module` as well, so one form serves every project. |
| Importing files of a push | Those whose Lake package can see the changed module: files of the same package, and files of a package that takes it by path. A package without a lock file whose Lake file requires packages is not prepared and refuses the push with the preparation command. A package that locks the repository by git compiles against a published revision, so its result says nothing about the change. Every file that is left out is named. | All files with a matching import line: a nested consumer package stops each push until it is prepared, and then checks another revision. A list of exempted directories in a consumer: it could switch a check off (constitution R3). |
| Declaration linters, such as the one for the normal form of `simp` lemmas | On the changed modules at the commit, in the shared tier. Linting one module costs little more than importing it: the audit of the whole of lean-categories, 20130 declarations with thirteen linters, takes 17 to 39 seconds in the recorded builds. | Only at the push: pushes happen at the end of a milestone, so a fault would stay unseen for days. The whole library at the commit: it needs all importers of the changed module compiled. A copy in each consumer: the linters are the same for all. The driver of Batteries with `--only-modules` (`scripts/runLinter.lean` at 208461c), upstream's own mode for a change: it takes no list of linters, so `checkType`, which is off by default, never runs; it subtracts the consumer's `scripts/nolints.json`; and its executable must be built, while the gate compiles no dependency. |
| Where the append-only check lives | One script here, used by a reusable workflow and by the hourly watch. | A copy in cas-dsl: a commit could change the check and the suite together. |
| What it compares with | The state before the push, and the latest `suite-*` tag. | The merge base with `main`: work happens on `main`, so the merge base is the pushed commit itself. |
| How a finding is reported | The job fails and opens one issue in this repository. | An issue or a commit status in another repository: that needs a stored token with write access to all repositories, which is a new secret worth stealing. |
| Role check | Runs the script of the `ai` repository on the pushed commits. | A second implementation here. |

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The tiers give a result for a small change (Priority: P1)

A worker changes one line of a Lean file in a project that imports Mathlib and has a warm build cache. The commit tier and the push tier finish within their budgets.

**Independent Test**: `just measure-lean-tiers DIR` on the fixture project and on the contracts repository.

**Acceptance Scenarios**:

1. **Given** a prepared project, **When** the recipe runs, **Then** it prints the median of three runs of each tier and adds six rows to `records/tier-timing.tsv`, and the project's own files are unchanged.
2. **Given** a Lean change whose push check takes longer than 60 seconds and less than the push budget, **When** `just test-push` runs, **Then** it reports the compile result.
3. **Given** a budget that ends, **When** a tier stops, **Then** its line contains `No result`, the elapsed seconds of the step that stopped and the limit, and the tier exits non-zero.

4. **Given** a nested package that locks the repository by git, **When** a module that it imports is pushed, **Then** the tier checks the importers of the repository's own package, names the files of the nested package on a line that begins with `Not checked`, and does not ask for its dependencies.

### User Story 2 - A change of a sealed test is reported at the push (Priority: P1)

A commit in cas-dsl edits a sealed test, removes a row of the expected results or deletes a file. The guard workflow fails and names the file or row, also when the commit was made with `--no-verify`.

**Independent Test**: A temporary repository with a seal, two tables and a tag, and one commit for each kind of change.

### User Story 3 - The removal of a guard is reported (Priority: P1)

A commit removes the guard's caller from cas-dsl, an account setting removes a ruleset, a published suite tag points to another tree, a new suite tag holds fewer rows, or a commit weakens the acceptance program. The hourly watch reports each.

**Independent Test**: The watch on fixture checkouts and fixed API answers, each with one deviation.

### Edge Cases

- A changed file of a nested package is checked in that package, which must then be prepared. Only importing files are left out.
- A Lake configuration file below an excluded directory, such as a test fixture or an archive, does not make that directory a package of the check and does not end the comparison with the base.
- The first push after the caller is added has no earlier suite tag. The check then compares with the state before the push only.
- `github.event.before` is all zeros for a new branch. The check then compares with the latest suite tag only.
- A suite tag that the watch sees for the first time has no pin. The watch records it when it is on `main` and holds every line of the preceding tag, and reports it otherwise.
- GitHub may delay or skip a scheduled run, and it disables schedules after 60 days without activity in the repository. The acceptance command of cas-dsl therefore compares its suite tag with the pins of this repository by itself, at each acceptance run.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `just measure-lean-tiers DIR` MUST time the commit tier and the push tier three times each on a copy of the prepared project `DIR` and MUST record each run in `records/tier-timing.tsv`.
- **FR-002**: The Lean push tier MUST have its own budget, derived from the recorded measurements by the rule above. The commit tier MUST keep 60 seconds.
- **FR-003**: A line that reports an ended budget MUST contain `No result`, the elapsed seconds of the step that stopped, counted from that step's own start, and the limit. It MUST NOT be worded or counted as a pass.
- **FR-004**: `scripts/append_only.py` MUST fail when, between a base revision and `HEAD`, a line of the seal, of the expected results or of the list of passing tests was changed or removed, when a sealed file is missing, or when a sealed file does not have its recorded hash.
- **FR-005**: The reusable workflow `suite-guard.yml` MUST run the append-only check against the state before the push and against the latest `suite-*` tag, and MUST run the role check of the `ai` repository on the pushed commits.
- **FR-006**: The doctor MUST accept `suite-guard.yml` as a reusable workflow of this repository.
- **FR-007**: `watch.yml` MUST compare, every hour, the workflow files of the four repositories, the programs that judge the work in them, their rulesets and the suite tags of cas-dsl with the pins in `pins/`, MUST report a new suite tag that is not on `main` or that lacks a line of the preceding one, and MUST check the roles of all new commits of the four repositories and the append-only property of the suite.
- **FR-008**: Each finding of the watch MUST fail the job and MUST appear in one open issue of this repository; a finding that is already in an open issue MUST NOT open another.
- **FR-009**: A pin MUST change only by a commit in this repository that names the task that changed the guarded object. The one exception is the first sight of a new suite tag that passes its checks, which the watch records itself.
- **FR-010**: The commit tier and the push tier MUST run the declaration linters `simpNF`, `simpComm`, `checkType`, `synTaut`, `unusedHavesSuffices`, `impossibleInstance` and `nonClassInstance` on every changed module that compiled, of a package that depends on Batteries, after the compilation and within the same time limit. An error elsewhere in the build MUST NOT stop them: the tier accepts a change beside an old error, and a fault would pass with it. An introduced finding MUST block. When the time ends before the linters have finished, the line MUST say `No result`. A declaration that carries Batteries' `@[nolint <linter>]` is skipped, because `#lint` has no option against it. Adding that attribute to pass the tier silences QC, which constitution R3 forbids; [#599](https://github.com/dzackgarza/ai-review-ci/issues/599) owns the report of such an attribute by the bypass scan.
- **FR-011**: The Lean tiers MUST check an importing file only when its Lake package takes the changed module from the candidate, that is, when both are in one package, when the lock file of the importer's package names the other package by path, or when the importer's package has no lock file and its Lake file requires packages (the tiers then refuse with the preparation command, as for any unprepared package). They MUST name every importing file that they leave out, or its excluded directory with the number of files, on a line that begins with `Not checked` and gives the reason. A Lake configuration file in an excluded directory MUST NOT change what the tiers check.

## Success Criteria *(mandatory)*

- **SC-001**: Three consecutive runs of each tier on the fixture project give a result, not `No result`.
- **SC-002**: Each of the changes in User Story 2 makes the guard fail with a message that names the file or row.
- **SC-003**: Each of the changes in User Story 3 is reported by the first watch run after it.
- **SC-004**: On the unchanged repositories the watch reports nothing.
- **SC-005**: A staged `simp` lemma that is not in normal form is refused by `just test-commit` on the fixture project within 60 seconds.
- **SC-006**: A push of a library module that a nested package with a git lock imports passes without that package being prepared, and its output names the file that was not checked.

## Already in place

The shared Lean tiers exist, so no task builds them, and their task numbers are not used again.

- **T001**, the commit tier: `test-commit` of `justfiles/lean.just` compiles the staged Lean files and their direct importers through Lake and blocks on introduced errors, `sorry`, deprecated names and linter warnings (`src/ai_review_ci/local_lean.py`).
- **T002**, the push tier: `test-push` of the same file does this for the outgoing files and all their importers.

A consumer delegates to these recipes and has no variables to set for them. A consumer that needs a check of its own adds a private recipe to its justfile and calls it before the delegation.

## Assumptions

- Work in the four repositories happens on `main`.
- Reading rulesets of a public repository needs no permission beyond the job's own token. The list of bypass actors is visible only to an administrator; `protect.py check` of the `ai` repository covers it on the owner's host.
- A linted package locks Batteries at 5bbf09e (2026-11-26) or a later revision, the first one whose `Batteries.Linter` provides `#lint`; the root packages of the three Lean repositories do. With an earlier lock the generated file elaborates only where a changed module imports the frontend of `#lint` another way, as a module that imports Mathlib does; otherwise the tier refuses with `check unavailable` and Lean's message.
