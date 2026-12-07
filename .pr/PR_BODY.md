<!-- policy-alignment-gate -->

## Intended result

Every completed, non-trivial issue closure in a wired repository is reconciled against the
closer's actual diff. The issue's verbatim acceptance asks are classified per ask, and the
closure either gets a coverage-confirming comment or is reopened with a deterministic
done/partial/untouched ledger. The closer can be a keyword-closing commit, a merged pull
request, or a closure with no `ClosedEvent.closer` (for example `gh issue close`,
project-driven closure, or a cross-machine closure).

## Scope

- Included: the `audit-closures` command, its pure decision surface, the GitHub GraphQL/diff
  boundary, the central composite action, the thin installed trigger, and regression tests
  over real GitHub shapes.
- Excluded: downstream repository checkouts. Downstream repos carry only the installed
  trigger and delegate the auditor to this repository.

## GitHub tracking

- Target work unit: Closes #245.
- Milestone: Review delivery state machine.
- Absorbed contracts: #239, #270, #286 (their review/annotation, thread-resolution, and
  deterministic-diff surfaces were retired upstream; the live non-UTF-8 diff boundary is
  covered by this branch's regression test).

## Claim map

- [x] **Reconcile every completed closure per ask**
  - `extract_asks` prefers explicit acceptance criteria, falls back to requirements, and
    ignores absorbed history and bot footers.
  - `classify_asks` marks each ask `done`, `partial`, `untouched`, or `unverified` against
    the closer's commit message, paths, and patches.
  - All asks covered -> coverage-confirming comment. Any ask not covered -> deterministic
    ledger plus reopen.
- [x] **Handle the null / non-code closer without inventing a diff**
  - `ClosedEvent.closer` is parsed as nullable; `Commit`, `PullRequest`, and `ProjectV2`
    shapes are discriminated.
  - A null/non-code closer uses exactly one independently attributable commit or pull-request
    reference found in the issue's pre-closure comments.
  - With no unambiguous reference, every ask is recorded `unverified` and the issue is
    reopened with the reason stated in the ledger. No fabricated commit or PR is reported.
- [x] **Exclude non-action closures and stay idempotent**
  - `NOT_PLANNED` and `DUPLICATE` state reasons and duplicate/not-planned labels are skipped.
  - A closure identity already audited as comment/reopen is not re-emitted; a reopen that
    did not stick is retried without a duplicate ledger.
- [x] **Own the workflow configuration centrally**
  - `actions/issue-close-audit/action.yml` is a composite action in this repository.
  - `install` writes only the thin downstream trigger (`issues.closed`, hourly sweep, and
    manual dispatch) that passes repository, event issue, lookback, and ref.
- [x] **Keep the live diff boundary binary-safe**
  - The staged-diff gate processes non-UTF-8 vendored bytes without a decode crash when text
    findings are present in the same payload.

## Evidence

- `tests/test_issue_close_audit.py`, `tests/test_install.py`, `tests/test_doctor.py`, and
  `tests/test_gates.py`: 142 passed, 1 deselected.
- Live GraphQL parse against `dzackgarza/ai-review-ci`:
  `#296` null closer -> `none`; `#555` commit `b94030f`; `#551` merged PR #552.
- Live dry-run decisions:
  `#296 reopen` (no attributable diff), `#555 comment` (all asks covered),
  `#551 comment` (all asks covered).
- The full suite's only unrelated failure is the pre-existing missing `scripts/group-exec`
  in `tests/test_group_exec.py`.

## Policy alignment

- POLICY.NO_ADMIN_COMPLETION
- POLICY.NO_QC_SILENCING
- POLICY.NO_PARTIAL_SUCCESS

No local suppression surface, fallback success route, or weakened proof path is introduced.
