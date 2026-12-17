# Implementation Plan: Doctor reports for a fleet view of QC compliance

**Branch**: `main` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md) | **Issue**: dzackgarza/ai-review-ci#576

## Summary

`ai-review-ci doctor` gets three reports: a public recipe that declares no parameter, a hook that
is not the shared hook, and a target that global QC does not govern. All code is in
`src/ai_review_ci/doctor.py`. The tests are in `tests/test_doctor.py`, `tests/test_install.py` and `tests/test_rust_sweep.py`.

## Technical Context

**Language/Version**: Python, the `uv` project of this repository.
**Primary Dependencies**: none added. `just` and `git` are already called by the doctor.
**Storage**: none.
**Testing**: pytest through `just test-file tests/test_doctor.py CASE`. Each test makes a temporary
Git repository and calls `doctor_report` or the `doctor` command, as the existing tests do.
**Target Platform**: Linux hosts and the GitHub Actions runner of this repository.
**Project Type**: command-line tool.
**Performance Goals**, **Constraints**, **Scale/Scope**: not stated by the request.

## Constitution Check

The rule sources are fixed owners, not new policy: the `justfile` skill (public recipe), the shared
hooks in `repo-hooks/` (hook wiring), and `repo-hooks/qc-exempt.sh` (exemption). The plan adds no
option, no configuration and no new command. Pass.

## Design

### Unit 1: public recipe without a parameter (FR-001)

- A function reads `just --justfile FILE --dump --dump-format json` and returns the names of the
  recipes in `recipes` whose `private` is false and whose `parameters` list is empty. When Just
  cannot parse the justfile, `_justfile_conformance_findings` reports one `justfile_conformance`
  error with Just's message (spec, Edge Cases).
- `_justfile_conformance_findings` adds one error for each name. Evidence:
  `JUSTFILE public-recipe-selector: public recipe \`NAME\` declares no parameter`. Remediation text:
  make the recipe `[private]`, or give it a file or case parameter.
- README: one sentence in the doctor section.
- Test: one parametrized case on a scaffold target with one added recipe: `build` (finding that
  names `build`), `[private]` `build`, `test-node node`, `_helper` (no finding for each); one case
  with a justfile that Just cannot parse: exactly one `public-recipe-selector` finding, which holds
  Just's message (the existing `default-recipe` finding also appears).
  The existing test of the six scaffolds (`findings == []`) covers SC-004.
- Existing tests whose fixture justfile has public recipes without a parameter change in the same
  commit, so that each keeps the purpose its name states:
  `test_doctor_justfile_parser_accepts_parameter_defaults_and_recipe_attributes` marks `default`,
  `test-push`, `test-ci` and `ambient` `[private]`;
  `test_doctor_reports_justfile_baseline_violations` marks `test-push` and `test-ci` `[private]`, keeps
  `test-commit` public and adds its `public-recipe-selector` item to the expected list, in the order
  the implementation reports findings;
  `test_check_justfile_cli_reports_baseline_violations` marks `test-commit`, `test-push` and `test-ci`
  `[private]` (it asserts only `default-recipe`);
  `test_doctor_accepts_doc_attributes_in_a_justfile_the_comment_hook_accepts` marks `default`,
  `test-commit`, `test-ci` and `ambient` `[private]`, keeps `test-push` public, and asserts that the
  findings are exactly one `public-recipe-selector` item for `test-push` and no `public-recipe-doc`
  item, with the status that this gives, so that it still proves that `[no-cd]` followed by
  `[doc('... # ...')]` counts as a doc attribute. Before the commit, `just test-file tests/test_doctor.py`
  and `just test-file tests/test_rust_sweep.py` show every other fixture that the rule changes; each
  gets the same treatment.

### Unit 2: hook wiring (FR-002)

- A function takes the target root. For `pre-commit` and `pre-push` it resolves
  `git -C ROOT rev-parse --git-path hooks/NAME` (relative paths are relative to ROOT) through
  symbolic links. The hook is shared when the file exists, its parent directory is named
  `repo-hooks`, `git -C PARENT/.. rev-parse --show-toplevel` is that directory, and the existing
  `_github_repo` gives `dzackgarza/ai-review-ci` for that checkout's `origin`.
- `FindingSurface` gets `hooks`. `_findings` adds one error for each hook that is not shared.
  Evidence: `pre-commit hook resolves to PATH, which is not a shared ai-review-ci hook` or
  `pre-commit hook PATH does not exist`. Remediation text: `GIT_GLOBAL_HOOKS_DIR=~/.config/git/hooks
  just -f ~/ai-review-ci/justfile install-global-hooks`.
