"""GitHub boundary for the post-close issue auditor.

The pure decision surface lives in ``issue_close_audit``.  This module parses
real GitHub shapes into that surface, resolves the closer's diff, and performs
the audited remediation (a coverage comment or a reopen ledger).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from ai_review_ci.issue_close_audit import (
    MARKER_PREFIX,
    AuditOutcome,
    ClosureEvent,
    DiffFile,
    IssueComment,
    IssueSnapshot,
    Provenance,
    audit_marker,
    classify_asks,
    closure_key,
    decode_patch_bytes,
    exclusion_reason,
    extract_asks,
    plan_audit,
    prior_action,
)

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_PR_URL_RE = re.compile(r"https://github\.com/([^/\s]+)/([^/\s]+)/pull/(\d+)")
_COMMIT_URL_RE = re.compile(r"https://github\.com/([^/\s]+)/([^/\s]+)/commit/([0-9a-fA-F]{7,40})")

_ISSUE_QUERY = """
query ClosedIssueAudit($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    issue(number: $number) {
      number
      title
      state
      stateReason
      body
      closedAt
      labels(first: 100) { nodes { name } }
      timelineItems(last: 20, itemTypes: [CLOSED_EVENT]) {
        nodes {
          __typename
          ... on ClosedEvent {
            createdAt
            actor { login }
            closer {
              __typename
              ... on Commit { oid url message }
              ... on PullRequest { number title url mergedAt repository { nameWithOwner } }
              ... on ProjectV2 { id title }
            }
          }
        }
      }
    }
  }
}
"""


class SourceNotFound(Exception):
    """A referenced commit or pull request does not exist (HTTP 404)."""


class PullRequestSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    merged_at: str | None


class CommitSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    message: str


class AuditBackend(Protocol):
    """The network surface the auditor depends on."""

    def issue_and_closure(self, number: int) -> tuple[IssueSnapshot, ClosureEvent]: ...
    def comments(self, number: int) -> tuple[IssueComment, ...]: ...
    def pull_request(self, repository: str, number: int) -> PullRequestSummary: ...
    def pull_request_files(self, repository: str, number: int) -> tuple[DiffFile, ...]: ...
    def commit(self, repository: str, sha: str) -> CommitSummary: ...
    def commit_files(self, repository: str, sha: str) -> tuple[DiffFile, ...]: ...
    def recently_closed(self, since: str) -> tuple[int, ...]: ...
    def comment(self, number: int, body: str) -> None: ...
    def reopen(self, number: int) -> None: ...


def first_line(text: str) -> str:
    return text.split("\n", 1)[0]


def _dict(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TypeError(f"expected a JSON object, got {type(value).__name__}")
    return value


def _list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError(f"expected a JSON array, got {type(value).__name__}")
    return value


def _str(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError(f"expected a JSON string, got {type(value).__name__}")
    return value


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    return _str(value)


def parse_issue(payload: dict[str, Any]) -> tuple[IssueSnapshot, ClosureEvent]:
    """Parse the GraphQL issue payload, including a nullable ClosedEvent closer."""
    data = _dict(payload["data"])
    repository = _dict(data["repository"])
    issue_value = repository["issue"]
    if issue_value is None:
        raise SourceNotFound("number is a pull request, not an issue")
    issue = _dict(issue_value)
    labels = tuple(_str(_dict(node)["name"]) for node in _list(_dict(issue["labels"])["nodes"]))
    timeline = _dict(issue["timelineItems"])
    nodes = _list(timeline["nodes"])
    closed_at = _str(issue["closedAt"]) if issue["closedAt"] is not None else ""
    state = _str(issue["state"])
    snapshot = IssueSnapshot(
        number=int(issue["number"]),
        title=_str(issue["title"]),
        state="CLOSED" if state == "CLOSED" else "OPEN",
        state_reason=_optional_str(issue["stateReason"]),
        body=_str(issue["body"]),
        labels=labels,
        closed_at=closed_at,
        actor="",
    )
    if not nodes:
        return snapshot, ClosureEvent(created_at=closed_at, provenance=Provenance(kind="none", detail="no ClosedEvent"))
    event = _dict(nodes[-1])
    actor = _dict(event["actor"])
    actor_login = _str(actor["login"])
    snapshot = snapshot.model_copy(update={"actor": actor_login})
    return snapshot, ClosureEvent(
        created_at=_str(event["createdAt"]),
        actor=actor_login,
        provenance=_provenance(event["closer"]),
    )


def _provenance(closer: Any) -> Provenance:
    if closer is None:
        return Provenance(kind="none", detail="")
    value = _dict(closer)
    typename = _str(value["__typename"])
    if typename == "Commit":
        return Provenance(
            kind="commit",
            identifier=_str(value["oid"]),
            url=_str(value["url"]),
            detail=first_line(_str(value["message"])),
        )
    if typename == "PullRequest":
        repository = _dict(value["repository"])
        return Provenance(
            kind="pull_request",
            repository=_str(repository["nameWithOwner"]),
            identifier=str(int(value["number"])),
            url=_str(value["url"]),
            detail=_str(value["title"]),
        )
    return Provenance(kind="none", detail=typename)


class GhBackend:
    """``gh``-backed implementation of the auditor's network surface."""

    def __init__(self, repository: str) -> None:
        if _REPO_RE.fullmatch(repository) is None:
            raise ValueError(f"invalid repository {repository!r}; expected owner/name")
        self.repository = repository

    def _run(self, arguments: Sequence[str], *, stdin: bytes | None = None) -> bytes:
        result = subprocess.run(["gh", *arguments], capture_output=True, input=stdin)
        if result.returncode != 0:
            message = decode_patch_bytes(result.stderr).strip()
            if "HTTP 404" in message or "Not Found" in message or "Could not resolve to an Issue" in message:
                raise SourceNotFound(message)
            raise RuntimeError(f"gh {' '.join(arguments)} failed: {message}")
        return result.stdout

    def _json(self, arguments: Sequence[str], *, stdin: bytes | None = None) -> Any:
        return json.loads(decode_patch_bytes(self._run(arguments, stdin=stdin)))

    def _pages(self, path: str) -> list[Any]:
        payload = self._json(["api", "--paginate", "--slurp", path])
        items: list[Any] = []
        for page in _list(payload):
            items.extend(_list(page))
        return items

    def issue_and_closure(self, number: int) -> tuple[IssueSnapshot, ClosureEvent]:
        owner, name = self.repository.split("/", 1)
        payload = self._json(
            [
                "api",
                "graphql",
                "-f",
                f"query={_ISSUE_QUERY}",
                "-f",
                f"owner={owner}",
                "-f",
                f"repo={name}",
                "-F",
                f"number={number}",
            ]
        )
        return parse_issue(_dict(payload))

    def comments(self, number: int) -> tuple[IssueComment, ...]:
        comments: list[IssueComment] = []
        for item in self._pages(f"repos/{self.repository}/issues/{number}/comments?per_page=100"):
            value = _dict(item)
            created_at = _optional_str(value["created_at"])
            body = _optional_str(value["body"])
            comments.append(
                IssueComment(
                    created_at="" if created_at is None else created_at,
                    body="" if body is None else body,
                )
            )
        return tuple(comments)

    def pull_request(self, repository: str, number: int) -> PullRequestSummary:
        value = _dict(self._json(["api", f"repos/{repository}/pulls/{number}"]))
        return PullRequestSummary(
            title=_str(value["title"]),
            merged_at=_optional_str(value["merged_at"]),
        )

    def commit(self, repository: str, sha: str) -> CommitSummary:
        value = _dict(self._json(["api", f"repos/{repository}/commits/{sha}"]))
        commit = _dict(value["commit"])
        return CommitSummary(message=_str(commit["message"]))

    def _diff_files(self, raw_files: list[Any]) -> tuple[DiffFile, ...]:
        files: list[DiffFile] = []
        for item in raw_files:
            value = _dict(item)
            has_patch = "patch" in value
            patch = _str(value["patch"]) if has_patch else ""
            files.append(
                DiffFile(
                    path=_str(value["filename"]),
                    status=_str(value["status"]),
                    patch=patch,
                    binary=not has_patch,
                )
            )
        return tuple(files)

    def pull_request_files(self, repository: str, number: int) -> tuple[DiffFile, ...]:
        return self._diff_files(self._pages(f"repos/{repository}/pulls/{number}/files?per_page=100"))

    def commit_files(self, repository: str, sha: str) -> tuple[DiffFile, ...]:
        value = _dict(self._json(["api", f"repos/{repository}/commits/{sha}"]))
        files = value["files"]
        return self._diff_files([] if files is None else _list(files))

    def recently_closed(self, since: str) -> tuple[int, ...]:
        numbers: list[int] = []
        for item in self._pages(f"repos/{self.repository}/issues?state=closed&sort=updated&direction=desc&since={since}&per_page=100"):
            value = _dict(item)
            if "pull_request" in value:
                continue
            closed_at = _optional_str(value["closed_at"])
            if closed_at is None or closed_at < since:
                continue
            numbers.append(int(value["number"]))
        return tuple(numbers)

    def comment(self, number: int, body: str) -> None:
        payload = json.dumps({"body": body}).encode("utf-8")
        self._run(
            ["api", "--method", "POST", f"repos/{self.repository}/issues/{number}/comments", "--input", "-"],
            stdin=payload,
        )

    def reopen(self, number: int) -> None:
        payload = json.dumps({"state": "open"}).encode("utf-8")
        self._run(
            ["api", "--method", "PATCH", f"repos/{self.repository}/issues/{number}", "--input", "-"],
            stdin=payload,
        )


