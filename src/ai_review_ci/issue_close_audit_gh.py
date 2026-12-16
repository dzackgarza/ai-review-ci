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
    AUDITOR_LOGIN,
    COMMIT_FILE_LIMIT,
    GITHUB_FILE_LIMIT,
    MARKER_PREFIX,
    AuditOutcome,
    ClosureEvent,
    DiffEvidence,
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
    prior_judgment,
)

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_PR_URL_RE = re.compile(r"https://github\.com/([^/\s]+)/([^/\s]+)/pull/(\d+)")
_COMMIT_URL_RE = re.compile(r"https://github\.com/([^/\s]+)/([^/\s]+)/commit/([0-9a-fA-F]{7,40})")

# Only a trusted author's pre-closure assertion can turn a URL into evidence.
_TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
_TRUSTED_LOGINS = frozenset({"github-actions", "github-actions[bot]"})
_COMPLETION_ASSERTION_RE = re.compile(
    r"\b(?:implemented|fixed|resolved|closed|done|shipped|completed|addressed|landed|merged)\b",
    re.IGNORECASE,
)
_CONTRADICTION_RE = re.compile(
    r"\b(?:not\s+the\s+fix|does\s+not\s+fix|did\s+not\s+fix|unrelated|not\s+related|"
    r"no\s+relation|not\s+implemented|won't\s+fix|not\s+this\s+(?:pr|pull|commit))\b",
    re.IGNORECASE,
)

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
      timelineItems(last: 100, itemTypes: [CLOSED_EVENT]) {
        nodes {
          __typename
          ... on ClosedEvent {
            createdAt
            actor { login }
            closer {
              __typename
              ... on Commit { oid url message committedDate }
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

_CLOSED_EVENTS_QUERY = """
query ClosedEvents($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    issue(number: $number) {
      number
      timelineItems(last: 100, itemTypes: [CLOSED_EVENT]) {
        nodes {
          ... on ClosedEvent { createdAt }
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
    committed_at: str = ""


class AuditBackend(Protocol):
    """The network surface the auditor depends on."""

    def issue_and_closure(self, number: int, closed_at: str = "") -> tuple[IssueSnapshot, ClosureEvent]: ...
    def comments(self, number: int) -> tuple[IssueComment, ...]: ...
    def pull_request(self, repository: str, number: int) -> PullRequestSummary: ...
    def pull_request_files(self, repository: str, number: int) -> tuple[DiffFile, ...]: ...
    def commit(self, repository: str, sha: str) -> CommitSummary: ...
    def commit_files(self, repository: str, sha: str) -> tuple[DiffFile, ...]: ...
    def closed_events_since(self, since: str) -> tuple[tuple[int, str], ...]: ...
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


def _not_later(earlier: str, later: str) -> bool:
    """Whether ``earlier`` is at or before ``later`` (ISO-8601 UTC strings)."""
    if not earlier or not later:
        return True
    return earlier <= later


def parse_issue(payload: dict[str, Any], closed_at: str = "") -> tuple[IssueSnapshot, ClosureEvent]:
    """Parse the GraphQL issue payload, including a nullable ClosedEvent closer.

    ``closed_at`` is the closure timestamp carried by the triggering event.
    When it is supplied the matching ``ClosedEvent`` is selected, so a delayed
    job audits the closure that triggered it rather than a later closure that
    happened before the job read GitHub.
    """
    data = _dict(payload["data"])
    repository = _dict(data["repository"])
    issue_value = repository["issue"]
    if issue_value is None:
        raise SourceNotFound("number is a pull request, not an issue")
    issue = _dict(issue_value)
    labels = tuple(_str(_dict(node)["name"]) for node in _list(_dict(issue["labels"])["nodes"]))
    timeline = _dict(issue["timelineItems"])
    nodes = _list(timeline["nodes"])
    issue_closed_at = _str(issue["closedAt"]) if issue["closedAt"] is not None else ""
    state = _str(issue["state"])
    snapshot = IssueSnapshot(
        number=int(issue["number"]),
        title=_str(issue["title"]),
        state="CLOSED" if state == "CLOSED" else "OPEN",
        state_reason=_optional_str(issue["stateReason"]),
        body=_str(issue["body"]),
        labels=labels,
        closed_at=issue_closed_at,
        actor="",
    )
    if not nodes:
        return snapshot, ClosureEvent(created_at=issue_closed_at, provenance=Provenance(kind="none", detail="no ClosedEvent"))
    if closed_at:
        selected = _select_event(nodes, closed_at)
        if selected is None:
            raise SourceNotFound(f"triggering closure event {closed_at} is no longer in the issue timeline")
    else:
        selected = nodes[-1]
    event = _dict(selected)
    actor = _dict(event["actor"])
    actor_login = _str(actor["login"])
    snapshot = snapshot.model_copy(update={"actor": actor_login})
    return snapshot, ClosureEvent(
        created_at=_str(event["createdAt"]),
        actor=actor_login,
        provenance=_provenance(event["closer"]),
    )


def _select_event(nodes: list[Any], closed_at: str) -> Any | None:
    """Select the ClosedEvent matching ``closed_at``, or report that it is gone."""
    for node in reversed(nodes):
        value = _dict(node)
        if _str(value["createdAt"]) == closed_at:
            return node
    return None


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
            committed_at=_optional_str(value.get("committedDate")) or "",
        )
    if typename == "PullRequest":
        repository = _dict(value["repository"])
        return Provenance(
            kind="pull_request",
            repository=_str(repository["nameWithOwner"]),
            identifier=str(int(value["number"])),
            url=_str(value["url"]),
            detail=_str(value["title"]),
            committed_at=_optional_str(value["mergedAt"]) or "",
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

    def _graphql(self, query: str, number: int) -> dict[str, Any]:
        owner, name = self.repository.split("/", 1)
        payload = self._json(
            [
                "api",
                "graphql",
                "-f",
                f"query={query}",
                "-f",
                f"owner={owner}",
                "-f",
                f"repo={name}",
                "-F",
                f"number={number}",
            ]
        )
        return _dict(payload)

    def issue_and_closure(self, number: int, closed_at: str = "") -> tuple[IssueSnapshot, ClosureEvent]:
        return parse_issue(self._graphql(_ISSUE_QUERY, number), closed_at)

    def comments(self, number: int) -> tuple[IssueComment, ...]:
        comments: list[IssueComment] = []
        for item in self._pages(f"repos/{self.repository}/issues/{number}/comments?per_page=100"):
            value = _dict(item)
            user = _dict(value["user"]) if value.get("user") is not None else {}
            created_at = _optional_str(value.get("created_at"))
            updated_at = _optional_str(value.get("updated_at"))
            body = _optional_str(value.get("body"))
            comments.append(
                IssueComment(
                    created_at="" if created_at is None else created_at,
                    updated_at="" if updated_at is None else updated_at,
                    author=_optional_str(user.get("login")) or "",
                    author_association=_optional_str(value.get("author_association")) or "",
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
        commit_meta = _dict(commit.get("committer") or {})
        committed_at = _optional_str(commit_meta.get("date")) or ""
        return CommitSummary(message=_str(commit["message"]), committed_at=committed_at)

    def _diff_files(self, raw_files: list[Any]) -> tuple[DiffFile, ...]:
        files: list[DiffFile] = []
        for item in raw_files:
            value = _dict(item)
            has_patch = isinstance(value.get("patch"), str)
            files.append(
                DiffFile(
                    path=_str(value["filename"]),
                    status=_str(value["status"]),
                    patch=_str(value["patch"]) if has_patch else "",
                    patch_available=has_patch,
                )
            )
        return tuple(files)

    def pull_request_files(self, repository: str, number: int) -> tuple[DiffFile, ...]:
        return self._diff_files(self._pages(f"repos/{repository}/pulls/{number}/files?per_page=100"))

    def commit_files(self, repository: str, sha: str) -> tuple[DiffFile, ...]:
        value = _dict(self._json(["api", f"repos/{repository}/commits/{sha}"]))
        files = value["files"]
        return self._diff_files([] if files is None else _list(files))

    def closed_events_since(self, since: str) -> tuple[tuple[int, str], ...]:
        events: set[tuple[int, str]] = set()
        listing = (
            f"repos/{self.repository}/issues?state=all&sort=updated&direction=desc&since={since}&per_page=100"
        )
        for item in self._pages(listing):
            value = _dict(item)
            if "pull_request" in value:
                continue
            number = int(value["number"])
            payload = self._graphql(_CLOSED_EVENTS_QUERY, number)
            repository = _dict(_dict(payload["data"])["repository"])
            issue = repository.get("issue")
            if issue is None:
                continue
            nodes = _list(_dict(_dict(issue)["timelineItems"])["nodes"])
            for node in nodes:
                created = _optional_str(_dict(node).get("createdAt"))
                if created is not None and created >= since:
                    events.add((number, created))
        return tuple(sorted(events))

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


def _trusted_author(comment: IssueComment, actor: str) -> bool:
    login = comment.author.casefold()
    if login in _TRUSTED_LOGINS:
        return True
    if actor and login == actor.casefold():
        return True
    return comment.author_association.upper() in _TRUSTED_ASSOCIATIONS


def comment_reference(
    comments: tuple[IssueComment, ...],
    repository: str,
    closed_at: str,
    actor: str = "",
) -> Provenance | None:
    """Find exactly one attributable source in the issue's pre-closure comments.

    A reference is evidence only when it is (a) by a trusted author, (b) written
    and last edited before the closure, and (c) accompanied by an affirmative
    completion assertion and no contradiction.  Ambiguous references (more than
    one distinct source) deliberately yield no provenance: the auditor must not
    choose an implementation source on a guess.
    """
    references: set[tuple[str, str, str]] = set()
    for comment in comments:
        if MARKER_PREFIX in comment.body:
            continue
        if not _trusted_author(comment, actor):
            continue
        if not _not_later(comment.created_at, closed_at):
            continue
        if not _not_later(comment.updated_at or comment.created_at, closed_at):
            continue
        if _CONTRADICTION_RE.search(comment.body) is not None:
            continue
        if _COMPLETION_ASSERTION_RE.search(comment.body) is None:
            continue
        references.update(_reference_provenance(comment.body, repository))
    if len(references) != 1:
        return None
    kind, identifier, url = next(iter(references))
    provenance_kind: Literal["pull_request", "commit"] = "pull_request" if kind == "pull_request" else "commit"
    return Provenance(kind=provenance_kind, repository=repository, identifier=identifier, url=url, detail="issue comment reference")


def _evidence(files: tuple[DiffFile, ...], *, limit: int, label: str) -> DiffEvidence:
    """Wrap a file list with an explicit completeness signal."""
    details: list[str] = []
    if len(files) >= limit:
        details.append(f"{label} hit the GitHub {limit}-file cap")
    unavailable = sum(1 for file in files if not file.patch_available)
    if unavailable:
        details.append(f"{unavailable} file(s) have no textual patch")
    return DiffEvidence(files=files, complete=not details, detail="; ".join(details))


def resolve_evidence(
    backend: AuditBackend,
    repository: str,
    issue: IssueSnapshot,
    event: ClosureEvent,
) -> tuple[Provenance, DiffEvidence]:
    """Resolve the closer's diff, or record that no attributable source exists."""
    provenance = event.provenance
    closed_at = issue.closed_at or event.created_at
    if provenance.kind == "commit":
        try:
            commit_summary = backend.commit(repository, provenance.identifier)
            files = backend.commit_files(repository, provenance.identifier)
        except SourceNotFound:
            return provenance.model_copy(update={"kind": "none", "detail": "closing commit no longer resolves"}), DiffEvidence(detail="closing commit no longer resolves")
        if not _not_later(commit_summary.committed_at, closed_at):
            return (
                provenance.model_copy(update={"kind": "none", "detail": "closing commit postdates the closure"}),
                DiffEvidence(detail="closing commit postdates the closure"),
            )
        return (
            provenance.model_copy(
                update={
                    "repository": repository,
                    "detail": first_line(commit_summary.message),
                    "committed_at": commit_summary.committed_at,
                }
            ),
            _evidence(files, limit=COMMIT_FILE_LIMIT, label="commit"),
        )
    if provenance.kind == "pull_request":
        try:
            pr_summary = backend.pull_request(provenance.repository or repository, int(provenance.identifier))
            if pr_summary.merged_at is None:
                return provenance.model_copy(update={"kind": "none", "detail": "pull request was not merged"}), DiffEvidence(detail="pull request was not merged")
            if not _not_later(pr_summary.merged_at, closed_at):
                return provenance.model_copy(update={"kind": "none", "detail": "pull request was merged after the closure"}), DiffEvidence(detail="pull request was merged after the closure")
            files = backend.pull_request_files(provenance.repository or repository, int(provenance.identifier))
        except SourceNotFound:
            return provenance.model_copy(update={"kind": "none", "detail": "closing pull request no longer resolves"}), DiffEvidence(detail="closing pull request no longer resolves")
        return (
            provenance.model_copy(update={"detail": pr_summary.title, "committed_at": pr_summary.merged_at}),
            _evidence(files, limit=GITHUB_FILE_LIMIT, label="pull request"),
        )
    reference = comment_reference(
        backend.comments(issue.number), repository, closed_at, actor=issue.actor or event.actor
    )
    if reference is None:
        return Provenance(kind="none", repository=repository, detail=provenance.detail), DiffEvidence(detail="no attributable closer diff")
    try:
        if reference.kind == "pull_request":
            pr_summary = backend.pull_request(repository, int(reference.identifier))
            if pr_summary.merged_at is None:
                return reference.model_copy(update={"kind": "none", "detail": "comment-referenced pull request was not merged"}), DiffEvidence(detail="comment-referenced pull request was not merged")
            if not _not_later(pr_summary.merged_at, closed_at):
                return reference.model_copy(update={"kind": "none", "detail": "comment-referenced pull request was merged after the closure"}), DiffEvidence(detail="comment-referenced pull request was merged after the closure")
            return (
                reference.model_copy(update={"detail": f"{pr_summary.title} (referenced by issue comment)", "committed_at": pr_summary.merged_at}),
                _evidence(
                    backend.pull_request_files(repository, int(reference.identifier)),
                    limit=GITHUB_FILE_LIMIT,
                    label="pull request",
                ),
            )
        commit_summary = backend.commit(repository, reference.identifier)
        if not _not_later(commit_summary.committed_at, closed_at):
            return reference.model_copy(update={"kind": "none", "detail": "comment-referenced commit postdates the closure"}), DiffEvidence(detail="comment-referenced commit postdates the closure")
        return (
            reference.model_copy(update={"detail": f"{first_line(commit_summary.message)} (referenced by issue comment)", "committed_at": commit_summary.committed_at}),
            _evidence(
                backend.commit_files(repository, reference.identifier),
                limit=COMMIT_FILE_LIMIT,
                label="commit",
            ),
        )
    except SourceNotFound:
        return reference.model_copy(update={"kind": "none", "detail": "comment reference no longer resolves"}), DiffEvidence(detail="comment reference no longer resolves")


def audit_one(
    backend: AuditBackend,
    repository: str,
    number: int,
    *,
    closed_at: str = "",
    dry_run: bool = False,
) -> AuditOutcome:
    """Reconcile one closed issue and take the single planned remediation."""
    try:
        issue, event = backend.issue_and_closure(number, closed_at)
    except SourceNotFound as error:
        return AuditOutcome(issue=number, action="skip", reason=f"no issue to audit: {error}")
    excluded = exclusion_reason(issue, closure_event=bool(closed_at))
    if excluded is not None:
        return AuditOutcome(issue=number, action="skip", reason=excluded)
    asks = extract_asks(issue.body, issue.title)
    if not asks:
        return AuditOutcome(issue=number, action="skip", reason="no verbatim asks; trivial closure")
    provenance, evidence = resolve_evidence(backend, repository, issue, event)
    resolved_event = event.model_copy(update={"provenance": provenance})
    coverage = classify_asks(asks, evidence)
    comments = backend.comments(number)
    key = closure_key(resolved_event)
    prior = prior_action(comments, key)
    judgment = prior_judgment(comments, key)
    plan = plan_audit(issue, resolved_event, coverage, prior=prior, judgment=judgment)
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


def audit_sweep(
    backend: AuditBackend,
    repository: str,
    *,
    since_hours: int,
    dry_run: bool = False,
) -> tuple[AuditOutcome, ...]:
    """Audit every closure event in the lookback window, including reopened issues."""
    since = (datetime.now(UTC) - timedelta(hours=since_hours)).isoformat().replace("+00:00", "Z")
    return tuple(
        audit_one(backend, repository, number, closed_at=created_at, dry_run=dry_run)
        for number, created_at in backend.closed_events_since(since)
    )


def audit_closures(
    *,
    repo: str,
    issue: int | None = None,
    closed_at: str = "",
    since_hours: int = 48,
    dry_run: bool = False,
) -> None:
    """Reconcile completed issue closures against the closer's diff.

    One issue is audited when ``--issue`` is given (the ``issues.closed`` event
    trigger); ``--closed-at`` binds that audit to the triggering closure even if
    the issue was reopened or reclosed before the job read GitHub.  Otherwise
    the auditor sweeps closure events from the last ``--since-hours`` (the
    scheduled backstop).  A not-planned or duplicate closure, and an issue with
    no verbatim asks, is skipped.

    Args:
        repo: Target repository as owner/name.
        issue: Single issue number from the closed event.
        closed_at: Closure timestamp from the triggering event.
        since_hours: Lookback window for the scheduled sweep.
        dry_run: Print decisions without posting comments or reopening.
    """
    backend = GhBackend(repo)
    if issue is not None:
        outcomes: tuple[AuditOutcome, ...] = (
            audit_one(backend, repo, issue, closed_at=closed_at, dry_run=dry_run),
        )
    else:
        outcomes = audit_sweep(backend, repo, since_hours=since_hours, dry_run=dry_run)
    if not outcomes:
        print(f"No closure events in the last {since_hours} hour(s).")
        return
    for outcome in outcomes:
        print(f"#{outcome.issue}: {outcome.action} - {outcome.reason}", file=sys.stdout)
