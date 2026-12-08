"""Post-close reconciliation of completed issue closures against the closer's diff.

The GitHub ``issues.closed`` event carries the closer that actually closed the
issue: a commit, a pull request, or nothing (``ClosedEvent.closer`` is nullable;
``gh issue close`` and project-driven closure produce a null closer).  This
module owns the pure decision surface: extract the issue's verbatim asks,
classify each against the closer's diff, and render either a coverage
confirmation or a reopen ledger.

No network I/O lives here.  ``issue_close_audit_gh`` binds these decisions to
the GitHub API so every classification is exercised against a fixture.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ClosureKind = Literal["commit", "pull_request", "none"]
Classification = Literal["done", "partial", "untouched", "unverified"]
AuditAction = Literal["comment", "reopen", "skip"]

MARKER_PREFIX = "<!-- ai-review-ci:issue-close-audit"
_MARKER_RE = re.compile(r"<!-- ai-review-ci:issue-close-audit (comment|reopen) (\S+) -->")

EXCLUDED_STATE_REASONS = frozenset({"NOT_PLANNED", "DUPLICATE"})
EXCLUDED_LABELS = frozenset({"duplicate", "not planned", "not-planned"})

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$")
_NUMBERED_RE = re.compile(r"^(\s*)\d+[.)]\s+(.*\S)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{3,}")
_BACKTICK_RE = re.compile(r"`([^`]+)`")
_PATH_RE = re.compile(r"(?<![\w/.-])((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|jsx|mjs|cjs|md|mdx|json|ya?ml|toml|ini|cfg|just|sh|rs|sage|lean|lock))")
_IDENTIFIER_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b|\b[a-z]+[A-Z][A-Za-z0-9]*\b")

_ABSORBED_RE = re.compile(r"^absorbed\b", re.IGNORECASE)
_ACCEPTANCE_MARKERS = ("acceptance criteria", "acceptance", "definition of done", "done when", "success criteria")
_REQUIREMENT_MARKERS = (
    "requirement",
    "required",
    "fix",
    "outcome",
    "task",
    "deliverable",
    "scope",
    "implementation",
    "what to do",
    "criteria",
)
_SECTION_LABELS = (
    r"Acceptance(?: [Cc]riteria)?|Required outcome|Definition of done|Done when|Success criteria|"
    r"Requirement|Requirements|Required|Fix|Scope|Implementation|Task|Tasks|Deliverable|Deliverables|"
    r"What to do|Plan|Checklist|Problem|Observed|Cause|Impact|Evidence|Proof|Repro|Reproduction|"
    r"Related|Background|Context|Summary|Design|Expected [Bb]ehavior|Actual [Bb]ehavior|Note|Notes"
)
_INLINE_SECTION_RE = re.compile(
    r"^\s*(?:\*\*)?(?P<label>" + _SECTION_LABELS + r")(?:\*\*)?:\s*(?P<rest>.*\S)?\s*$",
    re.IGNORECASE,
)
_INLINE_ACCEPTANCE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<label>"
    r"Acceptance(?: criteria)?|Required outcome|Definition of done|Done when|Success criteria|Requirements?"
    r")\s*:\s*",
    re.IGNORECASE,
)
# A following inline section label ends the acceptance text on the same line.
_NEXT_SECTION_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:\*\*)?(?:" + _SECTION_LABELS + r")(?:\*\*)?\s*:\s*",
    re.IGNORECASE,
)
# Trailers and bot footers are provenance, not asks, even inside a requirements
# section.
_NOISE_RE = re.compile(
    r"^\s*(?:🤖|<!--|(?:co-authored-by|signed-off-by|reviewed-by|generated with)\b)",
    re.IGNORECASE,
)

_STOP_WORDS = frozenset(
    {
        "about",
        "above",
        "after",
        "again",
        "against",
        "also",
        "another",
        "are",
        "because",
        "been",
        "before",
        "being",
        "both",
        "but",
        "can",
        "could",
        "does",
        "each",
        "every",
        "from",
        "gets",
        "have",
        "into",
        "must",
        "only",
        "other",
        "over",
        "same",
        "should",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "under",
        "until",
        "when",
        "where",
        "which",
        "while",
        "with",
        "within",
        "without",
        "would",
        "your",
    }
)


class Ask(BaseModel):
    """One verbatim ask extracted from the issue body."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ask_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    source: str = Field(min_length=1)


