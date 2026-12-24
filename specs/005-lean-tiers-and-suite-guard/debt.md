# Debt for specs/005-lean-tiers-and-suite-guard

Debt findings of reviews of this feature. A row closes when its owner's change lands; none of them holds a review loop open.

| Source | Finding ID | Debt | Owner |
| --- | --- | --- | --- |
| Run ce6d7e7f | design review 2, D2 | The measurement summary line prints `3 runs` twice and `by the rule`, which the budget decision does not need; with `--runs 1` pieces it reads `1 runs`. | Owner: the T003 record's acceptance text; change with the next revision of records/v1.1.md T003 step 3. |
| Run ce6d7e7f | design review 2, D3 | `records/tier-timing.tsv` column `run` is 1 on every row when a project is measured in `--runs 1` pieces. | Owner: records/v1.1.md T003 step 3 column list. |
| Run ce6d7e7f | spec review 1, D1 | No test proves `test-push` exports the derived budget when `AI_REVIEW_CI_LOCAL_BUDGET` is unset. | Owner: T003 step 7 tests; add one fixture-caller case. |
| Run ce6d7e7f | spec review 1, D2 | Exporting the budget from `lean.just test-push` also raises the per-test-file budget of a Lean push; README Hook timing does not say so. | Owner: T003 step 6 README change. |
| Run ce6d7e7f | spec review 1, D3 / design review 1, D4 | Measuring in `--runs 1` pieces prints no three-run median; the budget then comes from the recorded rows of the project and revision. A leaf-contracts push piece can run 600 s plus the commit run and the build, over 10 minutes: run that piece in the background and read its row (plan review 1, D2). | Owner: T003 step 3/5 (FR-002 already says "derived from the recorded measurements"). |
| Run ce6d7e7f | plan review 3, D7 | A test recipe that ends with its own timeout (exit 124) prints `No result: <path>: exit 124`; T003 step 6 does not say whether it takes the `(<elapsed> s of <limit> s)` form, and its limit is the consumer's. | Owner: T003 step 6; it keeps its form, since local_feedback does not know the consumer's limit. |
| Run ce6d7e7f | plan review 3, D8 | The declaration-linter `No result` line counts from the Lean step's `started`, which includes compilation. | Owner: T009 step 5; the Lean step, compilation and linters together, is the step that stopped. |
| Run ce6d7e7f | plan review 3, D9 | After T009, the leaf-contracts rows recorded by T003 were measured without the declaration linters. | Owner: T009 step 7; measure leaf-contracts again or state that its T003 rows stand. |
| Run ce6d7e7f | analysis 1, D3 | No test asserts the `No result: Lean: the time budget ended before the declaration linters finished …` line. | Owner: T009 step 6. |
| Run ce6d7e7f | analysis 1, D6 | Constitution E2 names specs/000 as the one specification of the feedback loop and its timing; 005 sets the Lean push budget, the `No result` line form and `records/tier-timing.tsv` without a pointer from 000. | Owner: T003 step 6 README change, or a one-line pointer in specs/000 with the next change there. |
| Run ce6d7e7f | analysis 1, D1 | README "Hook timing" says a `No result` refuses the change; the Lean step's `No result` exits 0. | Owner: [#592](https://github.com/dzackgarza/ai-review-ci/issues/592), with its consumers in cas-dsl kernel-conventions.md and lean-categories 010 T042. |
