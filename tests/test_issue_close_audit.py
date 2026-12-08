"""Post-close auditor tests over real GitHub response shapes.

The fixtures reproduce the exact GraphQL ``ClosedEvent`` payloads observed on
live issues: a commit closer (#555), a pull-request closer (#551), a null
closer (#296), and a non-code ProjectV2 closer.  Every classification therefore
runs against the shape GitHub actually sends, not a hand-simplified stub.
"""

from typing import Any

import pytest

from ai_review_ci.issue_close_audit import (
    DiffFile,
    IssueComment,
    audit_marker,
    classify_asks,
    closure_key,
    exclusion_reason,
    extract_asks,
    plan_audit,
)
from ai_review_ci.issue_close_audit_gh import (
    CommitSummary,
    PullRequestSummary,
    SourceNotFound,
    audit_one,
    audit_sweep,
    comment_reference,
    decode_patch_bytes,
    parse_issue,
    resolve_evidence,
)

REPOSITORY = "dzackgarza/ai-review-ci"
CLOSED_AT = "2026-12-04T04:35:49Z"

COMMIT_CLOSER = {
    "__typename": "Commit",
    "oid": "b94030f63512669633da6f8d0cebf82408afc829",
    "url": "https://github.com/dzackgarza/ai-review-ci/commit/b94030f63512669633da6f8d0cebf82408afc829",
    "message": "fix: recognize Lean documentation syntax and unchanged Apache notices\n\nCloses #555.",
}

PR_CLOSER = {
    "__typename": "PullRequest",
    "number": 552,
    "title": "Preserve unchanged Sage Python GPL license notices",
    "url": "https://github.com/dzackgarza/ai-review-ci/pull/552",
    "mergedAt": "2026-12-03T15:20:16Z",
    "repository": {"nameWithOwner": REPOSITORY},
}

PROJECT_CLOSER = {"__typename": "ProjectV2", "id": "PVT_kwDOABcdef", "title": "Roadmap"}


def graphql_payload(
    *,
    number: int = 245,
    title: str = "Post-close auditor",
    body: str = "",
    closer: dict[str, Any] | None = None,
    state: str = "CLOSED",
    state_reason: str | None = "COMPLETED",
    labels: tuple[str, ...] = (),
    closed_at: str = CLOSED_AT,
    include_event: bool = True,
) -> dict[str, Any]:
    """Build the real GraphQL envelope, preserving the nullable closer."""
    issue: dict[str, Any] = {
        "number": number,
        "title": title,
        "state": state,
        "stateReason": state_reason,
        "body": body,
        "closedAt": closed_at if state == "CLOSED" else None,
        "labels": {"nodes": [{"name": name} for name in labels]},
        "timelineItems": {
            "nodes": (
                [
                    {
                        "__typename": "ClosedEvent",
                        "createdAt": closed_at,
                        "actor": {"login": "dzackgarza"},
                        "closer": closer,
                    }
                ]
                if include_event
                else []
            )
        },
    }
    return {"data": {"repository": {"issue": issue}}}


class FakeBackend:
    """In-memory ``AuditBackend``; the payloads stay real-shaped."""

    def __init__(
        self,
        payloads: dict[int, dict[str, Any]],
        *,
        commits: dict[str, CommitSummary] | None = None,
        commit_files: dict[str, tuple[DiffFile, ...]] | None = None,
        pull_requests: dict[int, PullRequestSummary] | None = None,
        pull_request_files: dict[int, tuple[DiffFile, ...]] | None = None,
        comments: dict[int, tuple[IssueComment, ...]] | None = None,
        sweep: tuple[int, ...] = (),
    ) -> None:
        self.payloads = payloads
        self.commits = commits or {}
        self._commit_files = commit_files or {}
        self.pull_requests = pull_requests or {}
        self._pull_request_files = pull_request_files or {}
        self._comments = comments or {}
        self.sweep = sweep
        self.posted: list[tuple[int, str]] = []
        self.reopened: list[int] = []

    def issue_and_closure(self, number: int):
        return parse_issue(self.payloads[number])

    def comments(self, number: int) -> tuple[IssueComment, ...]:
        return self._comments.get(number, ())

    def pull_request(self, repository: str, number: int) -> PullRequestSummary:
        if number not in self.pull_requests:
            raise SourceNotFound(str(number))
        return self.pull_requests[number]

    def pull_request_files(self, repository: str, number: int) -> tuple[DiffFile, ...]:
        if number not in self._pull_request_files:
            raise SourceNotFound(str(number))
        return self._pull_request_files[number]

    def commit(self, repository: str, sha: str) -> CommitSummary:
        if sha not in self.commits:
            raise SourceNotFound(sha)
        return self.commits[sha]

    def commit_files(self, repository: str, sha: str) -> tuple[DiffFile, ...]:
        return self._commit_files.get(sha, ())

    def recently_closed(self, since: str) -> tuple[int, ...]:
        return self.sweep

    def comment(self, number: int, body: str) -> None:
        self.posted.append((number, body))
        self._comments[number] = (
            *self._comments.get(number, ()),
            IssueComment(created_at="2026-12-05T00:00:00Z", body=body),
        )

    def reopen(self, number: int) -> None:
        self.reopened.append(number)
        issue = self.payloads[number]["data"]["repository"]["issue"]
        issue["state"] = "OPEN"
        issue["stateReason"] = None
        issue["closedAt"] = None