def _reference_provenance(body: str, repository: str) -> tuple[tuple[str, str, str], ...]:
    references: list[tuple[str, str, str]] = []
    for match in _PR_URL_RE.finditer(body):
        owner, name, number = match.groups()
        if f"{owner}/{name}".casefold() == repository.casefold():
            references.append(("pull_request", number, f"https://github.com/{owner}/{name}/pull/{number}"))
    for match in _COMMIT_URL_RE.finditer(body):
        owner, name, sha = match.groups()
        if f"{owner}/{name}".casefold() == repository.casefold():
            references.append(("commit", sha, f"https://github.com/{owner}/{name}/commit/{sha}"))
    return tuple(sorted(set(references)))


def comment_reference(comments: tuple[IssueComment, ...], repository: str, closed_at: str) -> Provenance | None:
    """Find exactly one independently attributable source in the issue comments.

    Ambiguous references (more than one distinct source) deliberately yield no
    provenance: the auditor must not choose an implementation source on a guess.
    """
    references: set[tuple[str, str, str]] = set()
    for comment in comments:
        if MARKER_PREFIX in comment.body:
            continue
        if closed_at and comment.created_at and comment.created_at > closed_at:
            continue
        references.update(_reference_provenance(comment.body, repository))
    if len(references) != 1:
        return None
    kind, identifier, url = next(iter(references))
    provenance_kind: Literal["pull_request", "commit"] = "pull_request" if kind == "pull_request" else "commit"
    return Provenance(kind=provenance_kind, repository=repository, identifier=identifier, url=url, detail="issue comment reference")


