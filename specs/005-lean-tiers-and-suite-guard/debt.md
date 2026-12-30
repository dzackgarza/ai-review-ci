# Debt for specs/005-lean-tiers-and-suite-guard

Debt findings of reviews of this feature. A row closes when its owner's change lands; none of them holds a review loop open.

| Source | Finding ID | Debt | Owner |
| --- | --- | --- | --- |
| Run ce6d7e7f | plan review 3, D7 | A test recipe that ends with its own timeout (exit 124) prints `No result: <path>: exit 124`; T003 step 6 does not say whether it takes the `(<elapsed> s of <limit> s)` form, and its limit is the consumer's. | Owner: T003 step 6; it keeps its form, since local_feedback does not know the consumer's limit. |
| Run ce6d7e7f | contribution review 1, D6 | Remote main came in through speckit-flow merge commits, not by rebase as the coordinator's assignment says. | Owner: the ai repository's speckit-flow git-push step; pushed history stays as it is. |
| Run 222dbe2b | spec review 1, D1 | When the base build is cut off, `compare()` prints `Not compared with the base, because the time budget ended …` without `No result` or the elapsed/limit form, and demotes linter warnings in files the base has to advice; whether it refuses is not decided. | Owner: [#595](https://github.com/dzackgarza/ai-review-ci/issues/595); a design review decides before a task changes it. |
