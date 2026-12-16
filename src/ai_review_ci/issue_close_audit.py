"""Post-close reconciliation of completed issue closures against the closer's diff.

The GitHub ``issues.closed`` event carries the closer that actually closed the
issue: a commit, a pull request, or nothing (``ClosedEvent.closer`` is nullable;
``gh issue close`` and project-driven closure produce a null closer).  This
module owns the pure decision surface: extract the issue's verbatim asks,
classify each against the closer's diff, and render either a coverage
confirmation or a reopen ledger.

The auditor does not pretend to prove semantics from lexical overlap.  A
matching path or identifier is a *lead*, not proof.  ``done`` requires the ask's
anchors on an added, non-comment line (or an added executable test that asserts
the ask), and a behavioural ask whose closer implements the opposite direction
is never reported as covered.  When the diff is incomplete the auditor records
the incompleteness instead of turning an omitted file into an untouched
obligation.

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
Direction = Literal["negative", "positive", "neutral", "mixed"]

# The audit record is authoritative only when the central workflow posted it.
# ``github-actions[bot]`` is the identity of the default ``GITHUB_TOKEN``; a
# marker in an arbitrary user comment is not an audit disposition.
AUDITOR_LOGIN = "github-actions[bot]"
MARKER_PREFIX = "<!-- ai-review-ci:issue-close-audit"
_MARKER_RE = re.compile(r"<!-- ai-review-ci:issue-close-audit (comment|reopen) (\S+) -->")

# A semantic coverage judgment is owned by itree (itree#73 / #64).  The auditor
# records deterministic candidate evidence but must not confirm coverage from it
# alone (#245 E02).  An authoritative judgment record can mark a closure key as
# satisfied; only then may the auditor post a coverage confirmation.
JUDGMENT_MARKER_PREFIX = "<!-- ai-review-ci:issue-close-judgment"
_JUDGMENT_RE = re.compile(
    r"<!-- ai-review-ci:issue-close-judgment (satisfied|missing|partial|contradicts) (\S+) -->"
)

EXCLUDED_STATE_REASONS = frozenset({"NOT_PLANNED", "DUPLICATE"})
EXCLUDED_LABELS = frozenset({"duplicate", "not planned", "not-planned"})

# Documented GitHub caps.  A result at the cap cannot be treated as a complete
# diff: a file omitted by the cap is not evidence that its obligation is
# untouched.
GITHUB_FILE_LIMIT = 3000
COMMIT_FILE_LIMIT = 300

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$")
_NUMBERED_RE = re.compile(r"^(\s*)\d+[.)]\s+(.*\S)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{3,}")
_BACKTICK_RE = re.compile(r"`([^`]+)`")
_PATH_RE = re.compile(
    r"(?<![\w/.-])((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|jsx|mjs|cjs|md|mdx|json|ya?ml|toml|ini|cfg|just|sh|rs|sage|lean|lock))"
)
_IDENTIFIER_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b|\b[a-z]+[A-Z][A-Za-z0-9]*\b")
_URL_RE = re.compile(r"https?://\S+")

_ABSORBED_RE = re.compile(r"^absorbed\b", re.IGNORECASE)
_ABSORBED_ACTIVE_RE = re.compile(
    r"\b(?:still|remains?|remain|retained|retains?|open|active|in\s+scope|binding|unfinished|outstanding|pending)\b",
    re.IGNORECASE,
)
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
    r"Related|Background|Context|Summary|Design|Expected [Bb]ehavior|Actual [Bb]ehavior|Note|Notes|"
    r"Verification|Tests?|Testing"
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
# A binding prose requirement carries a normative modal.  A trailing scope or
# ownership note does not.
_BINDING_MODAL_RE = re.compile(
    r"\b(?:must|shall|required?|needs? to|has to|have to|mandatory|may not|must not)\b",
    re.IGNORECASE,
)

# Direction is the difference between "rejects expired tokens" and "allows
# expired tokens".  A lexical match that implements the opposite direction is
# not coverage.
_ASK_NEGATIVE_RE = re.compile(
    r"\b(?:reject|rejects|rejected|deny|denies|denied|refuse|refuses|refused|"
    r"forbid|forbids|forbidden|must\s+not|may\s+not|shall\s+not|never|prevent|prevents|"
    r"block|blocks|raise|raises|fail|fails|exclude|excludes|invalid|error|"
    r"not\s+accept|not\s+allow)\b",
    re.IGNORECASE,
)
_ASK_POSITIVE_RE = re.compile(
    r"\b(?:accept|accepts|accepted|allow|allows|allowed|permit|permits|permitted|"
    r"support|supports|supported|enable|enables|handle|handles|return\s+true)\b",
    re.IGNORECASE,
)
_CODE_NEGATIVE_RE = re.compile(
    r"\braise\b|\breturn\s+(?:false|none)\b|\bnot\b|\bdeny\b|\breject\b|\brefuse\b|"
    r"\binvalid\b|\berror\b|\bforbidden\b|\.is_(?:none|false)\b",
    re.IGNORECASE,
)
_CODE_POSITIVE_RE = re.compile(
    r"\breturn\s+true\b|\ballow\b|\baccept\b|\bpermit\b|\bsupport\b|\benable\b",
    re.IGNORECASE,
)
# An added executable test is the strongest deterministic evidence a static
# auditor can obtain: it encodes the asserted direction in code.
_TEST_PATH_RE = re.compile(r"(?:^|/)(?:tests?|specs?)/|(?:^|/)test_[^/]*$|_test\.[^/]+$|\.(?:test|spec)\.[^/]+$", re.IGNORECASE)
_ASSERTION_RE = re.compile(r"\bassert\b|\bexpect\s*\(|\.should\b|\bpytest\.raises\b|\bassertRaises\b", re.IGNORECASE)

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

_COMMENT_LINE_PREFIXES = ("#", "//", "/*", "*", '"""', "'''", "<!--", "--", ";")


