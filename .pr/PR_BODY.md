<!-- policy-alignment-gate -->

## Intended result

Every completed, non-trivial issue closure in a wired repository is reconciled against the
closer's actual diff. The issue's verbatim acceptance asks are classified per ask, and the
closure either gets a coverage-confirming comment or is reopened with a deterministic
done/partial/untouched/unverified ledger. The closer can be a keyword-closing commit, a merged
pull request, or a closure with no `ClosedEvent.closer` (for example `gh issue close`,
project-driven closure, or a cross-machine closure).

## Scope

- Included: the `audit-closures` command, its pure decision surface, the GitHub GraphQL/diff
  boundary, the central composite action, the thin installed trigger, and regression tests over
  real GitHub shapes.
- Excluded: downstream repository checkouts. Downstream repos carry only the installed trigger
  and delegate the auditor to this repository.

## GitHub tracking

- Target work unit: Closes #245.
- Milestone: Review delivery state machine.
- Absorbed contracts: #239, #270, #286. Their named surfaces no longer exist on `main`, so there
  is no live code path for this branch to change:
  - #239 (`ai-review/general` stale annotations): the general review channel was deleted in #382
    (`37c8bd8`); no workflow on `main` emits `ai-review/general` check runs.
  - #270 (`thread-resolution` ledger): the gate was deleted in `14cbab4`.
  - #286 (`check-deterministic-diff` binary crash): the checker was retired in `3560714`. The
    live staged-diff boundary decodes with `errors="surrogateescape"`
    (`src/ai_review_ci/gates.py`), and this branch's regression test proves text findings in the
    same payload still reach validation beside non-UTF-8 vendored bytes.
  - Checked on the merged tree: `git grep -n` finds no live implementation reference to
    `ai-review/general`, `check-review-threads`, `thread-resolution`, or
    `check-deterministic-diff` outside `archives/`.

## Specification-audit findings resolved

The 2026-12-08 re-audit of `79b2d0c` (comment `7213907781`) raised one CRITICAL and five HIGH
findings. This revision addresses each with an executable regression.

- **AIRC-245-E02 (CRITICAL) — false semantic coverage.**
  `classify_asks` now judges the *direction* of the added change, not token overlap. `done`
  requires every anchor on an added non-comment line (or a changed path) and no
  opposite-direction signal; a behavioural ask with no anchor requires an added executable test
  whose assertion exercises the ask. Regression: `validate_token` asked to reject expired tokens
  while the diff returns `True` is `unverified` and reopens; mention-only comments and deleted
  implementations never confirm, and a multi-anchor ask whose second anchor appears only in a
  comment stays `partial`.
- **AIRC-245-F01 (HIGH) — unattributable provenance.**
  A comment reference is evidence only when the author is trusted (closer, owner/member/
  collaborator, or the automation identity), the comment was written and last edited before the
  closure, it carries an affirmative completion assertion, it contains no contradiction, and the
  referenced commit/PR predates the closure. Regressions cover unrelated/contradicted references,
  edits after closure, merges after closure, and untrusted authors.
- **AIRC-245-E03 (HIGH) — every-closure event coverage.**
  The installed trigger passes `github.event.issue.closed_at`; the auditor selects that exact
  `ClosedEvent` instead of `nodes[-1]`. The scheduled backstop enumerates closure events (not
  currently-closed issues) and audits reopened issues for the event that fired. A hint whose event
  is no longer in the timeline is skipped rather than mis-audited. Regressions cover delayed jobs,
  rapid closures, reopened-issue sweeps, repeated delivery, and a missing triggering event.
- **AIRC-245-E04 (HIGH) — acceptance extraction.**
  Binding prose beside a bulleted acceptance list is preserved when it carries a normative modal;
  a trailing scope note is still excluded. An `## Absorbed` block is excluded only when the whole
  appended region is retired; a region that still declares an active obligation keeps its asks.
- **AIRC-245-E05 (HIGH) — incomplete diff evidence.**
  `DiffEvidence` carries an explicit completeness signal. Missing patches and documented GitHub
  file caps mark the corpus incomplete, so an unmatched ask becomes `unverified` rather than
  `untouched`; text coverage beside a binary file is still evaluated.