class DiffFile(BaseModel):
    """One file from the closer's diff, with its patch decoded to text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=1)
    status: str = Field(min_length=1)
    patch: str = ""
    binary: bool = False


class Provenance(BaseModel):
    """Where the closer's diff comes from.

    ``kind="none"`` is a real outcome: the closed event carries no closer and
    the auditor found no independently attributable source.  It is never
    rewritten as a fabricated commit or pull request.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ClosureKind
    repository: str = ""
    identifier: str = ""
    url: str = ""
    detail: str = ""


class IssueComment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    created_at: str = ""
    body: str = ""


class IssueSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    number: int = Field(gt=0)
    title: str = ""
    state: Literal["OPEN", "CLOSED"]
    state_reason: str | None = None
    body: str = ""
    labels: tuple[str, ...] = ()
    closed_at: str = ""
    actor: str = ""


class ClosureEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    created_at: str = ""
    actor: str = ""
    provenance: Provenance


class Coverage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ask: Ask
    classification: Classification
    evidence: tuple[str, ...] = ()


class AuditPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: AuditAction
    reason: str
    marker: str = ""
    body: str = ""


class AuditOutcome(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    issue: int
    action: AuditAction
    reason: str


def decode_patch_bytes(payload: bytes) -> str:
    """Decode a raw patch without crashing on vendored binary bytes.

    GitHub's JSON API already returns UTF-8 text, but a workflow can also read
    a raw diff.  ``errors="replace"`` makes that boundary binary-safe instead
    of raising ``UnicodeDecodeError`` mid-diff.
    """
    return payload.decode("utf-8", errors="replace")


def _section_kind(title: str) -> str | None:
    normalized = title.casefold().strip("*: ")
    if any(marker in normalized for marker in _ACCEPTANCE_MARKERS):
        return "acceptance"
    if any(marker in normalized for marker in _REQUIREMENT_MARKERS):
        return "requirement"
    return None


def _append_continuation(entries: list[tuple[str, str, bool]], line: str) -> None:
    source, text, is_paragraph = entries[-1]
    entries[-1] = (source, f"{text} {line.strip()}", is_paragraph)


def _collect_items(lines: list[str]) -> list[tuple[str, str]]:
    """Collect bullet, numbered, and paragraph asks with their section source.

    Sections may be Markdown headings or inline labels such as ``Acceptance:``
    on their own line, or a mid-paragraph ``Acceptance:`` marker.  Absorbed
    blocks are appended history from issues that are already closed, so
    everything from an ``## Absorbed`` heading onward is excluded.

    When a section enumerates its asks as a list, a prose paragraph in that
    same section is context (scope or ownership notes), not an additional ask.
    A section written only as prose still contributes its paragraph asks.
    """
    entries: list[tuple[str, str, bool]] = []
    section_source = "body"
    section_kind: str | None = None
    in_fence = False
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        if paragraph and section_kind is not None:
            text = " ".join(paragraph).strip()
            if len(_WORD_RE.findall(text)) >= 2:
                entries.append((section_source, text, True))
        paragraph.clear()

    def start_section(label: str, rest: str) -> None:
        nonlocal section_source, section_kind
        flush_paragraph()
        section_source = label.strip()
        section_kind = _section_kind(section_source)
        if section_kind is not None and rest.strip():
            paragraph.append(rest.strip())

    def trim_rest(rest: str) -> str:
        following = _NEXT_SECTION_RE.search(rest)
        if following is not None:
            rest = rest[: following.start()].rstrip()
        return rest

    for raw_line in lines:
        line = raw_line.rstrip()
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            flush_paragraph()
            continue
        if in_fence:
            continue
        if _NOISE_RE.match(line):
            flush_paragraph()
            continue
        heading = _HEADING_RE.match(line)
        if heading is not None:
            flush_paragraph()
            section_source = heading.group(2).strip()
            if _ABSORBED_RE.match(section_source):
                break
            section_kind = _section_kind(section_source)
            continue
        if not line.strip():
            flush_paragraph()
            continue
        bullet = _BULLET_RE.match(line) or _NUMBERED_RE.match(line)
        if bullet is not None:
            flush_paragraph()
            if section_kind is not None:
                entries.append((section_source, bullet.group(2).strip(), False))
            continue
        inline = _INLINE_SECTION_RE.match(line)
        if inline is not None:
            start_section(inline.group("label"), trim_rest(inline.group("rest") or ""))
            continue
        marker = _INLINE_ACCEPTANCE_RE.search(line)
        if marker is not None:
            prefix = line[: marker.start()].strip()
            if prefix and section_kind is not None:
                paragraph.append(prefix)
            start_section(marker.group("label"), trim_rest(line[marker.end() :]))
            continue
        if line.startswith((" ", "\t")) and entries and not paragraph:
            _append_continuation(entries, line)
            continue
        if section_kind is not None:
            paragraph.append(line.strip())

    flush_paragraph()
    enumerated = {source for source, _, is_paragraph in entries if not is_paragraph}
    return [(source, text) for source, text, is_paragraph in entries if not (is_paragraph and source in enumerated)]


def _fallback_items(title: str) -> list[tuple[str, str]]:
    """Use the issue title when the body declares no ask section.

    Problem, evidence, and candidate-mechanism narratives are not asks.  Using
    their lists as the acceptance standard made the auditor reopen closures
    that the closer's diff had actually satisfied.
    """
    text = title.strip()
    if text and len(_WORD_RE.findall(text)) >= 2:
        return [("title", text)]
    return []


def _deduplicate(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: set[str] = set()
    unique: list[tuple[str, str]] = []
    for source, text in items:
        key = " ".join(text.casefold().split())
        if key in seen:
            continue
        seen.add(key)
        unique.append((source, text))
    return unique


def extract_asks(body: str, title: str = "") -> tuple[Ask, ...]:
    """Extract the issue's verbatim asks from requirements and acceptance sections.

    Absorbed blocks (``## Absorbed: ...``) are appended history from issues that
    are already closed, so they are excluded from the active acceptance
    standard.  When the issue declares acceptance criteria, those criteria are
    the asks; design sketches and requirement notes are context.  When the body
    declares no ask section, the issue title is the ask; a body with no content
    at all is trivial and yields no asks.
    """
    lines = body.splitlines()
    items = _collect_items(lines)
    acceptance = [item for item in items if _section_kind(item[0]) == "acceptance"]
    if acceptance:
        items = acceptance
    if not items and body.strip():
        items = _fallback_items(title)
    asks: list[Ask] = []
    for index, (source, text) in enumerate(_deduplicate(items), start=1):
        asks.append(Ask(ask_id=f"A{index}", text=text, source=source))
    return tuple(asks)


def _anchors(text: str) -> tuple[str, ...]:
    """Distinctive implementation anchors: code spans, paths, identifiers."""
    found: set[str] = set()
    for span in _BACKTICK_RE.findall(text):
        cleaned = span.strip().casefold()
        if len(cleaned) >= 4 and cleaned not in _STOP_WORDS:
            found.add(cleaned)
    for match in _PATH_RE.finditer(text):
        found.add(match.group(1).casefold())
    for match in _IDENTIFIER_RE.finditer(text):
        found.add(match.group(0).casefold())
    return tuple(sorted(found))


def _content_words(text: str) -> tuple[str, ...]:
    words = {match.group(0).casefold() for match in _WORD_RE.finditer(text)}
    return tuple(sorted(word for word in words if word not in _STOP_WORDS))


def _corpus(files: tuple[DiffFile, ...], commit_message: str) -> str:
    parts = [commit_message]
    for file in files:
        parts.append(file.path)
        parts.append(file.patch)
    return "\n".join(parts).casefold()


def _file_evidence(files: tuple[DiffFile, ...], terms: tuple[str, ...]) -> tuple[str, ...]:
    matches: list[str] = []
    for file in files:
        haystack = f"{file.path}\n{file.patch}".casefold()
        hits = sum(1 for term in terms if term in haystack)
        if hits:
            matches.append(file.path)
    return tuple(matches[:3])


def _classification(ask: Ask, corpus: str, files: tuple[DiffFile, ...]) -> Coverage:
    """Classify one ask against the closer's text.

    A binary file has no textual patch to reconcile, so its path is still used
    as real evidence that the closer touched the expected asset.

    Anchored asks (backticked code, paths, identifiers) are precise: every
    anchor must appear in the closer for ``done``.  Prose asks cannot repeat
    their acceptance vocabulary verbatim in code, so a long acceptance
    paragraph is covered when the closer shares at least three of its
    distinctive words and at least a fifth of them.  Requiring more reopened
    real closures whose acceptance prose names evidence the diff cannot spell
    (for example "use real staged Git repositories").
    """
    if not files:
        return Coverage(ask=ask, classification="unverified", evidence=("no attributable closer diff",))
    searchable = tuple(file for file in files if not file.binary) or files
    anchors = _anchors(ask.text)
    words = _content_words(ask.text)
    matched_anchors = tuple(anchor for anchor in anchors if anchor in corpus)
    matched_words = tuple(word for word in words if word in corpus)
    evidence = _file_evidence(searchable, matched_anchors or matched_words)
    if evidence == ():
        evidence = ("closer commit message",) if any(word in corpus for word in matched_words) else ("no matching hunk in closer diff",)

    if anchors:
        if len(matched_anchors) == len(anchors):
            return Coverage(ask=ask, classification="done", evidence=evidence)
        ratio = len(matched_words) / len(words) if words else 0.0
        if matched_anchors or (len(matched_words) >= 1 and ratio >= 0.25):
            return Coverage(ask=ask, classification="partial", evidence=evidence)
        return Coverage(ask=ask, classification="untouched", evidence=evidence)

    ratio = len(matched_words) / len(words) if words else 0.0
    if len(matched_words) >= 2 and ratio >= 0.6:
        return Coverage(ask=ask, classification="done", evidence=evidence)
    if len(matched_words) >= 3 and ratio >= 0.2:
        return Coverage(ask=ask, classification="done", evidence=evidence)
    if len(matched_words) >= 1:
        return Coverage(ask=ask, classification="partial", evidence=evidence)
    return Coverage(ask=ask, classification="untouched", evidence=evidence)


def classify_asks(asks: tuple[Ask, ...], files: tuple[DiffFile, ...], commit_message: str) -> tuple[Coverage, ...]:
    corpus = _corpus(files, commit_message)
    return tuple(_classification(ask, corpus, files) for ask in asks)


def exclusion_reason(issue: IssueSnapshot) -> str | None:
    """Return why a closure is out of scope, or None when it must be audited."""
    if issue.state != "CLOSED":
        return "issue is not closed"
    if issue.state_reason is not None and issue.state_reason.upper() in EXCLUDED_STATE_REASONS:
        return f"closure is marked {issue.state_reason}"
    excluded = tuple(label for label in issue.labels if label.casefold() in EXCLUDED_LABELS)
    if excluded:
        return f"issue carries excluded label(s): {', '.join(excluded)}"
    return None


def _escape_cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


def _coverage_table(coverage: tuple[Coverage, ...]) -> str:
    rows = [
        "| Ask | Classification | Evidence |",
        "| --- | --- | --- |",
    ]
    for item in coverage:
        evidence = ", ".join(f"`{_escape_cell(entry)}`" for entry in item.evidence)
        rows.append(f"| {item.ask.ask_id}: {_escape_cell(item.ask.text)} | {item.classification} | {evidence} |")
    return "\n".join(rows)


def _provenance_line(event: ClosureEvent) -> str:
    provenance = event.provenance
    if provenance.kind == "commit":
        line = f"Closed as completed by commit `{provenance.identifier}` ({provenance.url})."
    elif provenance.kind == "pull_request":
        line = f"Closed as completed by pull request #{provenance.identifier} ({provenance.url})."
    else:
        if provenance.url:
            source = "pull request" if "/pull/" in provenance.url else "commit"
            return (
                f"The implementation source named for this closure ({source} {provenance.identifier}, "
                f"{provenance.url}) did not yield an attributable diff ({provenance.detail}). The auditor did "
                "not invent a diff and recorded every ask as unverified."
            )
        non_code = f" or a non-code closer ({provenance.detail})" if provenance.detail else ""
        return (
            f"The `issues.closed` event at {event.created_at or 'an unknown time'} by @{event.actor or 'unknown'} "
            f"has no commit or pull-request closer (`ClosedEvent.closer` is null{non_code}). No independently "
            "attributable commit or pull request was found in the issue's comments, so the auditor did not invent "
            "a diff and recorded every ask as unverified."
        )
    if "referenced by issue comment" in provenance.detail:
        line += (
            " The closure event carried no commit or pull-request closer; this source was the single independently attributable reference in the issue's pre-closure comments."
        )
    return line


def closure_key(event: ClosureEvent) -> str:
    provenance = event.provenance
    if provenance.kind == "commit":
        identity = f"commit:{provenance.identifier}"
    elif provenance.kind == "pull_request":
        identity = f"pull_request:{provenance.identifier}"
    else:
        identity = "none"
    return f"{identity}:{event.created_at}"


def audit_marker(action: Literal["comment", "reopen"], key: str) -> str:
    return f"{MARKER_PREFIX} {action} {key} -->"


def prior_action(comments: tuple[IssueComment, ...], key: str) -> str | None:
    for comment in comments:
        for match in _MARKER_RE.finditer(comment.body):
            if match.group(2) == key:
                return match.group(1)
    return None


def render_confirmation(issue: IssueSnapshot, event: ClosureEvent, coverage: tuple[Coverage, ...]) -> str:
    key = closure_key(event)
    marker = audit_marker("comment", key)
    return "\n".join(
        [
            marker,
            "## Post-close closure audit: coverage confirmed",
            "",
            f"Audited issue: #{issue.number} {issue.title}".strip(),
            "",
            _provenance_line(event),
            "",
            "The closer's diff was reconciled against this issue's verbatim asks:",
            "",
            _coverage_table(coverage),
            "",
            f"All {len(coverage)} extracted ask(s) are covered by the closer's diff.",
            "",
            "This comment is the audit record for this closure.",
        ]
    )


def render_ledger(issue: IssueSnapshot, event: ClosureEvent, coverage: tuple[Coverage, ...]) -> str:
    key = closure_key(event)
    marker = audit_marker("reopen", key)
    counts = {name: 0 for name in ("done", "partial", "untouched", "unverified")}
    for item in coverage:
        counts[item.classification] += 1
    result = ", ".join(f"{counts[name]} {name}" for name in counts if counts[name])
    lines = [
        marker,
        "## Post-close closure audit: reopened — coverage not established",
        "",
        f"Audited issue: #{issue.number} {issue.title}".strip(),
        "",
        _provenance_line(event),
        "",
        "The closer's diff was reconciled against this issue's verbatim asks:",
        "",
        _coverage_table(coverage),
        "",
        f"**Result:** {result}.",
        "",
        "The closure is reopened so the remaining asks stay visible. Complete the remaining asks, or "
        "falsify them against the issue's own acceptance standard, before closing again.",
    ]
    return "\n".join(lines)


def plan_audit(
    issue: IssueSnapshot,
    event: ClosureEvent,
    coverage: tuple[Coverage, ...],
    *,
    prior: str | None,
) -> AuditPlan:
    """Decide the single remediation for this closure.

    ``prior`` is the action marker already posted for this closure event.
    A reopen marker on a still-closed issue means a previous reopen did not
    stick, so the reopen is retried rather than replaced by a duplicate ledger.
    A later closure of the same issue by the same closer is a different closure
    event and is audited again, so every closure gets its own record.
    """
    key = closure_key(event)
    if prior is not None:
        if prior == "reopen" and issue.state == "CLOSED":
            return AuditPlan(
                action="reopen",
                reason="previous reopen did not stick; retry reopen",
                marker=audit_marker("reopen", key),
                body="",
            )
        return AuditPlan(action="skip", reason=f"already audited as {prior} for this closure", marker=audit_marker("comment", key))
    if coverage and all(item.classification == "done" for item in coverage):
        return AuditPlan(
            action="comment",
            reason=f"all {len(coverage)} ask(s) covered",
            marker=audit_marker("comment", key),
            body=render_confirmation(issue, event, coverage),
        )
    return AuditPlan(
        action="reopen",
        reason="one or more asks are not covered by the closer's diff",
        marker=audit_marker("reopen", key),
        body=render_ledger(issue, event, coverage),
    )
