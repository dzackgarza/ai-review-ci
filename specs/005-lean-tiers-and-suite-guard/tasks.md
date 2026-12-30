# Tasks for Lean check tiers and suite guard [dzackgarza/ai-review-ci#589](https://github.com/dzackgarza/ai-review-ci/issues/589)
<!-- GENERATED FROM plan.json — DO NOT EDIT -->

- **Feature:** `005-lean-tiers-and-suite-guard`
- **Workflow:** `owner-sdd`

<!-- itree-task-document:v1:start -->
## Milestone v1.1a: A Lean maintainer gets bounded, trustworthy checks on a changed library
Deliverable: The local Lean tiers measure their cost, check changed modules and the importing files that see them, explain omitted files, and refuse faulty finished declarations before the maintainer continues.
Inspect: Measure both tiers on the prepared Mathlib fixture. Change a module used by a nested package and inspect which importers are checked or named as omitted. Stage a faulty simp lemma and confirm the commit tier refuses it with the declaration named.
Acceptance: just _accept-005-v1-2b

### Unit U01: T003
Paths: scripts/measure_lean_tiers.py, justfile, justfiles/lean.just, src/ai_review_ci/local_feedback.py, tests/fixtures/mathlib-project/**, tests/test_measure_lean_tiers.py, tests/test_local_feedback.py, records/tier-timing.tsv, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 3h
Focused preparation: just _prepare-test
Agent: frontier
- [x] T003 id = "T003"
    order = 0
    prerequisites = ["dzackgarza/lean-cas-dsl-leaf-contracts#16:T020", "dzackgarza/ai#201:T008"]
    requirements = ["FR-001", "FR-002", "FR-003", "SC-001"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Measure the Lean commit and push tiers and set the push budget. Role: integration. Agent: frontier. Proves: a one-line Lean change gets a real answer from both tiers. Full text: [records/v1.1.md](records/v1.1.md), section T003."
    acceptance = "```console\n$ just test-file tests/test_measure_lean_tiers.py\n...\n$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?\ncommit tier: 3 runs, median <s> s; push tier: 3 runs, median <s> s; push budget by the rule: <n> s\n0\n$ grep mathlib-project records/tier-timing.tsv | cut -f7 | sort -u\nresult\n```\nThe numbers are those of the measured host. `git status --short tests/fixtures/mathlib-project` prints nothing after the measurement."

### Unit U02: T011
Paths: scripts/measure_lean_tiers.py, tests/test_measure_lean_tiers.py, tests/test_local_feedback.py, records/tier-timing.tsv, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/records/v1.1.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 1h
Focused preparation: just _prepare-mathlib-fixture
Agent: frontier
- [x] T011 id = "T011"
    order = 1
    prerequisites = ["T003"]
    requirements = ["FR-001", "FR-003"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Correct T003 after its contribution review. Role: correction. Agent: frontier. Proves: the timing script uses the repository's import graph and reports its own failures, and the elapsed time of a No result line is that of the test file that stopped. Full text: [records/v1.1.md](records/v1.1.md), section T011."
    acceptance = "```console\n$ just test-file tests/test_measure_lean_tiers.py\n...\n$ just test-file tests/test_local_feedback.py\n...\n$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?\ncommit tier: 3 runs, median <s> s; push tier: 3 runs, median <s> s; push budget by the rule: <n> s\n0\n```\nThe numbers are those of the measured host."

### Unit U03: T013
Paths: src/ai_review_ci/local_lean.py, tests/test_local_lean.py, justfile, README.md, records/tier-timing.tsv, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/records/v1.1.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 1h
Focused preparation: just _prepare-test
Agent: frontier
- [x] T013 id = "T013"
    order = 2
    prerequisites = ["T011"]
    requirements = ["FR-003"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "An unfinished Lean step refuses the change. Role: correction. Agent: frontier. Proves: a commit or push whose Lean step ends without a result is refused, as every other step without a result is. Full text: [records/v1.1.md](records/v1.1.md), section T013."
    acceptance = "```console\n$ just _prepare-test\n...\n$ uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q tests/test_local_lean.py -m lean_boundary -k \"slow_build or held\"; echo $?\n...\n0\n$ grep -c \"the Lean step refuses the change\" README.md\n1\n```"

### Unit U04: T010
Paths: src/ai_review_ci/local_lean.py, justfile, tests/test_local_lean.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 2h
Focused preparation: just _prepare-test
Agent: frontier
- [x] T010 id = "T010"
    order = 3
    prerequisites = ["T013"]
    requirements = ["FR-011", "SC-006"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Check an importing file only where it can see the change, and name the others. Role: integration. Agent: frontier. Proves: a nested package that reads a published revision of the repository does not stop the check of the repository, and nothing is left out silently. Full text: [records/v1.2.md](records/v1.2.md), section T010."
    acceptance = "```console\n$ just _prepare-test\n...\n$ uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q tests/test_local_lean.py -m lean_boundary; echo $?\n...\n0\n$ grep -c \"Not checked\" README.md\n1\n```\nThe effect on the real repository is an acceptance item of `lean-categories` 010 T042, whose push of milestone size needs the built library."

### Unit U05: T009
Paths: src/ai_review_ci/local_lean.py, scripts/measure_lean_tiers.py, justfile, justfiles/lean.just, pyproject.toml, tests/test_local_lean.py, tests/test_declaration_lint.py, tests/test_measure_lean_tiers.py, records/tier-timing.tsv, README.md, specs/005-lean-tiers-and-suite-guard/debt.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 2h
Focused preparation: just _prepare-mathlib-fixture
Agent: frontier
- [x] T009 id = "T009"
    order = 4
    prerequisites = ["T003", "T013"]
    requirements = ["FR-003", "FR-010", "SC-005"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Run the declaration linters on the changed modules. Role: integration. Agent: frontier. Proves: a declaration with a known fault does not reach a later task. Full text: [records/v1.2.md](records/v1.2.md), section T009. Define the composite milestone recipe _accept-005-v1-2b in justfile. It reruns the measured-tier, nested-importer and declaration-lint cases when the whole capability is ready."
    acceptance = "```console\n$ just test-file tests/test_declaration_lint.py; echo $?\n...\n0\n$ just _test-marked \"lean_boundary or mathlib_boundary\" tests/test_local_lean*.py tests/test_declaration_lint.py; echo $?\n...\n0\n$ just measure-lean-tiers tests/fixtures/mathlib-project; echo $?\n3 runs: commit tier median <s> s, push tier median <s> s; push budget <n> s\n0\n```\nThe median of the commit tier is below 60 seconds."

## Milestone v1.2a: A maintainer learns when sealed tests or their guards are weakened
Deliverable: The suite guard refuses changed sealed tests, and the scheduled watch reports removal of a guard, ruleset, suite tag, role rule or history in the four repositories.
Inspect: Change a sealed test in a fixture repository and see the reusable guard refuse it. Remove a guard in the watch fixture, inspect the named finding and the scheduled run, then restore the fixture.
Acceptance: just _accept-005-v1-1b

### Unit U06: T004
Paths: scripts/append_only.py, .github/workflows/suite-guard.yml, src/ai_review_ci/doctor.py, pyproject.toml, tests/test_append_only.py, tests/test_doctor.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 3h
Agent: frontier
- [ ] T004 id = "T004"
    order = 5
    prerequisites = ["dzackgarza/ai#201:T005"]
    requirements = ["FR-004", "FR-005", "FR-006", "SC-002"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Add the append-only check and the reusable suite guard. Role: integration. Agent: frontier. Proves: an edited or deleted sealed test is reported even when the local hooks were skipped. Full text: [records/v1.1.md](records/v1.1.md), section T004."
    acceptance = "```console\n$ just test-file tests/test_append_only.py\n...\n8 passed in ...\n$ just test-file tests/test_doctor.py\n...\n```\nBoth commands exit 0."

### Unit U07: T005
Paths: scripts/watch.py, .github/workflows/watch.yml, pins/*, tests/test_watch.py, justfile, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 4h
Agent: frontier
- [ ] T005 id = "T005"
    order = 6
    prerequisites = ["T004", "dzackgarza/ai#201:T006"]
    requirements = ["FR-007", "FR-008", "FR-009", "SC-003", "SC-004"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Watch guards, rulesets, suite tags and roles from a schedule. Role: integration. Agent: frontier. Proves: removing a guard in one repository is reported from another. Full text: [records/v1.1.md](records/v1.1.md), section T005. Define _accept-005-v1-1b in justfile to prove sealed-suite rejection and the scheduled guard watch. Also define _watch-dry-run for later pins; it compares every then-current pinned workflow and judging program. Later pin tasks extend that input set."
    acceptance = "```console\n$ just test-file tests/test_watch.py\n...\n14 passed in ...\n$ python3 scripts/watch.py all --dry-run; echo $?\ncallers: 4 repositories, 0 findings\nrulesets: 4 repositories, 0 findings\nsuites: 0 tags, 0 findings\nhistory: 4 repositories, 0 findings\n0\n```\nAfter the push, `gh workflow run watch.yml` starts a run that ends with success."

## Milestone v1.16b: A maintainer is alerted when the programs judging published work change
Deliverable: The watch detects weakening of the workflows, acceptance programs and kernel comparison used by cas-dsl and its companion repositories after those programs are published.
Inspect: Compare pins/workflows.tsv with the published judging programs. Change a pinned program in a fixture repository, run the watch and inspect its named finding and scheduled run.
Acceptance: just _watch-dry-run

### Unit U08: T006
Paths: pins/workflows.tsv, pins/suites.tsv, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 1h
Agent: weaker
- [ ] T006 id = "T006"
    order = 7
    prerequisites = ["T005", "dzackgarza/cas-dsl#2:T201"]
    requirements = ["FR-007", "FR-009", "SC-004"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Pin the workflow files and the judging programs of cas-dsl. Role: integration. Agent: weaker. Proves: from now on a weakened workflow or judging program is reported within the watch interval. Full text: [records/v1.2.md](records/v1.2.md), section T006."
    acceptance = "```console\n$ grep -vc '\t.github/workflows/' pins/workflows.tsv\n4\n$ python3 scripts/watch.py all --dry-run; echo $?\ncallers: 4 repositories, 0 findings\nrulesets: 4 repositories, 0 findings\nsuites: 1 tags, 0 findings\nhistory: 4 repositories, 0 findings\n0\n```"

### Unit U09: T007
Paths: pins/workflows.tsv, scripts/watch.py, tests/test_watch.py, README.md, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 1h
Agent: weaker
- [ ] T007 id = "T007"
    order = 8
    prerequisites = ["T006", "dzackgarza/cas-dsl#2:T333"]
    requirements = ["FR-007", "FR-009", "SC-003", "SC-004"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Pin the acceptance programs of cas-dsl and the role table. Role: integration. Agent: weaker. Proves: a weakened acceptance program is reported from another repository. Full text: [records/v1.13.md](records/v1.13.md), section T007."
    acceptance = "```console\n$ just test-file tests/test_watch.py\n...\n15 passed in ...\n$ grep -c '^cas-dsl\tscripts/' pins/workflows.tsv\n5\n$ python3 scripts/watch.py callers --dry-run; echo $?\ncallers: 5 repositories, 0 findings\n0\n```\nIn a clone of cas-dsl in which one line of `scripts/accept.py` is changed and committed, `python3 scripts/watch.py callers --dry-run --checkout cas-dsl=DIR` prints `pinned file changed: cas-dsl/scripts/accept.py` and exits with 1."

### Unit U10: T008
Paths: pins/workflows.tsv, specs/005-lean-tiers-and-suite-guard/tasks.md
Budget: 0.5h
Agent: weaker
- [ ] T008 id = "T008"
    order = 9
    prerequisites = ["T007", "dzackgarza/cas-dsl#2:T220"]
    requirements = ["FR-007", "FR-009", "SC-004"]
    evidence = {"pending": "Output of the acceptance commands at the commit of this task."}
    goals = []
    description = "Pin the comparison of the kernel with its frozen tag. Role: integration. Agent: weaker. Proves: the claim that the kernel did not change does not rest on a program that a later commit can weaken. Full text: [records/v1.16.md](records/v1.16.md), section T008."
    acceptance = "```console\n$ grep -c 'scripts/check_frozen.py' pins/workflows.tsv\n1\n$ python3 scripts/watch.py callers --dry-run; echo $?\ncallers: 5 repositories, 0 findings\n0\n```"

<!-- itree-task-document:v1:end -->