def resolve_evidence(
    backend: AuditBackend,
    repository: str,
    issue: IssueSnapshot,
    event: ClosureEvent,
) -> tuple[Provenance, tuple[DiffFile, ...], str]:
    """Resolve the closer's diff, or record that no attributable source exists."""
    provenance = event.provenance
    if provenance.kind == "commit":
        try:
            commit_summary = backend.commit(repository, provenance.identifier)
            files = backend.commit_files(repository, provenance.identifier)
        except SourceNotFound:
            return provenance.model_copy(update={"kind": "none", "detail": "closing commit no longer resolves"}), (), ""
        return (
            provenance.model_copy(update={"repository": repository, "detail": first_line(commit_summary.message)}),
            files,
            commit_summary.message,
        )
    if provenance.kind == "pull_request":
        try:
            pr_summary = backend.pull_request(provenance.repository or repository, int(provenance.identifier))
            if pr_summary.merged_at is None:
                return provenance.model_copy(update={"kind": "none", "detail": "pull request was not merged"}), (), ""
            files = backend.pull_request_files(provenance.repository or repository, int(provenance.identifier))
        except SourceNotFound:
            return provenance.model_copy(update={"kind": "none", "detail": "closing pull request no longer resolves"}), (), ""
        return (
            provenance.model_copy(update={"detail": pr_summary.title}),
            files,
            pr_summary.title,
        )
    reference = comment_reference(backend.comments(issue.number), repository, issue.closed_at or event.created_at)
    if reference is None:
        return Provenance(kind="none", repository=repository, detail=provenance.detail), (), ""
    try:
        if reference.kind == "pull_request":
            pr_summary = backend.pull_request(repository, int(reference.identifier))
            if pr_summary.merged_at is None:
                return reference.model_copy(update={"kind": "none", "detail": "comment-referenced pull request was not merged"}), (), ""
            return (
                reference.model_copy(update={"detail": f"{pr_summary.title} (referenced by issue comment)"}),
                backend.pull_request_files(repository, int(reference.identifier)),
                pr_summary.title,
            )
        commit_summary = backend.commit(repository, reference.identifier)
        return (
            reference.model_copy(update={"detail": f"{first_line(commit_summary.message)} (referenced by issue comment)"}),
            backend.commit_files(repository, reference.identifier),
            commit_summary.message,
        )
    except SourceNotFound:
        return reference.model_copy(update={"kind": "none", "detail": "comment reference no longer resolves"}), (), ""


