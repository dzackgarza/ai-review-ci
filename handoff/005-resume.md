# Resume: specs/005-lean-tiers-and-suite-guard (T009, T004, T005)

State of 2026-12-24. This branch was committed with `--no-verify` to save state. Nothing on it is on `main`, and no task is ticked in `tasks.md`. The owner paused this work.

| Commit | Content | State |
| --- | --- | --- |
| 8fabfeb | T009, declaration linters in the shared Lean tiers | code complete; ready for the remaining gates |
| 83a94ac | T004, append-only check and reusable suite guard | code complete; waits for dzackgarza/ai#201 T005 (`check_role_diff.py`) |
| ad339e9 | T005, hourly watch | code complete; waits for T004 and dzackgarza/ai#201 T006 (`protect.py`) |

The base is `main` at bd1a2d9. The three commits were tested before they were put together, on f73a7dc. On this branch only this was checked: the patches apply, Python compiles and `just` reads the justfile. The one conflict, in `justfile`, was two recipes added at the same place; both are kept.

## T009

Passed, on f73a7dc plus the change:

- `just _accept-005-v1-2b`: status 0 (7 unmarked cases, 37 cases of `lean_boundary or mathlib_boundary`).
- `tests/test_timing_history.py`, `tests/test_measure_lean_tiers.py`, `tests/test_declaration_lint.py`: 19 passed, 2 expected failures.
- Design review 2 `accepted`; specification review 2 `aligned`. The one correction that review 2 asked for in `records/v1.2.md` is in 8fabfeb.

Not run or not finished: the artifact analysis (stopped before it gave a result), the hooks of a commit and a push, the full suite, the independent review of the code, and CI on `main`.

Next step:

1. `git fetch origin && git switch -c land-t009 origin/main && git cherry-pick -n 8fabfeb`. Leave T004, T005 and `handoff/` out.
2. `ELAN_TOOLCHAIN=leanprover/lean4:v4.38.0-rc2 just _accept-005-v1-2b`. Expected: status 0. If a test fails, repair the code, not the test.
3. Take the change through speckit-flow for `specs/005-lean-tiers-and-suite-guard:T009`, from the artifact analysis on, with T009 ticked in `tasks.md` in the same commit. Its message is that of 8fabfeb without "Work in progress" and the paragraph "Not landed".
4. If the push ends with `No result: Lean`, set `AI_REVIEW_CI_LOCAL_BUDGET=400` for that push: the tests and the Lean step share one deadline (#601). This keeps every check.
5. When it is on `main`, lean-categories T024 can go on.

## T004 and T005

T004
- `just test-file tests/test_append_only.py`: 8 passed.
- `just test-file tests/test_doctor.py`: 63 passed, 1 deselected (new case: a suite-guard caller pinned to a commit is `current`; without the input `green` it is `misconfigured`).
- `just test-file tests/test_install.py test_every_workflow_passes_actionlint`: 1 passed; `.venv/bin/actionlint` on suite-guard.yml: 0 (shellcheck is not installed, so the shell bodies are unchecked).
- append_only.py error paths by hand: all-zero base, empty base, malformed seal line -> status 2 with a message; no suite files at either revision -> `append-only: 0 sealed files, 0 expected rows, 0 green rows`, status 0.
T005
- `just test-file tests/test_watch.py`: 14 passed in about 19 s.
- The fixed answers of the test server (list/get ruleset, list/create issue, 404) validated with jsonschema against GitHub's OpenAPI description api.github.com.json 1.1.4 (sha256 4dce9e17...); a wrong enforcement value is rejected by the same validation.
- Real runs (dry-run only): `python3 scripts/watch.py all --dry-run` prints `callers: 4 repositories, 0 findings`, `rulesets: 4 repositories, 0 findings`, `suites: 0 tags, 0 findings`, then `watch: no role check: .../ai/spec-kit/workflows/check_role_diff.py does not exist`, status 2 (the program is not on main of dzackgarza/ai, 2a8371d1). With `--checkout ai=<directory with the stand-in>` the fourth line is `history: 4 repositories, 0 findings`, status 0.
- Spot check on a scratch clone of lean-cas-dsl-leaves with one workflow deleted and one changed: `workflow missing: ...ci.yml`, `workflow changed: ...issue-completion.yml`, status 1.
- `just test-commit` on both tasks staged together: 0 defects; `scripts/check_staged_comments.py`: 0; actionlint on watch.yml: 0.
- Not run: the full test suite; `tests/test_justfiles.py` as a whole exceeds the 60 s bound of `just test-file` (status 124, no result); its one case that lists this repository's recipes passes.

### Must be run again once check_role_diff.py and protect.py are on main of dzackgarza/ai
1. `git -C ~/ai fetch origin`, then `just test-file tests/test_watch.py`. The fixture takes `spec-kit/workflows/*.py` and `*.toml` from `origin/main` of `~/ai` as soon as `check_role_diff.py` is there, and the stand-in (constants ROLE_CHECK and ROLES in the test file) otherwise, as on CI runners. Cases that then run the real program: `test_a_commit_outside_its_role_is_reported`, `test_a_sealed_line_changed_since_a_suite_tag_is_reported`, `test_unchanged_repositories_have_no_finding`, `test_a_second_run_with_the_same_finding_opens_no_second_issue`. They expect the full commit id, one line for each path in path order, on standard error with status 1. `ROLE_FINDING` in scripts/watch.py accepts only the three recorded message forms; any other line with status 1 ends the watch with status 2.
2. `python3 scripts/watch.py history --dry-run` and `all --dry-run` for real (expected: the Accept block of T005; if cas-dsl has a suite tag by then, `new suite tag: <tag>` and `suites: 1 tags, 0 findings`).
3. `bash t005-write-pins.sh` in the checkout (needs `~/ai/spec-kit/workflows/protect.py`; `AI=DIR` names another checkout). Today `pins/rulesets.json` is `[]`, because the four repositories have no ruleset; `pins/history.tsv` and `pins/workflows.tsv` hold the commits and hashes of 2026-12-24 and move with every commit in the four repositories. Check the real form of `protect.py export` against `compared()` in watch.py: it reads `repository`, `name`, `target`, `enforcement`, `conditions`, `rules`; a missing key counts as null, the rules are compared without their order.
4. suite-guard.yml, step "Roles of the pushed commits": first proved by a real run of a caller (cas-dsl).
5. watch.yml has never run: `gh workflow run watch.yml` after the push, as the Accept block says.

### Landing commands
T004 (prerequisite ai#201 T005), in the checkout of the landing run at main:
    git cherry-pick -n 83a94ac
    just test-file tests/test_append_only.py
    just test-file tests/test_doctor.py
    just test-file tests/test_install.py test_every_workflow_passes_actionlint
    tick T004 in specs/005-lean-tiers-and-suite-guard/tasks.md; commit with the message of 83a94ac
T005 (prerequisites T004 and ai 050 T006):
    git cherry-pick -n ad339e9
    git -C ~/ai fetch origin && bash handoff/t005-write-pins.sh && git add pins
    just _accept-005-v1-1b
    gh api --method POST repos/dzackgarza/ai-review-ci/labels -f name=suite-guard -f color=b60205
    tick T005; commit with the message of ad339e9; push; gh workflow run watch.yml
The label `suite-guard` does not exist in ai-review-ci today (GET labels/suite-guard: 404). Whether GitHub creates it when the job's token opens the first issue was not tested, since no issue may be opened; the POST above removes the question.

### Decisions taken from the specification, and corrections to the records
- watch.yml pushes the commits `Pin <tag> [skip ci]` (`git push origin "HEAD:$GITHUB_REF"`, also after a failed watch step). The record gives the job `contents: write` for the pin and names no push; without one the pin would be lost with the runner. Smallest correction of record v1.1 T005 step 4: add "and pushes the pin commits".
- watch.yml has `concurrency: group: watch`, so two runs cannot open the same issue twice.
- The watch resolves `refs/heads/main` and `refs/tags/suite-*` to commit ids and passes ids to both programs; a tag named `main` in a guarded repository cannot redirect it.
- Errors of the watch (failed command, unreadable pin, missing program, a pin row that names a fifth repository, status 1 of a program without a known message) are status 2, never zero findings.
- `suites`: the messages of append_only.py follow the finding as detail lines; they are printed and put into the issue body, and are not counted or reported as findings of their own. `history`: each message is a finding.
- Issue title: the finding with runs of white space collapsed (rows of the expected table contain tabs) and cut to 256 characters; the body holds the full finding, its detail lines and the run's address. Issues are searched and opened in `$GITHUB_REPOSITORY`.
- `rulesets`: a live ruleset without a pin is no finding (the record names only `changed` and `missing`).
- The suite paths of cas-dsl are constants of the watch: `tests/sealed.sha256`, `tests/expected.tsv`, `tests/green.txt`.
- suite-guard.yml: for a new branch (`github.event.before` all zeros) the role check runs on `origin/<default branch>..<pushed commit>`; the record gives no range for that case.
- append_only.py: findings on standard output with status 1; status 2 for a comparison that could not be made.
- The doctor case and the watch tests use a local TLS host that answers GitHub's REST operations from fixed data (gh: GH_HOST, GH_ENTERPRISE_TOKEN, SSL_CERT_FILE).

## Other paused work

- The branch `handoff/ai-review-ci` holds the red tests of #594 and the patches of T010 (correction), T011 and T012; see its `handoff/README.md`.
- T006 waits for dzackgarza/cas-dsl#2 T201, the T010 correction for dzackgarza/ai#204, T012 for dzackgarza/ai#194.
- Open defects found on the way: #595, #599, #600, #601.