def commit_backend(
    *,
    body: str,
    files: tuple[DiffFile, ...],
    message: str = "fix: implement the work",
    comments: tuple[IssueComment, ...] = (),
    number: int = 245,
    title: str = "Post-close auditor",
) -> FakeBackend:
    sha = COMMIT_CLOSER["oid"]
    return FakeBackend(
        {number: graphql_payload(number=number, title=title, body=body, closer=COMMIT_CLOSER)},
        commits={sha: CommitSummary(message=message)},
        commit_files={sha: files},
        comments={number: comments},
    )


def pr_backend(
    *,
    body: str,
    files: tuple[DiffFile, ...],
    comments: tuple[IssueComment, ...] = (),
    number: int = 245,
) -> FakeBackend:
    return FakeBackend(
        {number: graphql_payload(number=number, body=body, closer=PR_CLOSER)},
        pull_requests={PR_CLOSER["number"]: PullRequestSummary(title=PR_CLOSER["title"], merged_at=PR_CLOSER["mergedAt"])},
        pull_request_files={PR_CLOSER["number"]: files},
        comments={number: comments},
    )


FULL_BODY = """## Requirements

- Implement `audit_closures` in `issue_close_audit.py`.
- Reconcile every closed issue against the closer diff.
- Reopen with a ledger when coverage is partial.
"""

FULL_FILES = (
    DiffFile(
        path="src/ai_review_ci/issue_close_audit.py",
        status="added",
        patch=("+def audit_closures():\n+    # reconcile every closed issue against the closer diff\n+    # reopen with a ledger when coverage is partial\n"),
    ),
)

# Real issue body and commit patch from #555 (commit b94030f).  The body has no
# Markdown ask heading; its acceptance standard is introduced by a mid-paragraph
# ``Acceptance:`` marker and the commit closes the issue with a code patch.
LEAN_BODY = (
    "The actual staged checker at 116cf0ae rejects both independently reproduced files from "
    "dzackgarza/lean-categories#77 at line 1, their unchanged complete Apache 2.0 legal notices. "
    "The same lexer classifies Lean `/-! ... -/` module documentation as ordinary Comment tokens, "
    "despite Lean treating it as syntax: "
    "https://lean-lang.org/doc/reference/latest/Source-Files-and-Modules/ and "
    "https://github.com/leanprover/lean4/blob/master/src/Lean/Parser/Command.lean (moduleDoc). The two "
    "affected files contain both module documentation and genuine ordinary comments; the latter must "
    "still be rejected. Acceptance: use real staged Git repositories and the normal pre-commit "
    "boundary; recognize the exact complete already-tracked unchanged structured legal notice, reject "
    "additions/edits/spoofs and adjacent ordinary comments, recognize the complete lexer-confirmed "
    "module docstring including balanced nesting without granting an exemption to ordinary comments, "
    "preserve staged/unstaged separation and all existing negative cases. Reproduce the actual "
    "downstream files and show that subsequent ordinary comment findings are not exempted. No "
    "consumer-side bypass or blanket Lean exemption. Reviewer owns the repair as a prerequisite of #77."
)
LEAN_TITLE = "Staged comment checker rejects Lean module documentation and existing Apache legal notices"
LEAN_MESSAGE = (
    "fix: recognize Lean documentation syntax and unchanged Apache notices\n"
    "\n"
    "Closes #555. Lean module documentation is syntax rather than whitespace; the generic lexer "
    "reports it as comments. Recognize complete balanced documentation at its actual lexer opener, "
    "and reuse unchanged_legal_notice for the complete leading Apache notice. The real staged files "
    "from lean-categories#77 now reject genuine ordinary comments at lines 311 and 560 instead of "
    "their license and documentation. Original red regression now passes all ten cases."
)
LEAN_FILES = (
    DiffFile(
        path="scripts/check_staged_comments.py",
        status="modified",
        patch=(
            "+LEAN_APACHE_NOTICE = re.compile(\n"
            '+    r"\\A/-\\n"\n'
            '+    r"Copyright \\(c\\) \\d{4} [^/\\n]+\\. All rights reserved\\.\\n"\n'
            '+    r"Released under Apache 2\\.0 license as described in the file LICENSE\\.\\n"\n'
            '+    r"-/(?=\\n|$)"\n'
            "+)\n"
            "+def lean_module_doc_end(source: str, offset: int) -> int:\n"
            '+    """Recognize balanced Lean module documentation at a lexer-confirmed opener."""\n'
            '+    if not source.startswith("/-!", offset):\n'
            "+        return offset\n"
            '+        is_lean = path.suffix == ".lean"\n'
        ),
    ),
)


