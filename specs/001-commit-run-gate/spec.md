# Feature Specification: Commit gate for an open Spec Kit run

**Feature Branch**: `main`

**Created**: 2026-12-02

**Status**: Draft

**Input**: The owner directed that Git gates the use of the shared Spec Kit workflow, and that the gate tells the agent to follow the workflow when it refuses. The owner's words are in the run's request record, which Git does not track.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A commit with no open run is refused (Priority: P1)

An agent does work in a checkout and never starts a workflow run. When it commits, the shared commit hook refuses the commit and tells the agent to start or recover a run before the work.

**Why this priority**: The workflow rule was prose only, and no program checked it.

**Independent Test**: Run the commit hook in a repository that has no run, and in a repository whose only run is finished. Each time the hook exits with a failure and prints the instruction.

**Acceptance Scenarios**:

1. **Given** a repository with no workflow run, **When** the commit hook runs, **Then** it fails, and its output gives the command that starts a run and the path of the runbook.
2. **Given** a repository whose only run has the status `aborted` or `completed`, **When** the commit hook runs, **Then** it fails with the same output.

---

### User Story 2 - An edit of the workflow definitions needs no run (Priority: P2)

The global instructions say that an edit of the shared workflow definitions or their runbook is not a work assignment under those workflows. A commit in the shared AI configuration repository that changes only files in the workflow definitions directory passes with no run.

**Why this priority**: Without it the gate contradicts a rule of the owner.

**Independent Test**: In a repository at `$HOME/ai` with no run, stage one file under `spec-kit/workflows/` and run the commit hook. It succeeds. Stage a second file outside that directory and run it again. It fails.

**Acceptance Scenarios**:

1. **Given** the repository at `$HOME/ai` with no run and one staged file under `spec-kit/workflows/`, **When** the commit hook runs, **Then** it succeeds.
2. **Given** the same repository with a second staged file outside `spec-kit/workflows/`, **When** the commit hook runs, **Then** it fails.

---

### User Story 3 - A trivial task needs no run (Priority: P2)

The global instructions say that a trivial task takes no run and no reviewer, and they define "trivial". Only the agent can judge that, so the agent declares it: a commit with `SPECKIT_TRIVIAL=1` in its environment passes with no run. The refusal names this declaration.

**Why this priority**: Without it the gate forces a workflow on a one-line edit.

**Independent Test**: Run the commit hook in a repository that has no run. It fails and prints the declaration. Run it again with `SPECKIT_TRIVIAL=1`. It succeeds.

**Acceptance Scenarios**:

1. **Given** a repository with no workflow run, **When** the commit hook runs with `SPECKIT_TRIVIAL=1`, **Then** it succeeds.
2. **Given** the same repository, **When** the commit hook runs with no declaration, **Then** it fails, and its output gives the declaration.

### User Story 4 - A documentation-only change needs no check (Priority: P2)

The global instructions say that a change to documentation only needs no verification. The shared commit and push hooks recognize such a change from its paths and run no check on it.

**Why this priority**: Without it a one-line edit of a Markdown file runs the builds of the repository.

**Independent Test**: In a repository with no run, stage only `.md` files and run the commit hook. It succeeds and does not run `just test-commit`. Stage a source file also and run it again. It fails. Run the push hook on outgoing commits that change only `.md` files. It does not run `just test-push`.

**Acceptance Scenarios**:

1. **Given** only staged `.md` files and no run, **When** the commit hook runs, **Then** it succeeds with no check.
2. **Given** one staged file of another type, or a source file renamed to `.md`, **When** the commit hook runs, **Then** every check applies.
3. **Given** outgoing commits to an existing remote branch that change only `.md` files, **When** the push hook runs, **Then** it succeeds with no check.
4. **Given** one outgoing commit that changes another file, or a new remote branch, **When** the push hook runs, **Then** every check applies.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The shared commit hook MUST fail when the repository's working tree holds no workflow run with a status other than `completed` or `aborted`.
- **FR-002**: On that failure the hook MUST print the reason, the command that starts or recovers a run, the declaration of FR-006, and the path of the workflow runbook.
- **FR-003**: The hook MUST apply FR-001 in every repository where it runs, except as FR-007 states, before the test that decides whether the syntax checks apply.
- **FR-004**: The hook MUST pass FR-001 for a commit in the repository at `$HOME/ai` when every staged path is under `spec-kit/workflows/`.
- **FR-006**: The hook MUST pass FR-001 when the environment of the commit holds `SPECKIT_TRIVIAL=1`.
- **FR-007**: The commit and push hooks MUST run no check, FR-001 included, when every changed path is a `.md` file. A commit or push that a workflow run makes MUST still pass the native workflow guard, and Git LFS MUST still receive each push.
- **FR-005**: The check MUST read the run state from the files of the working tree. It MUST NOT start the Spec Kit command-line program.

## Assumptions

- `speckit-flow list` is the supported listing of runs, but it starts the Spec Kit program once for each run. Measured on 2026-12-02: 0.8 seconds with 1 run and 5.4 seconds with 11 runs. A commit hook cannot carry that cost, so the check reads `state.json`, the file that `speckit-flow` itself reads for a run's inputs.
- Run state is not tracked by Git, so each working tree has its own runs. A linked worktree needs a run of its own.
