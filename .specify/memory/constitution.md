# ai-review-ci Constitution

`ai-review-ci` owns deterministic quality control for the repositories it
governs: the local commit and push gates, the CI and ambient diagnostics, the
focused test runner, the global Git hooks and the installer and doctor that
keep consumers on one contract. This constitution states its principles and
makes the detailed rules in the sources below binding; it does not restate
them.

## Sources

| ID | Source |
| --- | --- |
| [AG] | `AGENTS.md` (Development is the default phase, QC Delegation, Testing Central QC Changes, False-Positive Triage, First-Party Dependencies, Semgrep Findings, Hook and CI boundaries) |
| [CT] | `CONTRIBUTING.md` (development vs stabilization, historical stabilized-phase policy, the authority test, sanctioned exceptions, filing issues) |
| [RM] | `README.md` (QC contract, Global Git hooks, Focused development tests, Hook timing, Pytest timing history, Canonical operations) |
| [ARCH] | `ARCHITECTURE.md` and `docs/architecture/` |
| [S1] | `specs/001-commit-run-gate/spec.md` |
| [SK] | `dzackgarza/ai` `spec-kit/workflows/README.md`, *Constitution defaults* |

## Core Principles

### R1. Development is the default phase

The active objective is the requested capability and its acceptance behavior.
Type, policy, style, complexity and performance findings are evidence for a
later maintenance phase, kept in separate CI artifacts, and never a reason to
interrupt or delay implementation [AG, CT]. Stabilization is an explicit later
action after a frozen baseline; an agent does not promote its own work into it.
CI output is evidence, not a workstream instruction: emitters do not order
agents to pivot, spawn subagents or seek exceptions [AG].

### R2. QC is central; consumers delegate thin gates

Shared diagnostic implementations live here, and this repository is the
authoritative QC implementation. Consumers carry only thin `test-commit`,
`test-push` and `test-ci` recipes that delegate, and every cross-repository
`just -f` call, nested ones included, passes `-d .` so the caller is the
subject [AG]. A wrong-directory defect is fixed centrally first. A change to
gate recipe names, scaffolds, doctor or global hooks is an atomic central and
downstream migration: it is incomplete until every governed default branch
provides the same private gates [AG].

### R3. One rule for every repository; no consumer silencing

A rule is right for all repositories or wrong for all of them. No
repository-writable surface (config key, annotation, threshold, mode,
whitelist, ignore file, naming convention) may make a rule stand down; the
authority test is "after this change, who can make the rule stand down?"
(`POLICY.GLOBAL_QC_AUTHORITY`, `POLICY.NO_QC_SILENCING`) [CT]. The doctor
rejects tracked consumer suppression files [AG, RM]. A sanctioned exception
has the shape of the issue-linked strict `xfail`: owner-granted, enforced by
the runner, checkable, self-expiring, and not grantable by the repository
[CT]. A rule that fires on correct code is a defect in the rule, repaired
here for everyone.

### R4. Strictifying is ordinary work; relaxing is the owner's decision

Making a rule stricter is allowed when a clear architectural remediation
obviates the flagged pattern. Relaxing, narrowing, downgrading or adding a
stand-down condition requires interactive owner work; an issue may report
the problem but does not decide it, and the persuasiveness of an argument is
not evidence [CT].

### R5. Local gates have a time budget, not a list of permitted checks

The commit loop is the fast feedback loop. Any reasonable check may run in
`test-commit` or `test-push` when it passes two tests. It fits the time budget
of the loop. It guides the work: its result tells the agent if the code is
correct, or if it is maintainable and free of slop. A check that fits the budget
but pulls the work toward satisfying the tool fails the second test. Full mypy on
each commit is an example: the agent then adjusts types and does not learn if the
code is correct. No kind of check is permitted or excluded by its name. In this
repository's own `test-commit`, when
a staged path is `scripts/sage-docker`, `scripts/sage-cloud.py`,
`scripts/check_open_run.py`, `repo-hooks/pre-commit` or a test file with the
`host_boundary` marker, it runs `test-host-boundary`, because those tests need
this host's tools and no CI runner has them; the workflow's commit at a task
boundary runs that task's acceptance [AG, AGENTS.global "Git delivery"]. The
pre-commit hook first requires an open Spec Kit run unless
`SPECKIT_TRIVIAL=1` declares a trivial task. A commit or push that changes only
Markdown documents runs no check [S1]. `test-ci` runs full suites
and independent checks, blocks on correctness and retains quality debt;
`ambient` reports whole-tree debt on a schedule [AG, RM]. Every hook run
records its duration and exit code, and a failure to record fails the hook
[AG]. A missing baseline or unresolvable comparison is reported as such,
never as zero findings [RM].

### R6. Central behavior is proved on fixture callers, not by self-scan

Proof of a central QC behavior runs the relevant recipe against repo-owned
canonical bad fixtures in a real temporary caller repository, showing that
the caller's files are scanned and the expected finding is reported. Running
central QC against this repository is not proof, and self-QC findings are
invalid until the target boundary is established. Caller-root fixes start
from a red test whose failure differs from the one produced inside
`justfiles/` [AG].

### R7. Triage findings by whose fact they are

A claimed false positive is first proved not to be a true positive. A fact
about an external framework's dispatch is declared once here (class
mechanisms before name entries); a fact about a downstream repository's own
types is fixed in that repository's boundary. Semgrep rule provenance is
separated from finding ownership before diagnosing wrong-repo scans [AG].

### R8. Issues report observed failures

First-party `git+https://github.com/dzackgarza/...` dependencies are the
house architecture, not defects. An issue against QC names the command, the
output and the downstream symptom, and establishes that the surface is live
[AG]. Issues report problems; they do not prescribe a relaxation [CT].

### R9. Use established tools

Adapt a standard tool rather than reimplementing it: QC tools run with their
own discovery rules and configuration [RM *Bun implementation details*], and
the open simplifications (#566 use Just's own parsed recipes, #567 use uv's
native project requirements) are the recorded direction.

## Engineering defaults particular to this repository

- **E1. Tier 1.** Tier 1 core behavioral acceptance is the Independent Tests
  of the P1 stories in `specs/001-commit-run-gate` and `specs/002-qc-contract`.
- **E2. Feedback loop.** `specs/000-feedback-loop/spec.md` is the one
  specification of the development feedback loop and its timing.
- **E3. Fixtures.** Behavior tests run on fixture caller repositories (R6);
  they do not import a downstream consumer.

## Work order

Select the work unit with itree; its issue holds the plan, tasks, progress
and evidence, and Spec Kit plans and executes it [AG, planning migration].
Records elsewhere (vault cards, `TODO.md`) are migrated into their owning
issues with IDs, order, prerequisites, acceptance criteria and evidence
preserved; an open obligation stays open.

## Governance

This constitution, and the sources it makes binding, supersede conflicting
transient guidance. Amend in place with a version bump: MAJOR when a principle
is removed or reversed, MINOR when one is added or materially expanded, PATCH
for clarifications. A change to R3 or R4 is itself a relaxation and is the
owner's decision.

**Version**: 2.0.0 | **Ratified**: 2026-12-12 | **Last Amended**: 2026-12-24