def test_parse_commit_closer_uses_real_shape() -> None:
    issue, event = parse_issue(graphql_payload(body="body", closer=COMMIT_CLOSER))

    assert issue.number == 245
    assert issue.state == "CLOSED"
    assert event.provenance.kind == "commit"
    assert event.provenance.identifier == COMMIT_CLOSER["oid"]
    assert event.actor == "dzackgarza"


def test_parse_pull_request_closer_uses_real_shape() -> None:
    issue, event = parse_issue(graphql_payload(body="body", closer=PR_CLOSER))

    assert issue.number == 245
    assert event.provenance.kind == "pull_request"
    assert event.provenance.identifier == "552"
    assert event.provenance.repository == REPOSITORY


def test_parse_null_closer_is_explicitly_not_invented() -> None:
    issue, event = parse_issue(graphql_payload(body="body", closer=None))

    assert issue.state == "CLOSED"
    assert event.provenance.kind == "none"
    assert event.provenance.identifier == ""


def test_pull_request_closer_full_coverage_posts_confirmation() -> None:
    backend = pr_backend(body=FULL_BODY, files=FULL_FILES)

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "comment"
    assert backend.reopened == []
    (number, body) = backend.posted[0]
    assert number == 245
    assert audit_marker("comment", f"pull_request:552:{CLOSED_AT}") in body
    assert "coverage confirmed" in body
    assert "All 3 extracted ask(s) are covered" in body


def test_commit_closer_partial_coverage_reopens_with_ledger() -> None:
    body = "## Requirements\n\n- Implement `reopen_with_ledger` and `missing_widget`.\n"
    files = (
        DiffFile(
            path="src/ai_review_ci/issue_close_audit.py",
            status="modified",
            patch="+def reopen_with_ledger(reason):\n+    ...\n",
        ),
    )
    backend = commit_backend(body=body, files=files)

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    assert backend.reopened == [245]
    ledger = backend.posted[0][1]
    assert audit_marker("reopen", f"commit:{COMMIT_CLOSER['oid']}:{CLOSED_AT}") in ledger
    assert "| A1:" in ledger
    assert "| partial |" in ledger
    assert "**Result:** 1 partial." in ledger


def test_null_closer_reopens_without_inventing_a_diff() -> None:
    body = "## Requirements\n\n- Implement `reconcile_closer`.\n"
    backend = FakeBackend({245: graphql_payload(body=body, closer=None)})

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    assert backend.reopened == [245]
    ledger = backend.posted[0][1]
    assert "`ClosedEvent.closer` is null" in ledger
    assert "recorded every ask as unverified" in ledger
    assert "| unverified |" in ledger
    assert "Closed as completed by commit" not in ledger
    assert "Closed as completed by pull request" not in ledger


def test_missing_closing_commit_is_unverified_and_does_not_crash() -> None:
    body = "## Requirements\n\n- Implement `reconcile_closer`.\n"
    backend = FakeBackend({245: graphql_payload(body=body, closer=COMMIT_CLOSER)})

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    ledger = backend.posted[0][1]
    assert "closing commit no longer resolves" in ledger
    assert "implementation source named for this closure (commit" in ledger
    assert "`ClosedEvent.closer` is null" not in ledger
    assert "| unverified |" in ledger