class Ask(BaseModel):
    """One verbatim ask extracted from the issue body."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ask_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    source: str = Field(min_length=1)


class DiffFile(BaseModel):
    """One file from the closer's diff, with its patch decoded to text.

    ``patch_available`` is false when GitHub omitted the textual patch (a binary
    asset or a file too large to inline).  Such a file is not evidence of an
    untouched obligation: the diff is incomplete rather than negative.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=1)
    status: str = Field(min_length=1)
    patch: str = ""
    patch_available: bool = True


class DiffEvidence(BaseModel):
    """The closer's diff plus whether it is a complete evidence corpus."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    files: tuple[DiffFile, ...] = ()
    complete: bool = True
    detail: str = ""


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
    committed_at: str = ""


class IssueComment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    created_at: str = ""
    updated_at: str = ""
    author: str = ""
    author_association: str = ""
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
    state_reason: str | None = None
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


def _is_binding_prose(text: str) -> bool:
    """Whether a paragraph in an enumerated section is a requirement, not a note."""
    return _BINDING_MODAL_RE.search(text) is not None


def _split_sections(lines: list[str]) -> list[tuple[str | None, list[str]]]:
    """Split Markdown body lines into heading-delimited sections."""
    sections: list[tuple[str | None, list[str]]] = []
    label: str | None = None
    body: list[str] = []
    in_fence = False
    for raw_line in lines:
        line = raw_line.rstrip()
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            body.append(line)
            continue
        heading = None if in_fence else _HEADING_RE.match(line)
        if heading is not None:
            sections.append((label, body))
            label = heading.group(2).strip()
            body = []
            continue
        body.append(line)
    sections.append((label, body))
    return sections


def _collect_section(source: str, kind: str | None, lines: list[str]) -> list[tuple[str, str, bool]]:
    """Collect asks from one section, honouring inline labels and scope notes."""
    entries: list[tuple[str, str, bool]] = []
    paragraph: list[str] = []
    in_fence = False

    def flush() -> None:
        if paragraph and kind is not None:
            text = " ".join(paragraph).strip()
            if len(_WORD_RE.findall(text)) >= 2:
                entries.append((source, text, True))
        paragraph.clear()

    for raw_line in lines:
        line = raw_line.rstrip()
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            flush()
            continue
        if in_fence:
            continue
        if _NOISE_RE.match(line):
            flush()
            continue
        if not line.strip():
            flush()
            continue
        bullet = _BULLET_RE.match(line) or _NUMBERED_RE.match(line)
        if bullet is not None:
            flush()
            if kind is not None:
                entries.append((source, bullet.group(2).strip(), False))
            continue
        inline = _INLINE_SECTION_RE.match(line)
        if inline is not None:
            flush()
            source = inline.group("label").strip()
            kind = _section_kind(source)
            rest = inline.group("rest") or ""
            following = _NEXT_SECTION_RE.search(rest)
            if following is not None:
                rest = rest[: following.start()].rstrip()
            if kind is not None and rest.strip():
                paragraph.append(rest.strip())
            continue
        marker = _INLINE_ACCEPTANCE_RE.search(line)
        if marker is not None:
            prefix = line[: marker.start()].strip()
            if prefix and kind is not None:
                paragraph.append(prefix)
            flush()
            source = marker.group("label").strip()
            kind = _section_kind(source)
            rest = line[marker.end() :]
            following = _NEXT_SECTION_RE.search(rest)
            if following is not None:
                rest = rest[: following.start()].rstrip()
            if kind is not None and rest.strip():
                paragraph.append(rest.strip())
            continue
        if line.startswith((" ", "\t")) and entries and not paragraph:
            _append_continuation(entries, line)
            continue
        if kind is not None:
            paragraph.append(line.strip())

    flush()
    return entries


def _collect_items(lines: list[str]) -> list[tuple[str, str]]:
    """Collect bullet, numbered, and paragraph asks with their section source.

    Sections may be Markdown headings or inline labels such as ``Acceptance:``
    on their own line, or a mid-paragraph ``Acceptance:`` marker.  An
    ``## Absorbed`` block is appended history from an issue that was already
    closed and is excluded, unless the block itself states that its obligation
    remains active.  A block-level ``still open`` or ``remains binding`` keeps
    its asks; a heading alone does not.

    When a section enumerates its asks as a list, a prose paragraph in that
    same section is context (a scope or ownership note) unless it carries a
    normative modal (``must``, ``shall``, ``required``).  A section written only
    as prose still contributes its paragraph asks, so a binding prose
    requirement beside a bullet list is preserved.
    """
    entries: list[tuple[str, str, bool]] = []
    sections = _split_sections(lines)
    index = 0
    while index < len(sections):
        label, body_lines = sections[index]
        if label is not None and _ABSORBED_RE.match(label):
            # An absorbed heading opens appended history that runs to the end of
            # the body.  It is retired unless some part of that history still
            # declares a binding/active obligation.
            region = sections[index:]
            block = " ".join(" ".join(body) for _, body in region)
            if _ABSORBED_ACTIVE_RE.search(block) is not None:
                for region_label, region_body in region:
                    absorbed = region_label is None or _ABSORBED_RE.match(region_label) is not None
                    source = "Absorbed (still active)" if absorbed else region_label
                    kind = "requirement" if absorbed else _section_kind(region_label)
                    entries.extend(_collect_section(source, kind, region_body))
            break
        source = label if label else "body"
        entries.extend(_collect_section(source, _section_kind(source), body_lines))
        index += 1
    enumerated = {source for source, _, is_paragraph in entries if not is_paragraph}
    return [
        (source, text)
        for source, text, is_paragraph in entries
        if not (is_paragraph and source in enumerated) or _is_binding_prose(text)
    ]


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

    An explicitly retired absorbed block (``## Absorbed``) is appended history
    from an issue that is already closed, so it is excluded from the active
    acceptance standard; an absorbed block that declares an active obligation
    (``still open``, ``remains binding``) is retained.  When the issue declares
    acceptance criteria, those criteria are the asks; design sketches and
    requirement notes are context.  When the body declares no ask section, the
    issue title is the ask; a body with no content at all is trivial and yields
    no asks.
    """
    lines = body.splitlines()
    items = _collect_items(lines)
    acceptance = [item for item in items if _section_kind(item[0]) == "acceptance"]
    if acceptance:
        items = [
            item
            for item in items
            if _section_kind(item[0]) == "acceptance" or item[0] == "Absorbed (still active)"
        ]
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
        # ``/-! ... -/`` and similar ellipsis spans are illustrative prose.
        if "..." in cleaned or "\u2026" in cleaned:
            continue
        if len(cleaned) >= 4 and cleaned not in _STOP_WORDS:
            found.add(cleaned)
    without_urls = _URL_RE.sub(" ", text)
    for match in _PATH_RE.finditer(without_urls):
        found.add(match.group(1).casefold())
    for match in _IDENTIFIER_RE.finditer(without_urls):
        found.add(match.group(0).casefold())
    ordered = sorted(found)
    # A path anchor also produces its stem as an identifier anchor; keep only
    # the most specific form so one changed path satisfies the whole anchor.
    return tuple(anchor for anchor in ordered if not any(anchor != other and anchor in other for other in ordered))