def audit_one(backend: AuditBackend, repository: str, number: int, *, dry_run: bool = False) -> AuditOutcome:
    """Reconcile one closed issue and take the single planned remediation."""
    try:
        issue, event = backend.issue_and_closure(number)
    except SourceNotFound as error:
        return AuditOutcome(issue=number, action="skip", reason=f"no issue to audit: {error}")
    excluded = exclusion_reason(issue)
    if excluded is not None:
        return AuditOutcome(issue=number, action="skip", reason=excluded)
    asks = extract_asks(issue.body, issue.title)
    if not asks:
        return AuditOutcome(issue=number, action="skip", reason="no verbatim asks; trivial closure")
    provenance, files, message = resolve_evidence(backend, repository, issue, event)
    resolved_event = event.model_copy(update={"provenance": provenance})
    coverage = classify_asks(asks, files, message)
    key = closure_key(resolved_event)
    prior = prior_action(backend.comments(number), key)
    plan = plan_audit(issue, resolved_event, coverage, prior=prior)
    if plan.action == "comment":
        if not dry_run:
            backend.comment(number, plan.body)
        return AuditOutcome(issue=number, action="comment", reason=plan.reason)
    if plan.action == "reopen":
        if plan.body and not dry_run:
            backend.comment(number, plan.body)
        if not dry_run:
            backend.reopen(number)
        return AuditOutcome(issue=number, action="reopen", reason=plan.reason)
    return AuditOutcome(issue=number, action="skip", reason=plan.reason)


def audit_sweep(backend: AuditBackend, repository: str, *, since_hours: int, dry_run: bool = False) -> tuple[AuditOutcome, ...]:
    since = (datetime.now(UTC) - timedelta(hours=since_hours)).isoformat().replace("+00:00", "Z")
    return tuple(audit_one(backend, repository, number, dry_run=dry_run) for number in backend.recently_closed(since))


def audit_closures(
    *,
    repo: str,
    issue: int | None = None,
    since_hours: int = 48,
    dry_run: bool = False,
) -> None:
    """Reconcile completed issue closures against the closer's diff.

    One issue is audited when ``--issue`` is given (the ``issues.closed`` event
    trigger); otherwise the auditor sweeps issues closed in the last
    ``--since-hours`` (the scheduled backstop).  A not-planned or duplicate
    closure, and an issue with no verbatim asks, is skipped.

    Args:
        repo: Target repository as owner/name.
        issue: Single issue number from the closed event.
        since_hours: Lookback window for the scheduled sweep.
        dry_run: Print decisions without posting comments or reopening.
    """
    backend = GhBackend(repo)
    if issue is not None:
        outcomes: tuple[AuditOutcome, ...] = (audit_one(backend, repo, issue, dry_run=dry_run),)
    else:
        outcomes = audit_sweep(backend, repo, since_hours=since_hours, dry_run=dry_run)
    if not outcomes:
        print(f"No closed issues in the last {since_hours} hour(s).")
        return
    for outcome in outcomes:
        print(f"#{outcome.issue}: {outcome.action} - {outcome.reason}", file=sys.stdout)
