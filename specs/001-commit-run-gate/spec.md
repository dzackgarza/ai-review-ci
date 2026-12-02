# Feature Specification: Commit gate for an open Spec Kit run

**Feature Branch**: `main`

**Created**: 2026-12-02

**Status**: Draft

**Input**: The owner directed that Git gates the use of the shared Spec Kit workflow, and that the gate tells the agent to follow the workflow when it refuses. The owner's words are in the run's request record, which Git does not track.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A commit with no open run is refused (Priority: P1)

An agent does work in a checkout and never starts a workflow run. When it commits, the shared commit hook refuses the commit and tells the agent to start or recover a run before the work.

**Why this priority**: On 2026-12-02 a session made about 20 commits and 18 self-written reviews with no run. The workflow rule was prose only, and no program checked it.

**Independent Test**: Run the commit hook in a repository that has no run, and in a repository whose only run is finished. Each time the hook exits with a failure and prints the instruction.

**Acceptance Scenarios**:

1. **Given** a repository with no workflow run, **When** the commit hook runs, **Then** it fails, and its output gives the command that starts a run and the path of the runbook.
2. **Given** a repository whose only run has the status `aborted` or `completed`, **When** the commit hook runs, **Then** it fails with the same output.

---

### User Story 2 - A commit with an open run shows the open runs (Priority: P2)

An agent commits in a checkout that has an open run. The hook prints each open run, then does its other checks. The agent sees the work unit that each open run belongs to. If no listed run is for its work, the list shows that.

**Why this priority**: A checkout can hold an open run of a different work unit. The 2026-12-02 checkout held one. The list makes the mismatch visible at each commit.

**Independent Test**: Start a run in a repository, then run the commit hook. The hook succeeds and its output gives the run's identifier, workflow, work unit and current stage.

**Acceptance Scenarios**:

1. **Given** a repository with one run paused at `intake`, **When** the commit hook runs, **Then** it succeeds and prints that run's identifier, workflow, work unit and stage.

---

### User Story 3 - An edit of the workflow definitions needs no run (Priority: P3)

The global instructions say that an edit of the shared workflow definitions or their runbook is not a work assignment under those workflows. A commit in the shared AI configuration repository that changes only files in the workflow definitions directory passes with no run.

**Why this priority**: Without it the gate contradicts a rule of the owner.

**Independent Test**: In a repository at `$HOME/ai` with no run, stage one file under `spec-kit/workflows/` and run the commit hook. It succeeds. Stage a second file outside that directory and run it again. It fails.

**Acceptance Scenarios**:

1. **Given** the repository at `$HOME/ai` with no run and one staged file under `spec-kit/workflows/`, **When** the commit hook runs, **Then** it succeeds.
2. **Given** the same repository with a second staged file outside `spec-kit/workflows/`, **When** the commit hook runs, **Then** it fails.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The shared commit hook MUST fail when the repository's working tree holds no workflow run with a status other than `completed` or `aborted`.
- **FR-002**: On that failure the hook MUST print the reason, the command that starts or recovers a run, and the path of the workflow runbook.
- **FR-003**: When one or more such runs exist, the hook MUST print the identifier, workflow, work unit and current stage of each, and then do its other checks.
- **FR-004**: The hook MUST apply FR-001 in every repository where it runs, before the test that decides whether the syntax checks apply.
- **FR-005**: The hook MUST pass FR-001 for a commit in the repository at `$HOME/ai` when every staged path is under `spec-kit/workflows/`.
- **FR-006**: The check MUST read the run state from the files of the working tree. It MUST NOT start the Spec Kit command-line program.

### Key Entities

- **Workflow run**: One run of a shared Spec Kit workflow. Spec Kit stores it at `.specify/workflows/runs/<run id>/state.json` in the working tree. The file gives the status, the workflow, the current stage and the work unit.
- **Open run**: A workflow run with a status other than `completed` or `aborted`. `speckit-flow start` uses the same two statuses to decide that a run is finished.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A commit in a working tree with no open run fails in each acceptance scenario of User Story 1.
- **SC-002**: The check adds less than 0.2 seconds to a commit in a working tree that holds 11 runs.

## Assumptions

- `speckit-flow list` is the supported listing of runs, but it starts the Spec Kit program once for each run. Measured on 2026-12-02: 0.8 seconds with 1 run and 5.4 seconds with 11 runs. A commit hook cannot carry that cost, so the check reads `state.json`, the file that `speckit-flow` itself reads for a run's inputs.
- Run state is not tracked by Git, so each working tree has its own runs. A linked worktree needs a run of its own.