def _content_words(text: str) -> tuple[str, ...]:
    words = {match.group(0).casefold() for match in _WORD_RE.finditer(text)}
    return tuple(sorted(word for word in words if word not in _STOP_WORDS))


def _added_lines(patch: str) -> tuple[str, ...]:
    """The added lines of a unified-diff patch.

    Removed lines (``-``), unchanged context (`` ``), and hunk headers are not
    additions, so they cannot prove that the closer implemented anything.
    """
    added: list[str] = []
    for line in patch.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            added.append(line[1:])
    return tuple(added)


def _is_comment_line(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith(_COMMENT_LINE_PREFIXES)


def _added_corpus(files: tuple[DiffFile, ...]) -> str:
    parts: list[str] = []
    for file in files:
        if file.patch_available:
            parts.extend(_added_lines(file.patch))
    return "\n".join(parts).casefold()


def _non_comment_corpus(files: tuple[DiffFile, ...]) -> str:
    parts: list[str] = []
    for file in files:
        if not file.patch_available:
            continue
        parts.extend(line for line in _added_lines(file.patch) if not _is_comment_line(line))
    return "\n".join(parts).casefold()


def _changed_paths(files: tuple[DiffFile, ...]) -> tuple[str, ...]:
    return tuple(file.path.casefold() for file in files)


def _anchor_matches(anchor: str, corpus: str, paths: tuple[str, ...]) -> bool:
    if anchor in corpus:
        return True
    return any(anchor == path or anchor.endswith("/" + path) or path.endswith("/" + anchor) for path in paths)


def _file_evidence(files: tuple[DiffFile, ...], terms: tuple[str, ...]) -> tuple[str, ...]:
    matches: list[str] = []
    for file in files:
        haystack = "\n".join(_added_lines(file.patch)).casefold() if file.patch_available else ""
        if any(term in haystack for term in terms):
            matches.append(file.path)
    return tuple(matches[:3])


def _ask_direction(text: str) -> Direction:
    negative = _ASK_NEGATIVE_RE.search(text) is not None
    positive = _ASK_POSITIVE_RE.search(text) is not None
    if negative and not positive:
        return "negative"
    if positive and not negative:
        return "positive"
    return "neutral"


def _evidence_direction(lines: tuple[str, ...]) -> Direction:
    negative = sum(1 for line in lines if _CODE_NEGATIVE_RE.search(line) is not None)
    positive = sum(1 for line in lines if _CODE_POSITIVE_RE.search(line) is not None)
    if negative and not positive:
        return "negative"
    if positive and not negative:
        return "positive"
    if negative and positive:
        return "mixed"
    return "neutral"


def _direction_contradicts(ask: Direction, evidence: Direction) -> bool:
    if ask == "neutral" or evidence in {"neutral", "mixed"}:
        return False
    return ask != evidence


def _test_assertions(files: tuple[DiffFile, ...], words: tuple[str, ...]) -> tuple[str, ...]:
    """Added executable-test assertions that exercise the ask's own words."""
    matches: list[str] = []
    for file in files:
        if not file.patch_available or _TEST_PATH_RE.search(file.path) is None:
            continue
        for line in _added_lines(file.patch):
            if _ASSERTION_RE.search(line) is None:
                continue
            folded = line.casefold()
            if any(word in folded for word in words):
                matches.append(file.path)
                break
    return tuple(matches[:3])


def _classification(ask: Ask, evidence: DiffEvidence) -> Coverage:
    """Classify one ask against the closer's added lines.

    ``done`` requires added-line evidence of the right direction:
    - every anchor appears in an added line or names a changed file;
    - at least one anchor appears on a **non-comment** added line, so a comment
      that merely mentions the symbol cannot confirm the ask; and
    - for a behavioural ask, the added lines do not implement the opposite
      direction.  An ask with no anchors requires an added executable test
      whose assertion exercises the ask's own words.

    Removed lines, unchanged context, and the commit message never make an ask
    ``done``.  When the diff corpus is incomplete, an unmatched ask is
    ``unverified`` rather than ``untouched`` because an omitted file is not
    evidence that the obligation is untouched.
    """
    files = evidence.files
    if not files:
        return Coverage(ask=ask, classification="unverified", evidence=("no attributable closer diff",))
    corpus = _added_corpus(files)
    searchable = _non_comment_corpus(files)
    paths = _changed_paths(files)
    anchors = _anchors(ask.text)
    words = _content_words(ask.text)
    matched_anchors = tuple(anchor for anchor in anchors if _anchor_matches(anchor, corpus, paths))
    anchor_words = {word for anchor in anchors for word in _content_words(anchor)}
    content_words = tuple(word for word in words if word not in anchor_words)
    matched_words = tuple(word for word in content_words if word in corpus)
    evidence_files = _file_evidence(files, matched_anchors or matched_words)
    if evidence_files == ():
        evidence_files = ("closer added lines" if corpus else "no added line in the closer diff",)

    incomplete = not evidence.complete
    non_comment_lines = tuple(
        line for file in files if file.patch_available for line in _added_lines(file.patch) if not _is_comment_line(line)
    )
    ask_direction = _ask_direction(ask.text)
    evidence_direction = _evidence_direction(tuple(line.casefold() for line in non_comment_lines))

    if anchors:
        if len(matched_anchors) != len(anchors):
            if matched_anchors or matched_words:
                return Coverage(ask=ask, classification="partial", evidence=evidence_files)
            if incomplete:
                return Coverage(
                    ask=ask,
                    classification="unverified",
                    evidence=(f"diff evidence incomplete: {evidence.detail}",),
                )
            return Coverage(ask=ask, classification="untouched", evidence=evidence_files)
        proven_anchors = tuple(anchor for anchor in matched_anchors if _anchor_matches(anchor, searchable, paths))
        if len(proven_anchors) != len(matched_anchors):
            # An anchor that appears only in a comment (or only in removed
            # context) is a mention, not implementation.  Every anchor the ask
            # names must be proven by added code or a changed path.
            return Coverage(ask=ask, classification="partial", evidence=evidence_files)
        if _direction_contradicts(ask_direction, evidence_direction):
            return Coverage(
                ask=ask,
                classification="unverified",
                evidence=(f"closer's added lines run opposite to the ask ({evidence_direction})", *evidence_files),
            )
        if ask_direction in {"negative", "positive"} and evidence_direction == "neutral":
            return Coverage(ask=ask, classification="partial", evidence=evidence_files)
        # Deterministic evidence alone cannot confirm semantic coverage (#245 E02).
        # The itree judgment component (itree#73) owns confirmation; until it
        # records a satisfied judgment for this closure, the disposition is at most
        # unverified.
        return Coverage(
            ask=ask,
            classification="unverified",
            evidence=("deterministic candidate evidence only; semantic judgment required", *evidence_files),
        )

    # No anchors: the only deterministic proof that a prose behaviour is
    # implemented is an added executable test that asserts it.
    test_files = _test_assertions(files, content_words)
    if test_files:
        if _direction_contradicts(ask_direction, _evidence_direction(tuple(
            line.casefold()
            for file in files
            if file.patch_available and _TEST_PATH_RE.search(file.path) is not None
            for line in _added_lines(file.patch)
        ))):
            return Coverage(ask=ask, classification="unverified", evidence=("added test runs opposite to the ask", *test_files))
        # A deterministic test is candidate evidence, not semantic confirmation.
        return Coverage(
            ask=ask,
            classification="unverified",
            evidence=("deterministic candidate evidence only; semantic judgment required", *test_files),
        )
    if _direction_contradicts(ask_direction, evidence_direction):
        return Coverage(
            ask=ask,
            classification="unverified",
            evidence=(f"closer's added lines run opposite to the ask ({evidence_direction})", *evidence_files),
        )
    if matched_words:
        return Coverage(ask=ask, classification="partial", evidence=evidence_files)
    if incomplete:
        return Coverage(
            ask=ask,
            classification="unverified",
            evidence=(f"diff evidence incomplete: {evidence.detail}",),
        )
    return Coverage(ask=ask, classification="untouched", evidence=evidence_files)


def classify_asks(asks: tuple[Ask, ...], evidence: DiffEvidence) -> tuple[Coverage, ...]:
    return tuple(_classification(ask, evidence) for ask in asks)


def exclusion_reason(
    issue: IssueSnapshot,
    *,
    event: ClosureEvent | None = None,
    closure_event: bool = False,
) -> str | None:
    """Return why a closure is out of scope, or None when it must be audited.

    With ``closure_event=True`` the issue is audited for the specific
    ``ClosedEvent`` even if it is currently open: a human may have reopened it
    after the closure, and the delayed audit still owes that closure a record.
    """
    if not closure_event and issue.state != "CLOSED":
        return "issue is not closed"
    reason = event.state_reason if event is not None else issue.state_reason
    if reason is not None and reason.upper() in EXCLUDED_STATE_REASONS:
        return f"closure is marked {reason}"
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
            " The closure event carried no commit or pull-request closer; this source was the single independently"
            " attributable, pre-closure reference by a trusted author with an affirmative completion assertion."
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


def prior_action(
    comments: tuple[IssueComment, ...],
    key: str,
    *,
    auditor: str = AUDITOR_LOGIN,
) -> str | None:
    """Return the authoritative action already recorded for this closure key.

    A marker in any other author's comment is not an audit record.  Only the
    central auditor's own identity authenticates the disposition.
    """
    for comment in comments:
        if comment.author.casefold() != auditor.casefold():
            continue
        for match in _MARKER_RE.finditer(comment.body):
            if match.group(2) == key:
                return match.group(1)
    return None


def prior_judgment(
    comments: tuple[IssueComment, ...],
    key: str,
    *,
    auditor: str = AUDITOR_LOGIN,
) -> str | None:
    """Return the authoritative semantic judgment recorded for this closure key.

    The itree convergence/completion check (#73 / #64) owns semantic coverage.
    Only an auditor-authored judgment marker is authoritative; arbitrary comment
    text cannot certify coverage.
    """
    for comment in comments:
        if comment.author.casefold() != auditor.casefold():
            continue
        for match in _JUDGMENT_RE.finditer(comment.body):
            if match.group(2) == key:
                return match.group(1)
    return None


def _evidence_note() -> str:
    return (
        "Coverage candidate evidence is taken from added lines of the closer's diff: the direction of the change "
        "must match the ask. Removed lines, unchanged context, comment-only mentions, and the commit message are "
        "leads, not coverage. Prose behaviour needs an added executable test that asserts it as candidate evidence. "
        "Deterministic evidence alone yields at most an unverified disposition; a coverage-confirming comment "
        "requires an authoritative itree semantic judgment record for this closure (#245, itree#73/#64)."
    )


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
            f"All {len(coverage)} extracted ask(s) have directional added-line evidence in the closer's diff.",
            "",
            _evidence_note(),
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
        _evidence_note(),
        "",
        "The closure is reopened so the remaining asks stay visible. Complete the remaining asks, or "
        "falsify them against the issue's own acceptance standard, before closing again.",
    ]
    return "\n".join(lines)