def test_missing_closing_pull_request_is_unverified_and_does_not_crash() -> None:
    body = "## Requirements\n\n- Implement `reconcile_closer`.\n"
    backend = FakeBackend({245: graphql_payload(body=body, closer=PR_CLOSER)})

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    ledger = backend.posted[0][1]
    assert "closing pull request no longer resolves" in ledger
    assert "implementation source named for this closure (pull request 552" in ledger
    assert "`ClosedEvent.closer` is null" not in ledger
    assert "| unverified |" in ledger


def test_unmerged_closing_pull_request_is_unverified_and_named() -> None:
    body = "## Requirements\n\n- Implement `reconcile_closer`.\n"
    backend = FakeBackend(
        {245: graphql_payload(body=body, closer=PR_CLOSER)},
        pull_requests={PR_CLOSER["number"]: PullRequestSummary(title=PR_CLOSER["title"], merged_at=None)},
    )

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    ledger = backend.posted[0][1]
    assert "pull request was not merged" in ledger
    assert "implementation source named for this closure (pull request 552" in ledger
    assert "| unverified |" in ledger


def test_number_that_is_a_pull_request_is_skipped_not_crashed() -> None:
    class MissingIssueBackend(FakeBackend):
        def issue_and_closure(self, number: int):
            raise SourceNotFound("Could not resolve to an Issue with the number of 558.")

    backend = MissingIssueBackend({})

    outcome = audit_one(backend, REPOSITORY, 558)

    assert outcome.action == "skip"
    assert "no issue to audit" in outcome.reason
    assert backend.posted == []
    assert backend.reopened == []


def test_non_code_project_closer_reopens_with_named_kind() -> None:
    body = "## Requirements\n\n- Implement `reconcile_closer`.\n"
    backend = FakeBackend({245: graphql_payload(body=body, closer=PROJECT_CLOSER)})

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    ledger = backend.posted[0][1]
    assert "non-code closer (ProjectV2)" in ledger
    assert "recorded every ask as unverified" in ledger


@pytest.mark.parametrize("state_reason", ["NOT_PLANNED", "DUPLICATE"])
def test_not_planned_and_duplicate_closures_are_untouched(state_reason: str) -> None:
    backend = FakeBackend({245: graphql_payload(body=FULL_BODY, closer=COMMIT_CLOSER, state_reason=state_reason)})

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "skip"
    assert state_reason.lower() in outcome.reason.lower()
    assert backend.posted == []
    assert backend.reopened == []


def test_excluded_label_and_open_issue_are_untouched() -> None:
    closed = parse_issue(graphql_payload(body=FULL_BODY, closer=COMMIT_CLOSER, labels=("duplicate",)))[0]
    open_issue = parse_issue(graphql_payload(body=FULL_BODY, closer=None, state="OPEN", state_reason=None))[0]

    assert exclusion_reason(closed) is not None
    assert exclusion_reason(open_issue) == "issue is not closed"


def test_issue_without_asks_is_trivial_and_skipped() -> None:
    backend = FakeBackend({245: graphql_payload(body="", closer=COMMIT_CLOSER)})

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "skip"
    assert outcome.reason == "no verbatim asks; trivial closure"
    assert backend.posted == []


def test_absorbed_history_is_not_part_of_the_acceptance_standard() -> None:
    body = "## Acceptance criteria\n\n- Ship `audit_closures`.\n\n## Absorbed: unrelated work (#1)\n\n## Acceptance Criteria\n\n- Implement `unrelated_history_gate`.\n"

    asks = extract_asks(body)

    assert [ask.text for ask in asks] == ["Ship `audit_closures`."]


def test_absorbed_history_without_ask_sections_is_excluded_from_fallback() -> None:
    body = "## Problem\n\nSomething happened in the work unit.\n\n## Absorbed: old work (#1)\n\n- Implement `old_thing`.\n"

    asks = extract_asks(body)

    assert all("old_thing" not in ask.text for ask in asks)


