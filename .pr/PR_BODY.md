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
- Absorbed contracts: #239, #270, #286. Their named surfaces no longer exist on `main`, so
  there is no live code path for this branch to change:
  - #239 (`ai-review/general` stale annotations): the general review channel was deleted in
    #382 (`37c8bd8`), and no workflow on `main` emits `ai-review/general` check runs.
  - #270 (`thread-resolution` ledger): the gate was deleted in `14cbab4`.
  - #286 (`check-deterministic-diff` binary crash): the checker was retired in `3560714`.
    The live staged-diff boundary decodes with `errors="surrogateescape"`
    (`src/ai_review_ci/gates.py`), and this branch's regression test proves text findings in
    the same payload still reach validation beside non-UTF-8 vendored bytes.
  - Checked on the merged tree: `git grep -n` finds no live implementation reference to
    `ai-review/general`, `check-review-threads`, `thread-resolution`, or
    `check-deterministic-diff` outside `archives/`. The only remaining
    `thread-resolution` matches are prose links under `skills/pr-feedback-triage/`, and
    `ai-review/general` appears only in this PR body. These absorbed surfaces have no
    downstream behavior left to change.

## Claim map

- [x] **Reconcile every completed closure per ask**
  - `extract_asks` prefers explicit acceptance criteria, falls back to requirements, and
    ignores absorbed history and bot footers. A prose paragraph in a section that
    enumerates its asks as a list is scope or ownership context, not an extra ask.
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
  - A closure event (closer plus `ClosedEvent.createdAt`) already audited as comment or
    reopen is not re-emitted; a reopen that did not stick for that same event is retried
    without a duplicate ledger. A later closure of the issue, even by the same commit or
    pull request, is a new closure event and receives its own ledger, so every closure is
    recorded instead of being mistaken for a stalled retry.
- [x] **Own the workflow configuration centrally**
  - `actions/issue-close-audit/action.yml` is a composite action in this repository.
  - `install` writes only the thin downstream trigger (`issues.closed`, hourly sweep, and
    manual dispatch) that passes repository, event issue, lookback, and ref.
- [x] **Keep the live diff boundary binary-safe**
  - The staged-diff gate processes non-UTF-8 vendored bytes without a decode crash when text
    findings are present in the same payload.

## Evidence

- `tests/test_issue_close_audit.py`, `tests/test_install.py`, `tests/test_doctor.py`, and
  `tests/test_gates.py`: 148 passed, 1 deselected.
- The real staged-diff boundary (`check_staged_bypass`) is exercised with a fake git
  payload containing a vendored non-UTF-8 binary file and a text suppression finding in
  the same diff: the boundary decodes without a crash and still reports
  `src/app.py:1: no-coverage-pragma: POLICY.NO_QC_SILENCING`.
- Live GraphQL parse against `dzackgarza/ai-review-ci`:
  `#296` null closer -> `none`; `#555` commit `b94030f`; `#551` merged PR #552.
- Live dry-run decisions (`ai-review-ci audit-closures --repo dzackgarza/ai-review-ci
  --issue N --dry-run`):
  `#296 reopen` (no attributable diff), `#555 comment` (all asks covered),
  `#551 comment` (all asks covered), `#239/#270/#286 skip` (`DUPLICATE`), and `#245
  skip` (still open). A null closer with exactly one commit URL in a pre-closure
  comment is also covered by the suite and reconciled through the same per-ask
  standard.
- The closure key now includes the `ClosedEvent` timestamp. Regression tests prove both
  sides: a stalled reopen for the same event retries without a second ledger, and a second
  closure by the same closer is audited with a fresh ledger.
- A 168-hour sweep over this repository's real closures returned 16 decisions without a
  crash. The sweep exposed one false reopen (#563): its acceptance list is followed by a
  scope note, which was counted as a fifth ask. The note is now excluded from the ask
  set, and the same live sweep reports `#563 comment` (all 4 asks covered) with every
  other decision unchanged.
- Local full suite: 848 passed, 15 failed, 33 deselected. None of the 15 touch this branch's diff:
  missing `scripts/group-exec` (pre-existing), Docker/Sage-container tests in this runner,
  and `tests/test_tripwire_index.py`, which fails identically on `origin/main`
  (`rule py-no-any-type message must equal its policy_code` in the unmodified
  `tool-configs/semgrep.yml`).
- Ruff check/format are debt-tier CI checks; the touched test files carry pre-existing
  unformatted lines from `main`. The new auditor modules are ruff-clean.

## Policy alignment

- POLICY.NO_ADMIN_COMPLETION
- POLICY.NO_QC_SILENCING
- POLICY.NO_PARTIAL_SUCCESS

No local suppression surface, fallback success route, or weakened proof path is introduced.
