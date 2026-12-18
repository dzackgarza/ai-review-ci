# Feature Specification: Doctor reports for a fleet view of QC compliance

**Feature Branch**: `main`
**Created**: 2026-12-17
**Status**: Draft
**Input**: Owner request recorded in `.specify/workflows/runs/343c0e23/request.md`; owning issue [#576](https://github.com/dzackgarza/ai-review-ci/issues/576); installation check: [#580](https://github.com/dzackgarza/ai-review-ci/issues/580)

## Purpose and design rationale

The owner wants to see, for every locally indexed repository, which follow the justfile test pattern
of global QC and which are defective, evade the rules or use a mechanism outside global QC. The
request divides the work: this repository carries the check of one repository (`doctor`); the
coordinator repository loops over its index of clones and stores the doctor's output.

At revision 9569b8d the doctor reports the delegation of `test-commit`, `test-push` and `test-ci`,
the CI workflows and the form of the justfile. It does not report a `test-commit` or `test-push` that delegates to another tier's central recipe, a public recipe that is not a
focused check, hook wiring that does not reach the shared hooks, or that global QC does not govern a
repository (a third-party clone reads as `uninstalled`).

Prior art for the division:

- OpenSSF Scorecard ([README](https://raw.githubusercontent.com/ossf/scorecard/main/README.md), read
  2026-12-17): the single-repository checker holds every check and prints text or `--format=json`; a
  separate fleet runner stores the results.
- Repolinter ([README](https://raw.githubusercontent.com/todogroup/repolinter/main/README.md), read
  2026-12-17): `repolinter lint DIR`, one line per rule, `--format json`.

Decisions and the alternatives that were rejected:

| Rule | Selected | Rejected |
| --- | --- | --- |
| Public recipes | A structural rule: a public recipe declares a parameter. Public is what Just reports as not private. | An allow-list of names (`test-file`, `check-file`): measured on 60 local justfiles, it flags 30, among them one-file test recipes that the `justfile` skill prescribes. A list of lifecycle names: a second list to maintain. Analysis of recipe bodies: a heuristic, which the request excludes. |
| Hook wiring | One comparison: the hook file that Git uses is the shared hook file. | Detection of each hook manager (husky, the pre-commit framework, a local `core.hooksPath`). A reference relative to the doctor's own location: a wheel install has no `repo-hooks/` directory. |
| Exemption | The doctor reports the wiki case and the case of an `origin` outside the `dzackgarza` account, in which the shared hooks do not gate. | A filter in the fleet loop: a copy of this repository's rule in another repository. |
| Installation (#580) | The doctor compares the Git checkout it runs from with that checkout's fetched `origin/main` and reports an error when `HEAD` lacks commits of it, on every target, exempt targets included: a stale installation is a fact about the host, not about the target. Prior art: `git status -sb` and `git rev-list --left-right --count` (ahead and behind against the last-fetched ref, no network); `brew doctor` checks the Git state of its own install in its ordinary report (Homebrew `diagnostic.rb`, `check_git_status`, `check_brew_git_origin`). | A fetch inside the doctor: a network call and a write to the checkout in a diagnostic, and the issue asks for the last-fetched ref. A separate command: the result must show in every doctor run. Dropping the finding on exempt targets: 41 of 125 repositories on bahamut are exempt, and their runs would hide the host's stale installation. |

Measured on bahamut, 2026-12-17, on every `*/justfile` at depth 1 under `~/Dropbox/repos` and
`~/gitclones` (98 that Just parses): the public-recipe rule finds 173 recipes in 27 repositories
(for example `build`, `deploy`, `gh-sync`, `machine`, `test-hosted`). It passes
`test-file file case=""`, `test-skill-cli case=""`, `test-capture test_name`, `test-node node` and every
scaffold justfile of this repository.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A public recipe that is not a focused check is reported (Priority: P1)

A caller runs `ai-review-ci doctor --target DIR --json`. For each recipe of the justfile that an
agent can run and that takes no selector, the report has a finding that names the recipe.

**Why this priority**: The request asks for enforcement of private recipes outside the commit, push
and CI tiers.

**Independent Test**: Run the doctor on a temporary repository installed from a scaffold, with one
recipe added to its justfile.

**Acceptance Scenarios**:

1. **Given** a justfile with a recipe `build` that has a `[doc]` attribute, no `[private]` attribute
   and no parameter, **When** the doctor runs, **Then** `findings` has a `justfile_conformance` error
   whose evidence names `build`.
2. **Given** the same recipe with `[private]`, **When** the doctor runs, **Then** `findings` has no
   such error.
3. **Given** a recipe `test-node node` with a `[doc]` attribute and no `[private]` attribute,
   **When** the doctor runs, **Then** `findings` has no such error for it.
4. **Given** a recipe `_helper` with a `[doc]` attribute, no `[private]` attribute and no parameter,
   **When** the doctor runs, **Then** `findings` has no `justfile_conformance` error that names it.

### User Story 2 - Hook wiring that does not reach the shared hooks is reported (Priority: P1)

The commit and push tiers run only through the shared hooks `repo-hooks/pre-commit` and
`repo-hooks/pre-push`. The doctor reports a repository in which Git would run another hook file, or
none.

**Why this priority**: A repository with correct recipes and no shared hook has no commit or push
tier. The request asks to flag mechanisms outside global QC.

**Independent Test**: Run the doctor on temporary repositories whose `core.hooksPath` names a
directory with links to the shared hooks, an empty directory, and a directory with a hand-written
`pre-commit`.

**Acceptance Scenarios**:

1. **Given** a repository whose `pre-commit` and `pre-push` resolve to the shared hook files of an
   `ai-review-ci` checkout, **When** the doctor runs, **Then** `findings` has no `hooks` error.
2. **Given** a repository whose hooks directory has no `pre-commit` and no `pre-push`, **When** the
   doctor runs, **Then** `findings` has two `hooks` errors, one that names each hook and states that
   the file does not exist.
3. **Given** a repository whose `pre-commit` is a hand-written file and whose `pre-push` is the
   shared hook, **When** the doctor runs, **Then** `findings` has one `hooks` error, which names
   `pre-commit` and gives the resolved path.

### User Story 3 - A repository that global QC does not govern is reported as exempt (Priority: P1)

The doctor reports a third-party clone and a wiki as `exempt`, with the reason and without findings about the repository.

**Why this priority**: Without it, a fleet view flags every third-party clone as defective.

**Independent Test**: Run the doctor on temporary repositories with each kind of `origin`.

**Acceptance Scenarios**:

1. **Given** a repository whose `origin` is `git@github.com:aseprite/aseprite.git`, **When** the
   doctor runs, **Then** `installation_state` is `exempt`, `global_status` is `current`, `exemption`
   states that the origin is outside the `dzackgarza` account, `findings` is empty and the command
   exits with status 0, when the installation is current (FR-008).
2. **Given** a repository whose `origin` ends in `.wiki.git`, **When** the doctor runs, **Then** it
   is `exempt` and `exemption` states that it is a wiki.
3. **Given** a repository with no `origin` remote, **When** the doctor runs, **Then** it is not
   exempt and `exemption` is null.
4. **Given** the exempt repository of scenario 1 and an installed checkout that lacks commits of its
   fetched `origin/main`, **When** the doctor runs, **Then** `installation_state` is `exempt`,
   `exemption` keeps its reason, `findings` holds the `installation` error of FR-008, `global_status`
   is `misconfigured`, the text output prints the exempt line and then the finding, and the command
   exits with status 1.

### User Story 4 - A stale installation of ai-review-ci is reported (Priority: P1)

Every governed repository on a host runs central QC from the installed `ai-review-ci`. When that
install is a Git checkout that does not contain its fetched `origin/main`, every doctor run says so.

**Why this priority**: On bahamut the installed checkout stayed 25 commits behind `origin/main` for
three days and every doctor run reported `current` (#580).

**Independent Test**: Run the doctor from a temporary `ai-review-ci` checkout that is 1 ahead and 2
behind its fetched `origin/main`.

**Acceptance Scenarios**:

1. **Given** that checkout, **When** the doctor runs on any target, **Then** `findings` has one
   `installation` error whose evidence is `installed ai-review-ci checkout PATH does not contain its
   fetched origin/main: 1 ahead, 2 behind`, and `global_status` is `misconfigured`.
2. **Given** a checkout that is only ahead of its fetched `origin/main`, a checkout with no fetched
   `origin/main`, or a wheel install, **When** the doctor runs, **Then** `findings` has no
   `installation` error.

### Edge Cases

- The `ai-review-ci` repository itself: the shared hooks do not gate it; the doctor checks it as any
  repository.
- A recorded fork during a commit or push: the hooks first ask `scripts/qc-fork-snapshot.py` about the
  staged or outgoing candidate. That state exists only during the Git operation; the doctor does not
  read it.
- A target without a justfile: the public-recipe rule reports nothing; the existing finding for a
  missing justfile stays.
- A justfile that Just cannot parse: the public-recipe rule reports one `justfile_conformance` error
  with Just's message.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: For each public recipe of the target's justfile that declares no parameter, the doctor
  MUST report a `justfile_conformance` error whose evidence names the justfile and the recipe. A
  recipe is public when Just reports it as not private: the `private` field of the recipe in
  `just --dump --dump-format json` is false. Just sets that field to true for a recipe with the
  `[private]` attribute and for a recipe whose name starts with `_`. The parameters come from the same
  dump. The rule covers the recipes of the root justfile (the `recipes` object of the dump). It does
  not cover aliases or `mod` submodules. Sources of the rule: `justfile` skill (`dzackgarza/ai`,
  `opencode/skills/justfile/SKILL.md`), *What a public recipe is*: "Its selector is a parameter that
  accepts one file or one exact case ... A recipe that is bound to one small test file, with an
  optional case, has the same property."; and *Internal recipes*: "Use `[private]` or a leading
  underscore to keep the recipe out of `just --list`".
- **FR-002**: For each of `pre-commit` and `pre-push`, the doctor MUST resolve the path that
  `git -C TARGET rev-parse --git-path hooks/NAME` gives, following symbolic links. The hook is the
  shared hook when the resolved file exists, its path ends in `repo-hooks/NAME`, and the directory
  that holds `repo-hooks` is the top level of a Git checkout whose `origin` is the GitHub repository
  `dzackgarza/ai-review-ci` (SSH or HTTPS URL form). Otherwise the doctor MUST report one error on
  the surface `hooks`. The evidence gives the hook name and the resolved path, or states that the
  file does not exist. The rule does not depend on where the doctor is installed.
- **FR-003**: The doctor MUST report `installation_state` `exempt`, a field `exemption` with the
  reason as text, and no findings about the target, when one of these holds, checked in
  this order, as `repo-hooks/qc-exempt.sh` (`qc_should_gate`, revision 9569b8d) checks these two of its cases:
  (a) the name of the target's top-level directory ends in `.wiki`, or the `origin` URL ends in
  `.wiki` or `.wiki.git`; (b) the `origin` URL is not empty and does not contain `dzackgarza/`.
  The other fields of an exempt report are computed as for any target, except `label_alignment`,
  which is `not_applicable`. The `installation` finding of FR-008 is not about the target and stays in
  an exempt report; `global_status` is `misconfigured` with it and `current` without it. For every other target `exemption` is null and the report is as before, with the findings of
  FR-001 and FR-002 added.
- **FR-004**: `ai-review-ci doctor` exits with status 0 for an exempt target with no `installation`
  finding, by the existing rule that it exits 1 only when `global_status` is not `current`. In text
  mode it prints `exempt: PATH (REASON)`, followed by one line `- installation: EVIDENCE` for each
  `installation` finding.
- **FR-005**: The report model, `ai-review-ci doctor-schema` and `schemas/doctor-report.schema.json`
  MUST include the surfaces `hooks` and `installation`, the state `exempt` and the field `exemption`.
- **FR-007**: In `test-commit` and `test-push`, each line of the recipe's dry run that delegates to
  `ai-review-ci/justfiles/NAME.just` MUST name the recipe of its own tier; otherwise the delegation of
  that recipe is reported as not delegating to global QC (existing `justfile_delegation` error).
  Source: the request ("strict commit/push/CI test separation"); contribution audit 1, H1.
- **FR-006**: `README.md` MUST state the three reports and the installation check where it describes the doctor.
- **FR-008**: When the running `ai_review_ci` package lies in a Git checkout whose top level holds
  `src/ai_review_ci`, that checkout has `refs/remotes/origin/main`, and
  `git rev-list --left-right --count HEAD...refs/remotes/origin/main` gives a nonzero behind count,
  the doctor MUST report one error on the surface `installation` with the evidence
  `installed ai-review-ci checkout PATH does not contain its fetched origin/main: A ahead, B behind`
  and the remediation `git -C PATH merge origin/main`. It MUST NOT fetch. A wheel install, a checkout
  with no fetched `origin/main`, and a checkout that is only ahead give no finding. `ai-review-ci install`
  ends with the doctor, so it fails from a stale checkout.

### Key Entities

- **Doctor report**: the existing JSON report of one target, with the added `exemption` field.
- **Finding**: the existing record of one defect: severity, surface, evidence, remediation commands.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A repository with a public recipe that takes no parameter is reported with a finding
  that names the recipe; a repository whose public recipes all take a parameter is not. A recipe that
  Just hides from `just --list` is never reported by this rule.
- **SC-002**: A repository whose commit or push hook is not the shared hook is reported with a
  finding that names the hook; the result is the same from an editable install and from a wheel.
- **SC-003**: A third-party clone and a wiki are reported as exempt and have no findings about the
  repository.
- **SC-004**: A repository freshly installed from each scaffold, with the shared hooks and a current
  installation, is still reported as `compliant`.
- **SC-005**: Run from an installed checkout that lacks commits of its fetched `origin/main`, every
  doctor report, exempt or not, carries the `installation` error that names the checkout and both
  counts.

## Assumptions

- A public recipe that declares a parameter passes FR-001 also when it is not a test. A rule that
  separates such recipes needs an analysis of names or bodies, which the request excludes.
- `doctor-ci` and `check-justfile` are not called by a central justfile or workflow at 9569b8d, and
  `doctor-preflight` does not read conformance or `hooks` findings. The new errors change no CI
  result of a governed repository.
- The tests of the existing "current" cases run in temporary repositories. They get the shared hooks
  through a hooks directory with links to this checkout's `repo-hooks`, as `install-global-hooks`
  makes it.