def test_mid_paragraph_acceptance_marker_is_the_active_ask() -> None:
    body = (
        "The checker reported the wrong thing and the narrative explains why.\n\n"
        "Acceptance: preserve the leading notice and reject ordinary comments. "
        "Plan: implement it in the checker.\n"
    )

    asks = extract_asks(body, title="Preserve the notice")

    assert [ask.text for ask in asks] == ["preserve the leading notice and reject ordinary comments."]
    assert asks[0].source == "Acceptance"


def test_title_is_the_ask_when_no_acceptance_marker_exists() -> None:
    body = "## Observed\n\nNarrative only.\n\n## Candidate mechanisms\n\n1. `first_cause`\n2. `second_cause`\n"

    asks = extract_asks(body, title="Fix the observed failure")

    assert [ask.text for ask in asks] == ["Fix the observed failure"]
    assert asks[0].source == "title"


def test_acceptance_criteria_take_precedence_over_design_sketch() -> None:
    body = (
        "## Fix (design sketch — needs scoping)\n\n"
        "Fetch the closer and reconcile the diff.\n\n"
        "## Acceptance criteria (initial)\n\n"
        "- Every closure gets a comment or a reopen ledger.\n"
        "- Not-planned and duplicate closures are untouched.\n"
    )

    asks = extract_asks(body, title="Post-close auditor")

    assert [ask.text for ask in asks] == [
        "Every closure gets a comment or a reopen ledger.",
        "Not-planned and duplicate closures are untouched.",
    ]
    assert {ask.source for ask in asks} == {"Acceptance criteria (initial)"}


def test_bot_footer_is_not_an_ask() -> None:
    body = "## Requirements\n\n- Implement `widget_parser`.\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"

    asks = extract_asks(body, title="Implement the widget parser")

    assert [ask.text for ask in asks] == ["Implement `widget_parser`."]


def test_trailing_scope_note_in_a_bulleted_acceptance_section_is_not_an_ask() -> None:
    body = (
        "## Acceptance\n\n"
        "- Reuse the scoped authenticated metadata step to acquire all caller issue states.\n"
        "- Verify normal hosted QC and exact-head publication; rerun the blocked diagnostic.\n"
        "\n"
        "Reviewer-owned repair under hourly PR review; do not claim as a new implementation-worker issue.\n"
    )

    asks = extract_asks(body)

    assert [ask.text for ask in asks] == [
        "Reuse the scoped authenticated metadata step to acquire all caller issue states.",
        "Verify normal hosted QC and exact-head publication; rerun the blocked diagnostic.",
    ]


def test_prose_only_acceptance_section_keeps_its_paragraph_ask() -> None:
    body = "## Acceptance\n\nBoth generated-config invariant tests pass on main, and regenerating produces no diff.\n"

    asks = extract_asks(body)

    assert [ask.text for ask in asks] == ["Both generated-config invariant tests pass on main, and regenerating produces no diff."]


def test_narrative_body_without_ask_section_audits_the_title() -> None:
    body = "## Observed\n\nThe widget parser rejected a valid tag.\n\n## Candidate mechanisms\n\n1. `parse_tag`\n"
    files = (
        DiffFile(
            path="src/widget/parser.py",
            status="modified",
            patch="+def parse_tag(source):\n+    return source\n",
        ),
    )
    backend = commit_backend(
        body=body,
        files=files,
        title="Fix the widget parser",
        message="fix: parse valid widget tags",
    )

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "comment", outcome.reason
    assert "all 1 ask(s) covered" in outcome.reason


def test_unanchored_ask_with_unrelated_diff_reopens() -> None:
    body = "## Acceptance\n\n- Support the widget renderer and the gadget parser.\n"
    files = (
        DiffFile(
            path="README.md",
            status="modified",
            patch="+This paragraph only mentions support in passing.\n",
        ),
    )
    backend = commit_backend(body=body, files=files)

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen", outcome.reason
    assert backend.reopened == [245]
    ledger = backend.posted[0][1]
    assert "| partial |" in ledger


def test_observed_lean_closure_is_confirmed_not_reopened() -> None:
    backend = commit_backend(body=LEAN_BODY, files=LEAN_FILES, message=LEAN_MESSAGE, title=LEAN_TITLE)

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "comment", outcome.reason
    assert backend.reopened == []
    confirmation = backend.posted[0][1]
    assert "coverage confirmed" in confirmation
    assert "| done |" in confirmation