- **AIRC-245-F06 (HIGH) — audit-record authority.**
  `prior_action` accepts a marker only from the central auditor identity. A marker in any other
  author's comment is ignored, so a forged marker cannot suppress a required audit.

## Claim map

- [x] **Reconcile every completed closure per ask**
  - `extract_asks` prefers explicit acceptance criteria, preserves binding prose, and excludes
    retired absorbed history and bot footers.
  - `classify_asks` marks each ask `done`, `partial`, `untouched`, or `unverified` against the
    added lines of the closer's diff.
  - All asks covered -> coverage-confirming comment. Any ask not covered -> deterministic ledger
    plus reopen.
- [x] **Handle the null / non-code closer without inventing a diff**
  - `ClosedEvent.closer` is parsed as nullable; `Commit`, `PullRequest`, and `ProjectV2` shapes are
    discriminated.
  - A null/non-code closer uses exactly one independently attributable, pre-closure reference.
  - With no unambiguous reference, every ask is recorded `unverified` and the issue is reopened.
- [x] **Exclude non-action closures and stay idempotent**
  - `NOT_PLANNED` and `DUPLICATE` state reasons and labels are skipped.
  - Idempotency is keyed by closer plus `ClosedEvent.createdAt` and authenticated by author.
- [x] **Own the workflow configuration centrally**
  - `actions/issue-close-audit/action.yml` is a composite action in this repository.
  - `install` writes only the thin downstream trigger that passes repository, event issue, closure
    timestamp, lookback, and ref.

## Evidence

- Focused regression suite at this commit: `tests/test_issue_close_audit.py`,
  `tests/test_install.py`, `tests/test_doctor.py`, `tests/test_gates.py` ->
  **169 passed, 1 deselected**.
- Repository correctness syntax gate at `56e3da8`:
  `DIFF_COVER_BASE=origin/main just -f justfiles/python.just -d . _python-syntax` -> exit 0 over
  the 8 changed Python files. The remaining ruff lint/format findings in those files are
  `debt`, not `correctness`, under `scripts/ci-triage.py`; they are retained as nonblocking
  diagnostics rather than edited inside this implementation.
- Full local suite: **860 passed, 23 failed, 33 deselected**. None of the 23 touch this branch's
  diff: missing `scripts/group-exec`; GitHub rate limiting in `tests/test_qc_xfail_issues.py`;
  Docker/Sage-container tests in this runner; semgrep network exceptions; and
  `tests/test_tripwire_index.py`, which fails identically on `origin/main` (`rule py-no-any-type
  message must equal its policy_code` in the unmodified `tool-configs/semgrep.yml`).
- Live scheduled-backstop sweep at `cda25b6`
  (`audit-closures --repo dzackgarza/ai-review-ci --since-hours 168 --dry-run`): 15 closure
  events enumerated, exit 0, 8 coverage comments (`#367 #437 #438 #439 #441 #551 #557 #559`) and
  7 reopens (`#365 #435 #548 #550 #553 #555 #563`), no crash or truncated corpus. The same
  decisions hold after the every-anchor requirement, so the stricter check introduces no false
  reopen on the live corpus.
- Live read-only dry runs against `dzackgarza/ai-review-ci` with the stricter standard:
  `#551 comment` (all asks covered); `#296`, `#555`, `#563` reopen (no deterministic
  added-line/test evidence for their prose asks). The stricter result is intentional: lexical
  overlap is no longer reported as semantic coverage.
- Live GraphQL parse against `dzackgarza/ai-review-ci`: `#296` null closer -> `none`;
  `#555` commit `b94030f`; `#551` merged PR #552.
- A null closer with exactly one trusted, affirmative, pre-closure commit URL is reconciled
  through the same per-ask standard and posts a confirmation.

## Policy alignment

- POLICY.NO_ADMIN_COMPLETION
- POLICY.NO_QC_SILENCING
- POLICY.NO_PARTIAL_SUCCESS

No local suppression surface, fallback success route, or weakened proof path is introduced.
