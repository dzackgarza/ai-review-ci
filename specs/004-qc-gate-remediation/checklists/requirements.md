# Specification Quality Checklist: QC gate remediation

**Purpose**: Validate specification completeness and quality before proceeding to planning.
**Created**: 2026-12-15
**Feature**: [QC gate remediation](../spec.md)

## Content Quality

- [x] Observable behavior and failure conditions are stated for each of the four issues; implementation steps remain in the plan and tasks.
- [x] User scenarios describe the developer's existing push, doctor diagnosis, test maintenance and dependency-resolution flows.
- [x] Existing public commands, central recipe names, paths and downstream delegation constraints are retained as interface constraints.
- [x] All mandatory template sections are present, including edge cases, key entities, success criteria and assumptions.

## Requirement Completeness

- [x] No `[NEEDS CLARIFICATION]` markers remain; defaults (seven-day retention, at most 20 retained test functions, existing #567 implementation authority) are stated.
- [x] Requirements are testable and unambiguous, including explicit attribute policy, pinned-Just imported provenance gap behavior, registered-origin scoping, both central push entry points, fixture boundaries and protected cleanup cases.
- [x] Success criteria are measurable and observable: retention fixture outcomes, doctor cases, 10% test-definition census with recorded fixture/policy deletion count and preserved #567 focused regression.
- [x] All four user stories have independent tests and acceptance scenarios.
- [x] Edge cases identify symlinks, missing active pointers, foreign/unregistered origins, XDG release validation, syntax failure before cleanup, provenance gaps, aliases/combined attributes and lost failure classes.
- [x] Scope is bounded to central QC; no downstream rename, new suppression surface, new tool or competing #567/#570 author is introduced.
- [x] The #565 baseline failure-class matrix in `research.md` maps every starting `test_justfiles.py` function (rows R01-R24), all 24 hook tests (H01-H24) and all 12 Sage tests (S01-S12) to retained witnesses or named existing tests; new #570 retention behavior is kept out of the #565 baseline matrix.

## Feature Readiness

- [x] Every functional requirement maps to an independent test or observable outcome; FR-008/FR-009 carry the starting-revision census and failure-class matrix.
- [x] Independent product-design review `design-review-1.md` returned redesign with holding findings H1/H2 and debt D1-D3; corrected in the design. Follow-up review `design-review-2.md` returned accepted with debt D4, corrected in place.
- [x] Independent specification review `spec-review-1.md` returned aligned with debt D1-D3, all applied in spec/research.
- [x] Independent plan reviews `plan-review-1.md` (repair) and `plan-review-2.md` (repair) identified unavailable Just provenance, unlisted helper consumers and incomplete failure-class mapping; all holding findings were corrected. The third review `plan-review-3.md` approved with debt D4-D6, all applied in quickstart/plan/tasks.
- [x] Implementation authority remains in ordered tasks T001-T006; this planning deliverable does not claim implementation or closure of #565, #566, #567 or #570.

## Notes

#568 is closed and #569 is merged at the starting revision. #567's existing
implementation is recorded as authoritative with external acceptance retained by
run `409ac9e8`; no new implementation task is created for it. The checklist was
revalidated after all review corrections; no missing review artifact remains.
