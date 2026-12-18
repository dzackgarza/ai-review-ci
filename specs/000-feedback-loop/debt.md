# Debt for specs/000-feedback-loop

Debt findings of reviews of this feature. A row closes when its owner's change lands; none of them holds a review loop open.

| Source | Debt | Owner |
| --- | --- | --- |
| owner-sdd af462f5a spec-review-1 S1 | spec.md FR-005 current-state note says the ai#84 decision is open; the contract is published at ai b0e7d87 and carries the native-Git publication at ai 05d4145. | QC T009, which owns this spec's measured/current-state distinctions. |
| owner-sdd af462f5a analysis-1 S3 | The spec does not state the contract's profile-with-no-recorder rule (a "not recorded" current-state row naming its owner) or the reader's command form `tool-artifacts/scripts/pytest_history.py records/timing/ [SUBSTRING ...]`, which appear only in the plan and T002. | QC T009, with the S1 row above. |
| owner-sdd af462f5a analysis-1 B1 | "Complete" is used as an unmeasured qualifier across spec.md, plan.md and tasks.md where each task's acceptance already defines the measure. | The next planning revision of this feature. |
| owner-sdd af462f5a analysis-1 A1 | The T012/Cargo001 joint-qualification rule is restated in about ten places; FR-012 and T012 are its owners. | The next planning revision of this feature. |
| owner-sdd af462f5a analysis-1 D1 | FR-013 and SC-005 are a Rust test/Clippy feature-coverage rule, not timing; their owner is the QC contract (specs/002-qc-contract). | The next planning revision of specs/002-qc-contract. |
| owner-sdd af462f5a analysis-1 L2 | README *Pytest timing history* still says to keep timing history out of Git, which contradicts the published T002 base until T009 replaces it. | QC T009. |
| owner-sdd af462f5a analysis-2 N4 | The shared contract is cited at ai 05d4145 in spec.md and at ai `main` in the tasks.md and plan.md links (`[ai-tasks]`, the dependency graph). | The next planning revision of this feature, pinning one checked ai revision. |
| owner-sdd af462f5a audit-1 D3 | Spec-Kit-Undeclared on 369c3d2 lists files that Unit 1's `:(glob)` paths declare: ai `git-stage.py` `staged_matching` prefixes `:(glob)` twice. | dzackgarza/ai#181. |
| owner-sdd af462f5a Unit 13 evidence | The focused route (`just test-file`) reports a strict xfail as a non-executed case (exit 5) and cannot select a marker-deselected boundary case, so a counterexample's focused check cannot run through it. | QC T008, which owns the focused runner. |