_CANDIDATE_EVIDENCE = "deterministic candidate evidence only; semantic judgment required"


def _is_candidate_only(item: Coverage) -> bool:
    return item.classification == "unverified" and any(
        evidence == _CANDIDATE_EVIDENCE for evidence in item.evidence
    )


def plan_audit(
    issue: IssueSnapshot,
    event: ClosureEvent,
    coverage: tuple[Coverage, ...],
    *,
    prior: str | None,
    judgment: str | None = None,
) -> AuditPlan:
    """Decide the single remediation for this closure.

    ``prior`` is the authoritative action marker already posted for this
    closure event.  A reopen marker on a still-closed issue means a previous
    reopen did not stick, so the reopen is retried rather than replaced by a
    duplicate ledger.  A later closure of the same issue by the same closer is
    a different closure event and is audited again, so every closure gets its
    own record.

    Coverage confirmation requires an authoritative semantic judgment recorded by
    the itree convergence/completion check (#73 / #64).  Deterministic candidate
    evidence alone yields at most an ``unverified`` disposition (#245 E02).
    """
    key = closure_key(event)
    candidate_only = coverage and all(
        item.classification == "done" or _is_candidate_only(item) for item in coverage
    )
    if prior is not None:
        if prior == "reopen" and issue.state == "CLOSED":
            # If an authoritative semantic judgment has since arrived, post the
            # confirmation instead of retrying the reopen.
            if candidate_only and judgment == "satisfied":
                return AuditPlan(
                    action="comment",
                    reason=f"all {len(coverage)} ask(s) covered by authoritative semantic judgment",
                    marker=audit_marker("comment", key),
                    body=render_confirmation(issue, event, coverage),
                )
            return AuditPlan(
                action="reopen",
                reason="previous reopen did not stick; retry reopen",
                marker=audit_marker("reopen", key),
                body="",
            )
        return AuditPlan(action="skip", reason=f"already audited as {prior} for this closure", marker=audit_marker("comment", key))

    if candidate_only:
        if judgment == "satisfied":
            return AuditPlan(
                action="comment",
                reason=f"all {len(coverage)} ask(s) covered by authoritative semantic judgment",
                marker=audit_marker("comment", key),
                body=render_confirmation(issue, event, coverage),
            )
        return AuditPlan(
            action="reopen",
            reason="deterministic candidate evidence exists but semantic judgment is required before confirmation",
            marker=audit_marker("reopen", key),
            body=render_ledger(issue, event, coverage),
        )

    return AuditPlan(
        action="reopen",
        reason="one or more asks are not covered by the closer's diff",
        marker=audit_marker("reopen", key),
        body=render_ledger(issue, event, coverage),
    )