def test_repeated_confirmation_run_is_idempotent() -> None:
    backend = pr_backend(body=FULL_BODY, files=FULL_FILES)

    first = audit_one(backend, REPOSITORY, 245)
    second = audit_one(backend, REPOSITORY, 245)

    assert first.action == "comment"
    assert second.action == "skip"
    assert second.reason.startswith("already audited as comment")
    assert len(backend.posted) == 1
    assert backend.reopened == []


def test_reopen_is_not_repeated_after_the_issue_is_open() -> None:
    body = "## Requirements\n\n- Implement `missing_widget`.\n"
    backend = commit_backend(body=body, files=FULL_FILES)

    assert audit_one(backend, REPOSITORY, 245).action == "reopen"
    assert audit_one(backend, REPOSITORY, 245).action == "skip"
    assert backend.reopened == [245]
    assert len(backend.posted) == 1


def test_comment_reference_is_independently_attributable_evidence() -> None:
    body = "## Requirements\n\n- Implement `audit_closures` in `issue_close_audit.py`.\n"
    comments = (
        IssueComment(
            created_at="2026-12-03T10:00:00Z",
            body="Implemented in https://github.com/dzackgarza/ai-review-ci/pull/552",
        ),
    )
    backend = FakeBackend(
        {245: graphql_payload(body=body, closer=None)},
        pull_requests={552: PullRequestSummary(title=PR_CLOSER["title"], merged_at=PR_CLOSER["mergedAt"])},
        pull_request_files={552: FULL_FILES},
        comments={245: comments},
    )

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "comment"
    assert backend.reopened == []
    confirmation = backend.posted[0][1]
    assert "single independently attributable reference" in confirmation


def test_comment_reference_accepts_a_commit_url() -> None:
    body = "## Requirements\n\n- Implement `audit_closures` in `issue_close_audit.py`.\n"
    sha = COMMIT_CLOSER["oid"]
    comments = (
        IssueComment(
            created_at="2026-12-03T10:00:00Z",
            body=f"Implemented in https://github.com/dzackgarza/ai-review-ci/commit/{sha}",
        ),
    )
    backend = FakeBackend(
        {245: graphql_payload(body=body, closer=None)},
        commits={sha: CommitSummary(message="fix: implement audit closures")},
        commit_files={sha: FULL_FILES},
        comments={245: comments},
    )

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "comment"
    assert backend.reopened == []
    assert "single independently attributable reference" in backend.posted[0][1]


def test_null_closer_comment_reference_uses_the_same_per_ask_standard() -> None:
    body = "## Requirements\n\n- Implement `audit_closures` and `missing_widget`.\n"
    comments = (
        IssueComment(
            created_at="2026-12-03T10:00:00Z",
            body="Implemented in https://github.com/dzackgarza/ai-review-ci/pull/552",
        ),
    )
    files = (
        DiffFile(
            path="src/ai_review_ci/issue_close_audit.py",
            status="modified",
            patch="+def audit_closures():\n+    ...\n",
        ),
    )
    backend = FakeBackend(
        {245: graphql_payload(body=body, closer=None)},
        pull_requests={552: PullRequestSummary(title=PR_CLOSER["title"], merged_at=PR_CLOSER["mergedAt"])},
        pull_request_files={552: files},
        comments={245: comments},
    )

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    assert backend.reopened == [245]
    ledger = backend.posted[0][1]
    assert "single independently attributable reference" in ledger
    assert "| partial |" in ledger


def test_ambiguous_comment_references_leave_every_ask_unverified() -> None:
    body = "## Requirements\n\n- Implement `audit_closures`.\n"
    comments = (
        IssueComment(created_at="2026-12-03T10:00:00Z", body="See https://github.com/dzackgarza/ai-review-ci/pull/1"),
        IssueComment(created_at="2026-12-03T11:00:00Z", body="Or https://github.com/dzackgarza/ai-review-ci/pull/2"),
    )
    backend = FakeBackend({245: graphql_payload(body=body, closer=None)}, comments={245: comments})

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    ledger = backend.posted[0][1]
    assert "`ClosedEvent.closer` is null" in ledger
    assert "| unverified |" in ledger
    assert "pull/1" not in ledger
    assert "pull/2" not in ledger


def test_ambiguous_comment_references_are_not_guessed() -> None:
    comments = (
        IssueComment(created_at="2026-12-03T10:00:00Z", body="See https://github.com/dzackgarza/ai-review-ci/pull/1"),
        IssueComment(created_at="2026-12-03T11:00:00Z", body="Or https://github.com/dzackgarza/ai-review-ci/pull/2"),
    )

    reference = comment_reference(comments, REPOSITORY, CLOSED_AT)

    assert reference is None


