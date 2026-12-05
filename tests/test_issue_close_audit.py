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
        "title": "Post-close auditor",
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
) -> FakeBackend:
    sha = COMMIT_CLOSER["oid"]
    return FakeBackend(
        {number: graphql_payload(number=number, body=body, closer=COMMIT_CLOSER)},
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
        patch=(
            "+def audit_closures():\n"
            "+    # reconcile every closed issue against the closer diff\n"
            "+    # reopen with a ledger when coverage is partial\n"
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
    assert audit_marker("comment", "pull_request:552") in body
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
    assert audit_marker("reopen", f"commit:{COMMIT_CLOSER['oid']}") in ledger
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
    assert "| unverified |" in ledger


def test_missing_closing_pull_request_is_unverified_and_does_not_crash() -> None:
    body = "## Requirements\n\n- Implement `reconcile_closer`.\n"
    backend = FakeBackend({245: graphql_payload(body=body, closer=PR_CLOSER)})

    outcome = audit_one(backend, REPOSITORY, 245)

    assert outcome.action == "reopen"
    ledger = backend.posted[0][1]
    assert "closing pull request no longer resolves" in ledger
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
    body = (
        "## Acceptance criteria\n\n"
        "- Ship `audit_closures`.\n"
        "\n"
        "## Absorbed: unrelated work (#1)\n\n"
        "## Acceptance Criteria\n\n"
        "- Implement `unrelated_history_gate`.\n"
    )

    asks = extract_asks(body)

    assert [ask.text for ask in asks] == ["Ship `audit_closures`."]


def test_absorbed_history_without_ask_sections_is_excluded_from_fallback() -> None:
    body = "## Problem\n\nSomething happened in the work unit.\n\n## Absorbed: old work (#1)\n\n- Implement `old_thing`.\n"

    asks = extract_asks(body)

    assert all("old_thing" not in ask.text for ask in asks)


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
