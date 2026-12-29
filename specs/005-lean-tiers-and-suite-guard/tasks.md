<!-- GENERATED FROM plan.json — DO NOT EDIT -->

# Tasks for Lean check tiers and suite guard (dzackgarza/ai-review-ci#589)

- **Feature:** `005-lean-tiers-and-suite-guard`
- **Workflow:** `owner-sdd`

## Milestone v1.1a: The Lean tiers finish on a project that imports Mathlib
- **Deliverable:** A recipe that times both local tiers on a prepared Lean project, its recorded measurements, and a push budget derived from them.
- **Inspect:** `just measure-lean-tiers tests/fixtures/mathlib-project prints both medians and the push budget; records/tier-timing.tsv holds every run; `just _accept-005-v1-1a` ends with the T013 test run with -rP, which shows a staged slow Lean file refused with its No result: Lean line. A person can judge whether the waiting time at a push is acceptable, and that an unfinished check does not pass`
- **Acceptance:** `just _accept-005-v1-1a`
- **Budget:** 5h

### U01 (T003) — 3h [frontier]
Paths: scripts/measure_lean_tiers.py, justfile, justfiles/lean.just, src/ai_review_ci/local_feedback.py, tests/fixtures/mathlib-project/**, tests/test_measure_lean_tiers.py, tests/test_local_feedback.py, records/tier-timing.tsv, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [x] T003 Measure the Lean commit and push tiers and set the push budget. Role: integration. Agent: frontier. Proves: a one-line Lean change gets a real answer from both tiers. Full text: [records/v1.1.md](records/v1.1.md), section T003. *(after: dzackgarza/lean-cas-dsl-leaf-contracts#16:T020, dzackgarza/ai#201:T008)*
  - Acceptance: ```console
$ just test-file tests/test_measure_lean_tiers.py
...
$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?
commit tier: 3 runs, median <s> s; push tier: 3 runs, median <s> s; push budget by the rule: <n> s
0
$ grep mathlib-project records/tier-timing.tsv | cut -f7 | sort -u
result
```
The numbers are those of the measured host. `git status --short tests/fixtures/mathlib-project` prints nothing after the measurement.

### U02 (T011) — 1h [frontier]
Paths: scripts/measure_lean_tiers.py, tests/test_measure_lean_tiers.py, tests/test_local_feedback.py, records/tier-timing.tsv, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/records/v1.1.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [x] T011 Correct T003 after its contribution review. Role: correction. Agent: frontier. Proves: the timing script uses the repository's import graph and reports its own failures, and the elapsed time of a No result line is that of the test file that stopped. Full text: [records/v1.1.md](records/v1.1.md), section T011. *(after: T003)*
  - Acceptance: ```console
$ just test-file tests/test_measure_lean_tiers.py
...
$ just test-file tests/test_local_feedback.py
...
$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?
commit tier: 3 runs, median <s> s; push tier: 3 runs, median <s> s; push budget by the rule: <n> s
0
```
The numbers are those of the measured host.

### U03 (T013) — 1h [frontier]
Paths: src/ai_review_ci/local_lean.py, tests/test_local_lean.py, justfile, README.md, records/tier-timing.tsv, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/records/v1.1.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [x] T013 An unfinished Lean step refuses the change. Role: correction. Agent: frontier. Proves: a commit or push whose Lean step ends without a result is refused, as every other step without a result is. Full text: [records/v1.1.md](records/v1.1.md), section T013. *(after: T011)*
  - Acceptance: ```console
$ just _prepare-test
...
$ uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q tests/test_local_lean.py -m lean_boundary -k "slow_build or held"; echo $?
...
0
$ grep -c "the Lean step refuses the change" README.md
1
```

## Milestone v1.2a: A nested package does not stop the check of its repository
- **Deliverable:** Local Lean tiers that check the importing files that see a change, and print the name of every importing file that they leave out with the reason.
- **Inspect:** ``just _accept-005-v1-2a` prints the output of a push in a repository with a nested package that locks it by git. It has one line that begins with `Not checked`. A person can judge from the line whether something was left out that should have been checked`
- **Acceptance:** `just _accept-005-v1-2a`
- **Budget:** 2h

### U04 (T010) — 2h [frontier]
Paths: src/ai_review_ci/local_lean.py, justfile, tests/test_local_lean.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [x] T010 Check an importing file only where it can see the change, and name the others. Role: integration. Agent: frontier. Proves: a nested package that reads a published revision of the repository does not stop the check of the repository, and nothing is left out silently. Full text: [records/v1.2.md](records/v1.2.md), section T010. *(after: T013)*
  - Acceptance: ```console
$ just _prepare-test
...
$ uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q tests/test_local_lean.py -m lean_boundary; echo $?
...
0
$ grep -c "Not checked" README.md
1
```
The effect on the real repository is an acceptance item of `lean-categories` 010 T042, whose push of milestone size needs the built library.

## Milestone v1.2b: The commit tier refuses faults of finished declarations
- **Deliverable:** Local Lean tiers that also run the linters for finished declarations on the changed modules, with new measurements of both tiers.
- **Inspect:** `a staged simp lemma that is not in normal form is refused with a line that names it, and `just test-file tests/test_declaration_lint.py` shows the cases; records/tier-timing.tsv has the times of both tiers with the linters. A person can judge whether the line says enough to correct the lemma`
- **Acceptance:** `just _accept-005-v1-2b`
- **Budget:** 2h

### U05 (T009) — 2h [frontier]
Paths: src/ai_review_ci/local_lean.py, scripts/measure_lean_tiers.py, justfile, justfiles/lean.just, pyproject.toml, tests/test_local_lean.py, tests/test_declaration_lint.py, tests/test_measure_lean_tiers.py, records/tier-timing.tsv, README.md, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [ ] T009 Run the declaration linters on the changed modules. Role: integration. Agent: frontier. Proves: a declaration with a known fault does not reach a later task. Full text: [records/v1.2.md](records/v1.2.md), section T009. *(after: T003, T013)*
  - Acceptance: ```console
$ just test-file tests/test_declaration_lint.py; echo $?
...
0
$ just test-marked "lean_boundary or mathlib_boundary" tests/test_local_lean.py tests/test_declaration_lint.py; echo $?
...
0
$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?
3 runs: commit tier median <s> s, push tier median <s> s; push budget <n> s
0
```
The median of the commit tier is below 60 seconds.

## Milestone v1.1b: Changes of a sealed suite and of its guards are reported
- **Deliverable:** A reusable workflow that fails when a sealed test changes, and an hourly watch that reports a changed guard, ruleset, suite tag or role violation in the four repositories.
- **Inspect:** `python3 scripts/watch.py all --dry-run prints one line for each check; the run list of the workflow watch shows an hourly run. A person can judge from the lines whether a way to weaken a sealed test is missing`
- **Acceptance:** `just _accept-005-v1-1b`
- **Budget:** 7h

### U06 (T004) — 3h [frontier]
Paths: scripts/append_only.py, .github/workflows/suite-guard.yml, src/ai_review_ci/doctor.py, pyproject.toml, tests/test_append_only.py, tests/test_doctor.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [ ] T004 Add the append-only check and the reusable suite guard. Role: integration. Agent: frontier. Proves: an edited or deleted sealed test is reported even when the local hooks were skipped. Full text: [records/v1.1.md](records/v1.1.md), section T004. *(after: dzackgarza/ai#201:T005)*
  - Acceptance: ```console
$ just test-file tests/test_append_only.py
...
8 passed in ...
$ just test-file tests/test_doctor.py
...
```
Both commands exit 0.

### U07 (T005) — 4h [frontier]
Paths: scripts/watch.py, .github/workflows/watch.yml, pins/*, tests/test_watch.py, justfile, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [ ] T005 Watch guards, rulesets, suite tags and roles from a schedule. Role: integration. Agent: frontier. Proves: removing a guard in one repository is reported from another. Full text: [records/v1.1.md](records/v1.1.md), section T005. *(after: T004, dzackgarza/ai#201:T006)*
  - Acceptance: ```console
$ just test-file tests/test_watch.py
...
14 passed in ...
$ python3 scripts/watch.py all --dry-run; echo $?
callers: 4 repositories, 0 findings
rulesets: 4 repositories, 0 findings
suites: 0 tags, 0 findings
history: 4 repositories, 0 findings
0
```
After the push, `gh workflow run watch.yml` starts a run that ends with success.

## Milestone v1.2c: The guard files of all four repositories and the first judging programs are pinned
- **Deliverable:** A pin for every workflow file of the four repositories, the new continuous-integration and guard callers of cas-dsl included, and for the four programs with which cas-dsl judges its tests and its kernel.
- **Inspect:** `cut -f1,2 pins/workflows.tsv lists cas-dsl .github/workflows/ci.yml and cas-dsl .github/workflows/suite-guard.yml, and further cas-dsl AxiomAudit.lean, scripts/check_corpus.py, scripts/check_kernel_generic.py and scripts/run_corpus.py; the latest run of the workflow watch is green. A person can compare the list with the directories .github/workflows of the four repositories and see that no workflow file is missing`
- **Acceptance:** `just _watch-dry-run`
- **Budget:** 1h

### U08 (T006) — 1h [weaker]
Paths: pins/workflows.tsv, pins/suites.tsv, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [ ] T006 Pin the workflow files and the judging programs of cas-dsl. Role: integration. Agent: weaker. Proves: from now on a weakened workflow or judging program is reported within the watch interval. Full text: [records/v1.2.md](records/v1.2.md), section T006. *(after: T005, dzackgarza/cas-dsl#2:T201)*
  - Acceptance: ```console
$ grep -vc '	.github/workflows/' pins/workflows.tsv
4
$ python3 scripts/watch.py all --dry-run; echo $?
callers: 4 repositories, 0 findings
rulesets: 4 repositories, 0 findings
suites: 1 tags, 0 findings
history: 4 repositories, 0 findings
0
```

## Milestone v1.13: The programs that judge cas-dsl are pinned outside it
- **Deliverable:** A pin for each program with which cas-dsl accepts its own work and for the role table and role check of the ai repository, so that a commit that weakens one of them is reported within the watch interval.
- **Inspect:** `cut -f1,2 pins/workflows.tsv lists cas-dsl scripts/accept.py, cas-dsl scripts/check_kernel_generic.py and ai spec-kit/workflows/roles.toml among other files; the latest run of the workflow watch is green. A person can compare the list with the programs that the recipe accept of cas-dsl runs and judge whether one is missing`
- **Acceptance:** `just _watch-dry-run`
- **Budget:** 1h

### U09 (T007) — 1h [weaker]
Paths: pins/workflows.tsv, scripts/watch.py, tests/test_watch.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
- [ ] T007 Pin the acceptance programs of cas-dsl and the role table. Role: integration. Agent: weaker. Proves: a weakened acceptance program is reported from another repository. Full text: [records/v1.13.md](records/v1.13.md), section T007. *(after: T006, dzackgarza/cas-dsl#2:T333)*
  - Acceptance: ```console
$ just test-file tests/test_watch.py
...
15 passed in ...
$ grep -c '^cas-dsl	scripts/' pins/workflows.tsv
5
$ python3 scripts/watch.py callers --dry-run; echo $?
callers: 5 repositories, 0 findings
0
```
In a clone of cas-dsl in which one line of `scripts/accept.py` is changed and committed, `python3 scripts/watch.py callers --dry-run --checkout cas-dsl=DIR` prints `pinned file changed: cas-dsl/scripts/accept.py` and exits with 1.

## Milestone v1.16b: The program that shows an unchanged kernel is pinned
- **Deliverable:** A pin for the program with which cas-dsl shows that its kernel and its contract library did not change.
- **Inspect:** `grep check_frozen pins/workflows.tsv prints one row; the latest run of the workflow watch is green. A person can open scripts/check_frozen.py of cas-dsl at main and judge whether it compares every kernel file`
- **Acceptance:** `just _watch-dry-run`
- **Budget:** 1h

### U10 (T008) — 1h [weaker]
Paths: pins/workflows.tsv, specs/005-lean-tiers-and-suite-guard/tasks.md
- [ ] T008 Pin the comparison of the kernel with its frozen tag. Role: integration. Agent: weaker. Proves: the claim that the kernel did not change does not rest on a program that a later commit can weaken. Full text: [records/v1.16.md](records/v1.16.md), section T008. *(after: T007, dzackgarza/cas-dsl#2:T220)*
  - Acceptance: ```console
$ grep -c 'scripts/check_frozen.py' pins/workflows.tsv
1
$ python3 scripts/watch.py callers --dry-run; echo $?
callers: 5 repositories, 0 findings
0
```
