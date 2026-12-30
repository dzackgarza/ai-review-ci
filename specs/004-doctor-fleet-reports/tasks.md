<!-- GENERATED FROM plan.json — DO NOT EDIT -->

# Tasks for doctor reports for a fleet view of QC compliance (dzackgarza/ai-review-ci#576)

- **Feature:** `004-doctor-fleet-reports`
- **Workflow:** `owner-sdd`

## Milestone v1.0: Tasks for doctor reports for a fleet view of QC compliance
- **Deliverable:** Tasks for doctor reports for a fleet view of QC compliance
- **Inspect:** `see plan.md`
- **Acceptance:** `just test`
- **Budget:** 5h

### U01 (T001, T002) — 1h [standard]
Paths: justfile, src/ai_review_ci/doctor.py, tests/test_doctor.py, README.md
- [x] T001 Add the private recipe _prepare-test with a [doc] attribute (uv sync --locked --project {{repo}}) to justfile. Test author: in tests/test_doctor.py add the parametrized public-recipe case of plan.md Unit 1 (build; [private] build; test-node node; _helper with a [doc] attribute) and the case with a justfile that Just cannot parse
  - Acceptance: just test-file tests/test_doctor.py fails in the new cases that assert a new finding or state, because the doctor has no public-recipe rule
- [x] T002 Public-recipe rule of plan.md Unit 1 in src/ai_review_ci/doctor.py (just --dump --dump-format json, private field, empty parameters; one finding with Just's message when Just cannot parse the justfile); the fixture changes of the three tests that plan.md Unit 1 names; one README.md sentence *(after: T001)*
  - Acceptance: just test-file tests/test_doctor.py passes with the T001 cases unchanged, apart from failures that occur in the same way at the unit's base revision; the six scaffold targets still have no findings

### U02 (T003, T004) — 1h [standard]
Paths: src/ai_review_ci/doctor.py, tests/test_doctor.py, tests/test_install.py, tests/test_rust_sweep.py, schemas/doctor-report.schema.json, README.md
- [x] T003 Test author: in tests/test_doctor.py the three hook cases of plan.md Unit 2 (empty hooks directory: two errors; own pre-commit and a pre-push link to ROOT/repo-hooks/pre-push: one error with the resolved path; links to both shared hooks: no hooks finding) *(after: T002)*
  - Acceptance: just test-file tests/test_doctor.py fails in the new cases that assert a new finding or state, because the doctor has no hooks surface
- [x] T004 Hook rule of plan.md Unit 2 in src/ai_review_ci/doctor.py with the surface hooks; core.hooksPath set to ROOT/repo-hooks in create_target (tests/test_doctor.py), _git_repo (tests/test_install.py) and _init_git_repo (tests/test_rust_sweep.py); schemas/doctor-report.schema.json written again from ai-review-ci doctor-schema; one README.md sentence *(after: T003)*
  - Acceptance: just test-file tests/test_doctor.py, just test-file tests/test_install.py and just test-file tests/test_rust_sweep.py pass, apart from failures that occur in the same way at the unit's base revision

### U03 (T005, T006) — 1h [standard]
Paths: src/ai_review_ci/doctor.py, tests/test_doctor.py, schemas/doctor-report.schema.json, schemas/examples/doctor-report-current-python.json, README.md
- [x] T005 Test author: in tests/test_doctor.py the exempt and not-exempt parametrized cases and the doctor command case of plan.md Unit 3 *(after: T004)*
  - Acceptance: just test-file tests/test_doctor.py fails in the new cases that assert a new finding or state, because the doctor has no exemption
- [x] T006 Exemption of plan.md Unit 3 in src/ai_review_ci/doctor.py (state exempt, status current, field exemption, no findings, no label call; text line exempt: PATH (REASON)); schema and golden example written again; README.md names the state exempt and its two cases *(after: T005)*
  - Acceptance: just test-file tests/test_doctor.py passes with the T005 cases unchanged, apart from failures that occur in the same way at the unit's base revision

### U04 (T007, T008) — 1h [standard]
Paths: src/ai_review_ci/doctor.py, tests/test_doctor.py
- [x] T007 Test author (convergence): in tests/test_doctor.py a case whose pre-commit hook is a link to the shared repo-hooks/pre-push, which FR-002 does not accept because the path does not end in repo-hooks/pre-commit *(after: T006)*
  - Acceptance: just test-file tests/test_doctor.py fails in the new case, because the doctor accepts any file in repo-hooks
- [x] T008 Convergence: the hook check in src/ai_review_ci/doctor.py also requires the resolved file name to be the hook name *(after: T007)*
  - Acceptance: just test-file tests/test_doctor.py passes with the T007 case unchanged, apart from failures that occur in the same way at the unit's base revision

### U05 (T009, T010) — 1h [standard]
Paths: src/ai_review_ci/gates.py, tests/test_doctor.py, README.md
- [x] T009 Test author (contribution audit 1, H1 and H2): in tests/test_doctor.py a case for test-commit and for test-push that delegates to the central test-ci recipe and expects a justfile_delegation finding for that recipe; delete the assertion on Just's message text in the parse-error case *(after: T008)*
  - Acceptance: just test-file tests/test_doctor.py fails in the new cases, because the doctor accepts a delegation to another tier
- [x] T010 delegates_to_global_qc in src/ai_review_ci/gates.py requires, for test-commit and test-push, that each ai-review-ci/justfiles delegation line names the recipe of its own tier; README.md doctor section states it and names the two exempt kinds as two of the cases that the hooks do not gate (audit 1, D-a) *(after: T009)*
  - Acceptance: just test-file tests/test_doctor.py passes with the T009 cases unchanged, apart from failures that occur in the same way at the unit's base revision