def test_comment_reference_after_closure_is_ignored() -> None:
    comments = (
        IssueComment(
            created_at="2026-12-05T00:00:00Z",
            body="Follow-up https://github.com/dzackgarza/ai-review-ci/pull/552",
        ),
    )

    assert comment_reference(comments, REPOSITORY, CLOSED_AT) is None


def test_auditor_own_ledger_is_not_evidence_for_a_null_closure() -> None:
    marker = audit_marker("reopen", f"commit:{COMMIT_CLOSER['oid']}")
    ledger = f"{marker}\n## Post-close closure audit: reopened\n\nClosed as completed by commit `{COMMIT_CLOSER['oid']}` ({COMMIT_CLOSER['url']})."
    comments = (IssueComment(created_at="2026-12-03T10:00:00Z", body=ledger),)

    reference = comment_reference(comments, REPOSITORY, CLOSED_AT)

    assert reference is None


def test_binary_patch_bytes_do_not_crash() -> None:
    payload = b"Binary files a/font.woff and b/font.woff differ\n\xe0\xff\xfe"

    text = decode_patch_bytes(payload)

    assert "Binary files" in text
    assert "\ufffd" in text


def test_binary_diff_file_classification_does_not_crash() -> None:
    asks = extract_asks("## Requirements\n\n- Implement `reopen_with_ledger`.\n")
    files = (DiffFile(path="assets/font.woff", status="modified", patch="", binary=True),)

    coverage = classify_asks(asks, files, "")

    assert coverage[0].classification == "untouched"


def test_scheduled_sweep_visits_recent_closures() -> None:
    bodies = {245: "## Requirements\n\n- Implement `audit_closures` in `issue_close_audit.py`.\n", 246: ""}
    backend = FakeBackend(
        {
            245: graphql_payload(number=245, body=bodies[245], closer=COMMIT_CLOSER),
            246: graphql_payload(number=246, body=bodies[246], closer=COMMIT_CLOSER),
        },
        commits={COMMIT_CLOSER["oid"]: CommitSummary(message="fix: audit closures")},
        commit_files={COMMIT_CLOSER["oid"]: FULL_FILES},
        sweep=(245, 246),
    )

    outcomes = audit_sweep(backend, REPOSITORY, since_hours=48)

    assert [(outcome.issue, outcome.action) for outcome in outcomes] == [(245, "comment"), (246, "skip")]


def test_plan_retries_a_reopen_that_did_not_stick() -> None:
    issue, event = parse_issue(graphql_payload(body=FULL_BODY, closer=COMMIT_CLOSER))
    coverage = classify_asks(extract_asks(FULL_BODY), FULL_FILES, "")

    plan = plan_audit(issue, event, coverage, prior="reopen")

    assert plan.action == "reopen"
    assert plan.body == ""
    assert plan.marker == audit_marker("reopen", closure_key(event))


def test_stalled_reopen_for_the_same_closure_is_retried_without_a_second_ledger() -> None:
    body = "## Requirements\n\n- Implement `missing_widget`.\n"
    key = f"commit:{COMMIT_CLOSER['oid']}:{CLOSED_AT}"
    comments = (IssueComment(created_at="2026-12-05T00:00:00Z", body=audit_marker("reopen", key)),)
    backend = commit_backend(body=body, files=FULL_FILES, comments=comments)

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    assert outcome.reason == "previous reopen did not stick; retry reopen"
    assert backend.posted == []
    assert backend.reopened == [245]


def test_second_closure_by_the_same_closer_is_audited_with_a_fresh_ledger() -> None:
    body = "## Requirements\n\n- Implement `missing_widget`.\n"
    older = audit_marker("reopen", f"commit:{COMMIT_CLOSER['oid']}:2026-12-01T00:00:00Z")
    comments = (IssueComment(created_at="2026-12-01T00:00:00Z", body=older),)
    backend = commit_backend(body=body, files=FULL_FILES, comments=comments)

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    assert outcome.reason == "one or more asks are not covered by the closer's diff"
    assert len(backend.posted) == 1
    assert audit_marker("reopen", f"commit:{COMMIT_CLOSER['oid']}:{CLOSED_AT}") in backend.posted[0][1]
