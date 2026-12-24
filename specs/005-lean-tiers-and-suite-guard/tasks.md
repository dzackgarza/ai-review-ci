# Tasks for [Lean check tiers and suite guard](https://github.com/dzackgarza/ai-review-ci/issues/589)

The tasks below are the authority for the work of this feature. The first list was rendered from the records in [records/](records/), which hold the full text of each task. Boxes and evidence are changed by the workflow only; ids are never reused. The [roadmap](https://github.com/dzackgarza/cas-dsl/blob/main/specs/001-categorical-research-language/roadmap.md) lists the milestones of all versions, and [plan/milestones.tsv](https://github.com/dzackgarza/cas-dsl/blob/main/specs/001-categorical-research-language/plan/milestones.tsv) has one row for each milestone with its title, its features and its task counts. The repository is pushed after the last task of each `## Milestone` section, when `just test-push` has passed, and at no other point.

<!-- itree-task-document:v1:start -->
## Milestone v1.1a: The Lean tiers finish on a project that imports Mathlib
Deliverable: A recipe that times both local tiers on a prepared Lean project, its recorded measurements, and a push budget derived from them.
Inspect: just measure-lean-tiers tests/fixtures/mathlib-project prints both medians and the push budget; records/tier-timing.tsv holds every run; `just _accept-005-v1-1a` ends with the T013 test run with -rP, which shows a staged slow Lean file refused with its No result: Lean line. A person can judge whether the waiting time at a push is acceptable, and that an unfinished check does not pass
Acceptance: just _accept-005-v1-1a

### Unit 1: T003
Paths: scripts/measure_lean_tiers.py, justfile, justfiles/lean.just, src/ai_review_ci/local_feedback.py, tests/fixtures/mathlib-project/**, tests/test_measure_lean_tiers.py, tests/test_local_feedback.py, records/tier-timing.tsv, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Focused preparation: just _prepare-test
Budget: 3h
- [x] T003 id = "T003"
    order = 0
    prerequisites = ["dzackgarza/lean-cas-dsl-leaf-contracts#16:T020", "dzackgarza/ai#201:T008"]
    requirements = ["FR-001", "FR-002", "FR-003", "SC-001"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Measure the Lean commit and push tiers and set the push budget. Role: integration. Agent: frontier. Proves: a one-line Lean change gets a real answer from both tiers. Full text: [records/v1.1.md](records/v1.1.md), section T003."
    acceptance = "```console\n$ just test-file tests/test_measure_lean_tiers.py\n...\n$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?\ncommit tier: 3 runs, median <s> s; push tier: 3 runs, median <s> s; push budget by the rule: <n> s\n0\n$ grep mathlib-project records/tier-timing.tsv | cut -f7 | sort -u\nresult\n```\nThe numbers are those of the measured host. `git status --short tests/fixtures/mathlib-project` prints nothing after the measurement."

### Unit 2: T011
Paths: scripts/measure_lean_tiers.py, tests/test_measure_lean_tiers.py, tests/test_local_feedback.py, records/tier-timing.tsv, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/records/v1.1.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Focused preparation: just _prepare-mathlib-fixture
Budget: 1h
- [x] T011 id = "T011"
    order = 1
    prerequisites = ["T003"]
    requirements = ["FR-001", "FR-003"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Correct T003 after its contribution review. Role: correction. Agent: frontier. Proves: the timing script uses the repository's import graph and reports its own failures, and the elapsed time of a No result line is that of the test file that stopped. Full text: [records/v1.1.md](records/v1.1.md), section T011."
    acceptance = "```console\n$ just test-file tests/test_measure_lean_tiers.py\n...\n$ just test-file tests/test_local_feedback.py\n...\n$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?\ncommit tier: 3 runs, median <s> s; push tier: 3 runs, median <s> s; push budget by the rule: <n> s\n0\n```\nThe numbers are those of the measured host."

### Unit 3: T013
Paths: src/ai_review_ci/local_lean.py, tests/test_local_lean.py, justfile, README.md, records/tier-timing.tsv, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/records/v1.1.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Focused preparation: just _prepare-test
Budget: 1h
- [x] T013 id = "T013"
    order = 2
    prerequisites = ["T011"]
    requirements = ["FR-003"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "An unfinished Lean step refuses the change. Role: correction. Agent: frontier. Proves: a commit or push whose Lean step ends without a result is refused, as every other step without a result is. Full text: [records/v1.1.md](records/v1.1.md), section T013."
    acceptance = "```console\n$ just _prepare-test\n...\n$ uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q tests/test_local_lean.py -m lean_boundary -k \"slow_build or held\"; echo $?\n...\n0\n$ grep -c \"the Lean step refuses the change\" README.md\n1\n```"

## Milestone v1.2a: A nested package does not stop the check of its repository
Deliverable: Local Lean tiers that check the importing files that see a change, and print the name of every importing file that they leave out with the reason.
Inspect: `just _accept-005-v1-2a` prints the output of a push in a repository with a nested package that locks it by git. It has one line that begins with `Not checked`. A person can judge from the line whether something was left out that should have been checked
Acceptance: just _accept-005-v1-2a

### Unit 4: T010
Paths: src/ai_review_ci/local_lean.py, justfile, tests/test_local_lean.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Focused preparation: just _prepare-test
Budget: 2h
- [x] T010 id = "T010"
    order = 3
    prerequisites = ["T013"]
    requirements = ["FR-011", "SC-006"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Check an importing file only where it can see the change, and name the others. Role: integration. Agent: frontier. Proves: a nested package that reads a published revision of the repository does not stop the check of the repository, and nothing is left out silently. Full text: [records/v1.2.md](records/v1.2.md), section T010."
    acceptance = "```console\n$ just _prepare-test\n...\n$ uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q tests/test_local_lean.py -m lean_boundary; echo $?\n...\n0\n$ grep -c \"Not checked\" README.md\n1\n```\nThe effect on the real repository is an acceptance item of `lean-categories` 010 T042, whose push of milestone size needs the built library."

## Milestone v1.2b: The commit tier refuses faults of finished declarations
Deliverable: Local Lean tiers that also run the linters for finished declarations on the changed modules, with new measurements of both tiers.
Inspect: a staged simp lemma that is not in normal form is refused with a line that names it, and `just test-file tests/test_declaration_lint.py` shows the cases; records/tier-timing.tsv has the times of both tiers with the linters. A person can judge whether the line says enough to correct the lemma
Acceptance: just _accept-005-v1-2b

### Unit 5: T009
Paths: src/ai_review_ci/local_lean.py, scripts/measure_lean_tiers.py, justfile, justfiles/lean.just, pyproject.toml, tests/test_local_lean.py, tests/test_declaration_lint.py, tests/test_measure_lean_tiers.py, records/tier-timing.tsv, README.md, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Focused preparation: just _prepare-mathlib-fixture
Budget: 2h
- [ ] T009 id = "T009"
    order = 4
    prerequisites = ["T003", "T013"]
    requirements = ["FR-003", "FR-010", "SC-005"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Run the declaration linters on the changed modules. Role: integration. Agent: frontier. Proves: a declaration with a known fault does not reach a later task. Full text: [records/v1.2.md](records/v1.2.md), section T009."
    acceptance = "```console\n$ just test-file tests/test_declaration_lint.py; echo $?\n...\n0\n$ just _test-marked \"lean_boundary or mathlib_boundary\" tests/test_local_lean.py tests/test_declaration_lint.py; echo $?\n...\n0\n$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?\n3 runs: commit tier median <s> s, push tier median <s> s; push budget <n> s\n0\n```\nThe median of the commit tier is below 60 seconds."

## Milestone v1.1b: Changes of a sealed suite and of its guards are reported
Deliverable: A reusable workflow that fails when a sealed test changes, and an hourly watch that reports a changed guard, ruleset, suite tag or role violation in the four repositories.
Inspect: python3 scripts/watch.py all --dry-run prints one line for each check; the run list of the workflow watch shows an hourly run. A person can judge from the lines whether a way to weaken a sealed test is missing
Acceptance: just _accept-005-v1-1b

### Unit 6: T004
Paths: scripts/append_only.py, .github/workflows/suite-guard.yml, src/ai_review_ci/doctor.py, pyproject.toml, tests/test_append_only.py, tests/test_doctor.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 3h
- [ ] T004 id = "T004"
    order = 5
    prerequisites = ["dzackgarza/ai#201:T005"]
    requirements = ["FR-004", "FR-005", "FR-006", "SC-002"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Add the append-only check and the reusable suite guard. Role: integration. Agent: frontier. Proves: an edited or deleted sealed test is reported even when the local hooks were skipped. Full text: [records/v1.1.md](records/v1.1.md), section T004."
    acceptance = "```console\n$ just test-file tests/test_append_only.py\n...\n8 passed in ...\n$ just test-file tests/test_doctor.py\n...\n```\nBoth commands exit 0."

### Unit 7: T005
Paths: scripts/watch.py, .github/workflows/watch.yml, pins/*, tests/test_watch.py, justfile, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 4h
- [ ] T005 id = "T005"
    order = 6
    prerequisites = ["T004", "dzackgarza/ai#201:T006"]
    requirements = ["FR-007", "FR-008", "FR-009", "SC-003", "SC-004"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Watch guards, rulesets, suite tags and roles from a schedule. Role: integration. Agent: frontier. Proves: removing a guard in one repository is reported from another. Full text: [records/v1.1.md](records/v1.1.md), section T005."
    acceptance = "```console\n$ just test-file tests/test_watch.py\n...\n14 passed in ...\n$ python3 scripts/watch.py all --dry-run; echo $?\ncallers: 4 repositories, 0 findings\nrulesets: 4 repositories, 0 findings\nsuites: 0 tags, 0 findings\nhistory: 4 repositories, 0 findings\n0\n```\nAfter the push, `gh workflow run watch.yml` starts a run that ends with success."

## Milestone v1.2c: The guard files of all four repositories and the first judging programs are pinned
Deliverable: A pin for every workflow file of the four repositories, the new continuous-integration and guard callers of cas-dsl included, and for the four programs with which cas-dsl judges its tests and its kernel.
Inspect: cut -f1,2 pins/workflows.tsv lists cas-dsl .github/workflows/ci.yml and cas-dsl .github/workflows/suite-guard.yml, and further cas-dsl AxiomAudit.lean, scripts/check_corpus.py, scripts/check_kernel_generic.py and scripts/run_corpus.py; the latest run of the workflow watch is green. A person can compare the list with the directories .github/workflows of the four repositories and see that no workflow file is missing
Acceptance: just _watch-dry-run

### Unit 8: T006
Paths: pins/workflows.tsv, pins/suites.tsv, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 1h
- [ ] T006 id = "T006"
    order = 7
    prerequisites = ["T005", "dzackgarza/cas-dsl#2:T201"]
    requirements = ["FR-007", "FR-009", "SC-004"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Pin the workflow files and the judging programs of cas-dsl. Role: integration. Agent: weaker. Proves: from now on a weakened workflow or judging program is reported within the watch interval. Full text: [records/v1.2.md](records/v1.2.md), section T006."
    acceptance = "```console\n$ grep -vc '\t.github/workflows/' pins/workflows.tsv\n4\n$ python3 scripts/watch.py all --dry-run; echo $?\ncallers: 4 repositories, 0 findings\nrulesets: 4 repositories, 0 findings\nsuites: 1 tags, 0 findings\nhistory: 4 repositories, 0 findings\n0\n```"

## Milestone v1.13: The programs that judge cas-dsl are pinned outside it
Deliverable: A pin for each program with which cas-dsl accepts its own work and for the role table and role check of the ai repository, so that a commit that weakens one of them is reported within the watch interval.
Inspect: cut -f1,2 pins/workflows.tsv lists cas-dsl scripts/accept.py, cas-dsl scripts/check_kernel_generic.py and ai spec-kit/workflows/roles.toml among other files; the latest run of the workflow watch is green. A person can compare the list with the programs that the recipe accept of cas-dsl runs and judge whether one is missing
Acceptance: just _watch-dry-run

### Unit 9: T007
Paths: pins/workflows.tsv, scripts/watch.py, tests/test_watch.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 1h
- [ ] T007 id = "T007"
    order = 8
    prerequisites = ["T006", "dzackgarza/cas-dsl#2:T333"]
    requirements = ["FR-007", "FR-009", "SC-003", "SC-004"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Pin the acceptance programs of cas-dsl and the role table. Role: integration. Agent: weaker. Proves: a weakened acceptance program is reported from another repository. Full text: [records/v1.13.md](records/v1.13.md), section T007."
    acceptance = "```console\n$ just test-file tests/test_watch.py\n...\n15 passed in ...\n$ grep -c '^cas-dsl\tscripts/' pins/workflows.tsv\n5\n$ python3 scripts/watch.py callers --dry-run; echo $?\ncallers: 5 repositories, 0 findings\n0\n```\nIn a clone of cas-dsl in which one line of `scripts/accept.py` is changed and committed, `python3 scripts/watch.py callers --dry-run --checkout cas-dsl=DIR` prints `pinned file changed: cas-dsl/scripts/accept.py` and exits with 1."

## Milestone v1.16b: The program that shows an unchanged kernel is pinned
Deliverable: A pin for the program with which cas-dsl shows that its kernel and its contract library did not change.
Inspect: grep check_frozen pins/workflows.tsv prints one row; the latest run of the workflow watch is green. A person can open scripts/check_frozen.py of cas-dsl at main and judge whether it compares every kernel file
Acceptance: just _watch-dry-run

### Unit 10: T008
Paths: pins/workflows.tsv, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 0.5h
- [ ] T008 id = "T008"
    order = 9
    prerequisites = ["T007", "dzackgarza/cas-dsl#2:T220"]
    requirements = ["FR-007", "FR-009", "SC-004"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Pin the comparison of the kernel with its frozen tag. Role: integration. Agent: weaker. Proves: the claim that the kernel did not change does not rest on a program that a later commit can weaken. Full text: [records/v1.16.md](records/v1.16.md), section T008."
    acceptance = "```console\n$ grep -c 'scripts/check_frozen.py' pins/workflows.tsv\n1\n$ python3 scripts/watch.py callers --dry-run; echo $?\ncallers: 5 repositories, 0 findings\n0\n```"

<!-- itree-task-document:v1:end -->