- `schemas/doctor-report.schema.json` is written again from `ai-review-ci doctor-schema`.
- README: one sentence.
- Existing tests that expect a compliant target: `create_target` in `tests/test_doctor.py` sets
  `core.hooksPath` of the temporary repository to `ROOT/repo-hooks`, where `ROOT` is the checkout
  under test. Its `origin` is `dzackgarza/ai-review-ci` on a developer clone and on the Actions
  runner (`actions/checkout`). `tests/test_install.py` `_git_repo` does the same, because
  `ai-review-ci install` ends with the doctor as its proof. `tests/test_rust_sweep.py` `_init_git_repo`
  does the same, because two of its tests assert `global_status == "current"`.
- Tests: (a) `core.hooksPath` set to an empty directory: two `hooks` errors that say the file does
  not exist, state `noncompliant`; (b) a hooks directory with its own `pre-commit` file and a `pre-push` link to
  `ROOT/repo-hooks/pre-push`: one error, for `pre-commit`, that gives the resolved path (spec, User
  Story 2, scenario 3); (c) a hooks directory whose two entries are
  symbolic links to `ROOT/repo-hooks/pre-commit` and `pre-push`: no `hooks` finding.

### Unit 3: exemption (FR-003, FR-004, FR-005, FR-006)

- A function takes the target root and returns the reason text or `None`, in the order of
  `qc_should_gate`: (a) the name of the root directory ends in `.wiki`, or `origin` ends in `.wiki`
  or `.wiki.git`: `wiki repository`; (b) `origin` is not empty and does not contain `dzackgarza/`:
  `origin is not under the dzackgarza account`; (c) `git config --get ai-review-ci.upstream-owner`
  gives a value that is not `none`, empty or `dzackgarza`, and `just --show test-commit` and
  `just --show test-push` both fail while `just --summary` succeeds: `fork of OWNER with no local QC
  gate recipes`. A fork whose justfile Just cannot parse is not exempt, as in `qc_has_gate_recipes`
  ([debt.md](debt.md) D4). A fork with no justfile is exempt, as in the hook.
- `doctor_report`: for an exempt target the findings are empty, `installation_state` is `exempt`,
  `global_status` is `current`, and `label_alignment` is `not_applicable` without a call to GitHub.
  `InstallationState` gets `exempt`. `DoctorReport` gets `exemption: str | None`.
- `doctor` text mode prints `exempt: PATH (REASON)` for an exempt target. The exit status follows
  `global_status` as today, so it is 0.
- The schema file and `schemas/examples/doctor-report-current-python.json` are written again
  (`uv run python -m tests.test_doctor` writes the example).
- README: the doctor section names the state `exempt` and its three cases.
- Tests: one parametrized case for the exempt targets (third-party `origin`; directory name
  `x.wiki`; `origin` that ends in `.wiki.git`; recorded third-party owner with no gate recipe) that
  asserts state, status, reason and empty findings; one parametrized case for targets that are not
  exempt (no `origin`; `origin` under `dzackgarza/` with no recorded owner; recorded third-party
  owner with a `test-commit` recipe; recorded third-party owner with a justfile that Just cannot
  parse) that asserts `exemption is None` and a state other than `exempt`; one case that runs the
  `doctor` command on an exempt target and asserts exit status 0 and the text line.

## Execution order

The units land in the order 1, 2, 3. Each changes `doctor.py`, `tests/test_doctor.py` and
`README.md`, so they are sequential. No unit needs a later unit.

| Unit | Callers and checks | Provider of each capability |
| --- | --- | --- |
| 1 | `doctor`, `doctor-ci`, `check-justfile`, `install` proof; scaffold tests; the fixture tests named in Unit 1 | `just --dump --dump-format json` (installed Just; the doctor already calls `just`). The six scaffolds have no public recipe without a parameter (measured in specification review 2). |
| 2 | Same callers; every test that expects `compliant` or `current` | `repo-hooks/pre-commit` and `pre-push` exist in this checkout; `_github_repo` exists; the fixture changes in `tests/test_doctor.py` (`create_target`), `tests/test_install.py` (`_git_repo`) and `tests/test_rust_sweep.py` (`_init_git_repo`) land in the same commit as the check. |
| 3 | Same callers; schema test; golden example test | `_remote`, `_justfile_path` exist; the schema and example are written in the same commit. |

`doctor-preflight` does not call `doctor_report`, and no central justfile or workflow calls
`doctor-ci` or `check-justfile`, so no commit, push or CI tier changes its result.

After Unit 2, `ai-review-ci install` fails its final proof on a machine that has not run
`install-global-hooks`. That is the report the request asks for; the README states it.

## Project Structure

```text
src/ai_review_ci/doctor.py
schemas/doctor-report.schema.json
schemas/examples/doctor-report-current-python.json
tests/test_doctor.py
tests/test_install.py
tests/test_rust_sweep.py
README.md
justfile
```
