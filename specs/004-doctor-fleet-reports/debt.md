# Debt: doctor reports for a fleet view of QC compliance

| ID | Source | Finding | Owner |
| --- | --- | --- | --- |
| D1 | Design review 3 of run 343c0e23 | `delegates_to_global_qc` (`src/ai_review_ci/gates.py`) accepts a `test-commit` or `test-push` recipe that delegates to the central `test-ci` recipe, so a commit tier that runs the CI tier gets no `justfile_delegation` finding. No local justfile has this (98 measured, 2026-12-17). Correction: in `test-commit` and `test-push`, each delegation to `ai-review-ci/justfiles/*.just` names the same recipe as its tier. | Issue #576 comment; a later unit of the doctor |
| D2 | Design review 3 of run 343c0e23 | The public-recipe rule checks the recipes of the root justfile and not `mod` submodules or aliases. No local justfile has either (98 measured). | A later unit of the doctor, when a governed justfile uses a submodule |
| D3 | Coordinator feature `specs/008-qc-compliance`, design review 3 | A public utility recipe that declares a parameter passes the public-recipe rule. | Needs a rule that is not a heuristic |
| D4 | Specification review 2 of run 343c0e23 | FR-003 (c) does not state the result for a fork whose justfile Just cannot parse. `qc_has_gate_recipes` gates such a fork, so it is not exempt. | The plan of this feature states it; the implementation follows the hook |
