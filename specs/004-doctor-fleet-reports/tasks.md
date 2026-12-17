# Tasks for [doctor reports for a fleet view of QC compliance](https://github.com/dzackgarza/ai-review-ci/issues/576)

**Plan**: [plan.md](plan.md). In each unit the test task comes before the code that it checks.

<!-- itree-task-document:v1:start -->
### Unit 1: T001, T002
Paths: justfile, src/ai_review_ci/doctor.py, tests/test_doctor.py, README.md
Focused preparation: just _prepare-test
- [x] T001 id = "T001"
    order = 0
    prerequisites = []
    requirements = ["FR-001"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Add the private recipe _prepare-test with a [doc] attribute (uv sync --locked --project {{repo}}) to justfile. Test author: in tests/test_doctor.py add the parametrized public-recipe case of plan.md Unit 1 (build; [private] build; test-node node; _helper with a [doc] attribute) and the case with a justfile that Just cannot parse"
    acceptance = "just test-file tests/test_doctor.py fails in the new cases that assert a new finding or state, because the doctor has no public-recipe rule"
- [x] T002 id = "T002"
    order = 1
    prerequisites = ["T001"]
    requirements = ["FR-001","FR-006"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Public-recipe rule of plan.md Unit 1 in src/ai_review_ci/doctor.py (just --dump --dump-format json, private field, empty parameters; one finding with Just's message when Just cannot parse the justfile); the fixture changes of the three tests that plan.md Unit 1 names; one README.md sentence"
    acceptance = "just test-file tests/test_doctor.py passes with the T001 cases unchanged, apart from failures that occur in the same way at the unit's base revision; the six scaffold targets still have no findings"
### Unit 2: T003, T004
Paths: src/ai_review_ci/doctor.py, tests/test_doctor.py, tests/test_install.py, tests/test_rust_sweep.py, schemas/doctor-report.schema.json, README.md
- [x] T003 id = "T003"
    order = 2
    prerequisites = ["T002"]
    requirements = ["FR-002"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Test author: in tests/test_doctor.py the three hook cases of plan.md Unit 2 (empty hooks directory: two errors; own pre-commit and a pre-push link to ROOT/repo-hooks/pre-push: one error with the resolved path; links to both shared hooks: no hooks finding)"
    acceptance = "just test-file tests/test_doctor.py fails in the new cases that assert a new finding or state, because the doctor has no hooks surface"
- [x] T004 id = "T004"
    order = 3
    prerequisites = ["T003"]
    requirements = ["FR-002","FR-005","FR-006"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Hook rule of plan.md Unit 2 in src/ai_review_ci/doctor.py with the surface hooks; core.hooksPath set to ROOT/repo-hooks in create_target (tests/test_doctor.py), _git_repo (tests/test_install.py) and _init_git_repo (tests/test_rust_sweep.py); schemas/doctor-report.schema.json written again from ai-review-ci doctor-schema; one README.md sentence"
    acceptance = "just test-file tests/test_doctor.py, just test-file tests/test_install.py and just test-file tests/test_rust_sweep.py pass, apart from failures that occur in the same way at the unit's base revision"
### Unit 3: T005, T006
Paths: src/ai_review_ci/doctor.py, tests/test_doctor.py, schemas/doctor-report.schema.json, schemas/examples/doctor-report-current-python.json, README.md
- [x] T005 id = "T005"
    order = 4
    prerequisites = ["T004"]
    requirements = ["FR-003","FR-004"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Test author: in tests/test_doctor.py the exempt and not-exempt parametrized cases and the doctor command case of plan.md Unit 3"
    acceptance = "just test-file tests/test_doctor.py fails in the new cases that assert a new finding or state, because the doctor has no exemption"
- [x] T006 id = "T006"
    order = 5
    prerequisites = ["T005"]
    requirements = ["FR-003","FR-004","FR-005","FR-006"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Exemption of plan.md Unit 3 in src/ai_review_ci/doctor.py (state exempt, status current, field exemption, no findings, no label call; text line exempt: PATH (REASON)); schema and golden example written again; README.md names the state exempt and its two cases"
    acceptance = "just test-file tests/test_doctor.py passes with the T005 cases unchanged, apart from failures that occur in the same way at the unit's base revision"
### Unit 4: T007, T008
Paths: src/ai_review_ci/doctor.py, tests/test_doctor.py
- [x] T007 id = "T007"
    order = 6
    prerequisites = ["T006"]
    requirements = ["FR-002"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Test author (convergence): in tests/test_doctor.py a case whose pre-commit hook is a link to the shared repo-hooks/pre-push, which FR-002 does not accept because the path does not end in repo-hooks/pre-commit"
    acceptance = "just test-file tests/test_doctor.py fails in the new case, because the doctor accepts any file in repo-hooks"
- [x] T008 id = "T008"
    order = 7
    prerequisites = ["T007"]
    requirements = ["FR-002"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Convergence: the hook check in src/ai_review_ci/doctor.py also requires the resolved file name to be the hook name"
    acceptance = "just test-file tests/test_doctor.py passes with the T007 case unchanged, apart from failures that occur in the same way at the unit's base revision"
### Unit 5: T009, T010
Paths: src/ai_review_ci/gates.py, tests/test_doctor.py, README.md
- [x] T009 id = "T009"
    order = 8
    prerequisites = ["T008"]
    requirements = ["FR-007"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "Test author (contribution audit 1, H1 and H2): in tests/test_doctor.py a case for test-commit and for test-push that delegates to the central test-ci recipe and expects a justfile_delegation finding for that recipe; delete the assertion on Just's message text in the parse-error case"
    acceptance = "just test-file tests/test_doctor.py fails in the new cases, because the doctor accepts a delegation to another tier"
- [x] T010 id = "T010"
    order = 9
    prerequisites = ["T009"]
    requirements = ["FR-007"]
    evidence = {"pending":"focused run log"}
    goals = []
    description = "delegates_to_global_qc in src/ai_review_ci/gates.py requires, for test-commit and test-push, that each ai-review-ci/justfiles delegation line names the recipe of its own tier; README.md doctor section states it and names the two exempt kinds as two of the cases that the hooks do not gate (audit 1, D-a)"
    acceptance = "just test-file tests/test_doctor.py passes with the T009 cases unchanged, apart from failures that occur in the same way at the unit's base revision"
<!-- itree-task-document:v1:end -->
