"""Shared timing record: one run-owned JSONL file of OpenTelemetry-context events.

The contract is dzackgarza/ai ``specs/000-feedback-loop/spec.md`` ("Storage, retention,
coverage and owners"). This module adapts the OpenTelemetry Python SDK, which owns span
identity and parent propagation, into the existing JSONL history instead of adding a
collector or a second store:

* ``JsonlSpanProcessor.on_start`` writes the durable ``start`` event synchronously,
  before the measured operation runs, so an interrupted or still-running operation is
  visible; ``on_end`` writes ``end`` with the measured monotonic interval. Nothing waits
  for an exporter that only sees ended spans.
* A run is one file under the caller's Git common directory,
  ``ai-review-ci/timing/pending/<run>.jsonl``. Child processes launched inside a
  measured operation receive ``AI_REVIEW_CI_TIMING_RUN`` (that file) and the W3C
  ``TRACEPARENT``/``TRACESTATE``; a child that records in the same repository joins the
  same file under the propagated parent instead of starting another run. A child in another
  checkout records its own run there, under the same parent, with ``parent_run``.
* Every event carries ``run`` and a stable ``event`` id, so the reader shows a run once
  whether it is still pending locally or already in the archive.
* Context: source revision, dirty state and input fingerprint, tool versions, the owning
  process, the operation argv/cwd/executable and selected environment names as presence
  plus SHA-256 of the value. Raw environment values are never written.
* A failed write is collected in ``Recorder.failures`` and marks the capture incomplete;
  it never changes the measured operation or its native result.

``publish`` moves finalized runs into the archive at an evidence cut. The archive is an
rclone target outside every checkout, by default a folder of the Dropbox remote, so a
published run stays on no disk of the host. It never stages or commits.
"""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

SCHEMA = 2
RUN_ENV = "AI_REVIEW_CI_TIMING_RUN"
PENDING = Path("ai-review-ci/timing/pending")
ARCHIVE_ENV = "AI_REVIEW_CI_TIMING_ARCHIVE"
ARCHIVE = "dropbox:Cloud Archive/timing"
LEGACY_STORES = (Path(".ai-review-ci/python/pytest-history"), Path(".ai-review-ci/sage/pytest-history"))
SELECTED_ENVIRONMENT = (
    "PATH",
    "PYTHONPATH",
    "PYTHONHOME",
    "VIRTUAL_ENV",
    "PYTEST_ADDOPTS",
    "LANG",
    "LC_ALL",
    "TZ",
    "SAGE_BIN",
    "LEAN_PATH",
    "ELAN_HOME",
    "LAKE_HOME",
    "CARGO_HOME",
    "RUSTFLAGS",
    "CC",
    "CXX",
    "CFLAGS",
)
_PROPAGATOR = TraceContextTextMapPropagator()
_HEX = 16


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _git(cwd: Path, *args: str) -> str | None:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def process_start_ticks(pid: int) -> int | None:
    """Kernel start time of ``pid`` in clock ticks, so a reused PID is not taken for the owner."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    return int(stat[stat.rindex(")") + 2 :].split()[19])


def owner() -> dict[str, int | None]:
    return {"pid": os.getpid(), "start_ticks": process_start_ticks(os.getpid())}


def owner_alive(record: Mapping[str, Any]) -> bool:
    pid, ticks = record.get("pid"), record.get("start_ticks")
    return isinstance(pid, int) and ticks is not None and process_start_ticks(pid) == ticks


def boot_id() -> str | None:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return None


def environment_identity(env: Mapping[str, str], names: Sequence[str] = SELECTED_ENVIRONMENT) -> dict[str, dict[str, Any]]:
    """Presence and value fingerprint of each selected name; an empty value is present, an unset one is not."""
    return {name: {"present": True, "sha256": hashlib.sha256(env[name].encode()).hexdigest()} if name in env else {"present": False} for name in names}


def source_identity(cwd: Path) -> dict[str, Any]:
    """Revision, dirty state and an input fingerprint over tracked changes and untracked files."""
    toplevel = _git(cwd, "rev-parse", "--show-toplevel")
    if toplevel is None:
        return {"revision": None, "dirty": None, "input": None, "worktree": str(cwd.resolve()), "common_dir": None}
    root = Path(toplevel)
    revision = _git(root, "rev-parse", "--verify", "--quiet", "HEAD")
    digest = hashlib.sha256()
    diff = subprocess.run(["git", "diff", "HEAD", "--binary"] if revision else ["git", "diff", "--binary"], cwd=root, capture_output=True, check=False)
    digest.update(diff.stdout)
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=root, capture_output=True, check=False)
    names = [name for name in untracked.stdout.decode(errors="surrogateescape").split("\0") if name]
    for name in sorted(names):
        digest.update(b"\0untracked\0" + name.encode(errors="surrogateescape") + b"\0")
        path = root / name
        if path.is_file() and not path.is_symlink():
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    status = _git(root, "status", "--porcelain")
    common = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return {
        "revision": revision,
        "dirty": bool(status) if status is not None else None,
        "input": digest.hexdigest(),
        "worktree": str(root),
        "common_dir": common,
    }


def tool_identity() -> dict[str, Any]:
    def package(name: str) -> str | None:
        try:
            return version(name)
        except PackageNotFoundError:
            return None

    infra = Path(__file__).resolve().parents[2]
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "ai_review_ci": _git(infra, "rev-parse", "HEAD") if (infra / ".git").exists() else package("ai-review-ci"),
        "opentelemetry_sdk": package("opentelemetry-sdk"),
    }


def pending_dir(cwd: Path) -> Path:
    common = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common) / PENDING if common else cwd.resolve() / ".ai-review-ci" / "timing" / "pending"


@dataclass
class Recorder:
    """Appends shared events to one run-owned file; write failures are retained, never raised."""

    path: Path
    run: str
    failures: list[str] = field(default_factory=list)

    def write(self, kind: str, event: str, **fields: Any) -> None:
        line = json.dumps({"schema": SCHEMA, "run": self.run, "event": event, "type": kind, **fields}, sort_keys=True) + "\n"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o644)
            try:
                data = line.encode()
                if os.write(descriptor, data) != len(data):
                    raise OSError(f"short write of {self.path}")
            finally:
                os.close(descriptor)
        except OSError as error:
            self.failures.append(f"{kind} {event}: {error}")


def _span_hex(span: ReadableSpan | Span) -> str:
    return format(span.get_span_context().span_id, f"0{_HEX}x")


def _parent_hex(span: ReadableSpan | Span) -> str | None:
    return format(span.parent.span_id, f"0{_HEX}x") if span.parent is not None else None


class JsonlSpanProcessor(SpanProcessor):
    """Writes each span's durable start when it begins and its measured end when it ends."""

    def __init__(self, recorder: Recorder) -> None:
        self.recorder = recorder
        self.started: dict[int, int] = {}

    def on_start(self, span: Span, parent_context: otel_context.Context | None = None) -> None:
        self.started[span.get_span_context().span_id] = time.monotonic_ns()
        self.recorder.write(
            "start",
            f"{_span_hex(span)}:start",
            span=_span_hex(span),
            parent=_parent_hex(span),
            name=span.name,
            at=_now(),
            monotonic_ns=self.started[span.get_span_context().span_id],
            operation=json.loads(str((span.attributes or {}).get("ai_review_ci.operation", "null"))),
        )

    def on_end(self, span: ReadableSpan) -> None:
        ended = time.monotonic_ns()
        started = self.started.pop(span.get_span_context().span_id)
        attributes = span.attributes or {}
        self.recorder.write(
            "end",
            f"{_span_hex(span)}:end",
            span=_span_hex(span),
            at=_now(),
            monotonic_ns=ended,
            duration_ns=ended - started,
            result=json.loads(str(attributes.get("ai_review_ci.result", "null"))),
            endpoints=str(attributes.get("ai_review_ci.endpoints", "")),
        )


class Run:
    """One recording process: a new run, or a child joining the run named in its environment.

    Every operation is recorded, so the tracer samples always: a sampled-out inherited parent
    must not drop events. A child joins the inherited run only within the same repository,
    because records belong to the repository whose work they measure; a command in another
    checkout starts its own run there, under the same propagated parent span, and names the
    run it came from.
    """

    def __init__(self, cwd: Path, env: Mapping[str, str] | None = None) -> None:
        env = os.environ if env is None else env
        self.cwd = cwd
        inherited = env.get(RUN_ENV)
        carrier = {field: env[field.upper()] for field in _PROPAGATOR.fields if field.upper() in env}
        self.parent_context = _PROPAGATOR.extract(carrier) if inherited else otel_context.Context()
        self.provider = TracerProvider(sampler=ALWAYS_ON)
        self.tracer = self.provider.get_tracer("ai_review_ci.timing")
        store = pending_dir(cwd)
        self.joined = inherited is not None and Path(inherited).resolve().parent == store.resolve()
        self.parent_run = Path(inherited).name.removesuffix(".jsonl") if inherited and not self.joined else None
        if self.joined:
            path = Path(inherited)
            self.recorder = Recorder(path, path.name.removesuffix(".jsonl"))
        else:
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            name = f"{stamp}-{os.urandom(8).hex()}"
            self.recorder = Recorder(store / f"{name}.jsonl", name)
        self.provider.add_span_processor(JsonlSpanProcessor(self.recorder))
        self.process = f"{os.getpid()}-{os.urandom(4).hex()}"
        self.recorder.write(
            "join" if self.joined else "run",
            f"{self.process}:open",
            process=self.process,
            at=_now(),
            clock={"monotonic_ns": time.monotonic_ns(), "boot_id": boot_id()},
            owner=owner(),
            source=source_identity(cwd),
            tools=tool_identity(),
            **({"parent_run": self.parent_run} if self.parent_run else {}),
        )

    @contextmanager
    def span(self, name: str, operation: Mapping[str, Any]) -> Iterator[Span]:
        span = self.tracer.start_span(name, context=self.parent_context, attributes={"ai_review_ci.operation": json.dumps(operation, sort_keys=True)})
        try:
            with trace.use_span(span, end_on_exit=False):
                yield span
        finally:
            span.end()

    def child_environment(self, span: Span, env: Mapping[str, str]) -> dict[str, str]:
        carrier: dict[str, str] = {}
        _PROPAGATOR.inject(carrier, context=trace.set_span_in_context(span))
        return {**env, RUN_ENV: str(self.recorder.path), **{key.upper(): value for key, value in carrier.items()}}

    def note(self, span: Span, kind: str, **fields: Any) -> None:
        self.recorder.write(kind, f"{_span_hex(span)}:{kind}", span=_span_hex(span), at=_now(), monotonic_ns=time.monotonic_ns(), **fields)

    def close(self) -> None:
        self.provider.shutdown()
        capture = "complete" if not self.recorder.failures else "incomplete"
        self.recorder.write("close", f"{self.process}:close", process=self.process, at=_now(), capture=capture, failures=list(self.recorder.failures))


def command_operation(command: Sequence[str], cwd: Path, env: Mapping[str, str]) -> dict[str, Any]:
    executable = shutil.which(command[0], path=env.get("PATH")) if command else None
    return {
        "kind": "command",
        "argv": list(command),
        "cwd": str(cwd),
        "executable": executable,
        "environment": environment_identity(env),
    }


def wait_result(status: int) -> dict[str, Any]:
    """The reaped native status as observed: an exit code or a terminating signal."""
    return {"exit": status} if status >= 0 else {"signal": -status}


@dataclass
class Publication:
    """Outcome of one evidence cut: archived runs, runs left pending, failures, and why the archive was not reached."""

    cut: str
    published: list[str] = field(default_factory=list)
    pending: list[Path] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    unreached: str | None = None


def _opened_at(path: Path) -> str | None:
    """ISO time of the run's first ``run``/``session`` record, or None when unreadable."""
    with path.open(errors="replace") as handle:
        for line in handle:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            return event.get("at") or event.get("started")
    return None


def worktrees(cwd: Path) -> list[Path]:
    """Every checked-out worktree of the clone, whose ignored run stores are pending stores too."""
    listing = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=cwd, capture_output=True, text=True, check=True).stdout
    return [Path(line.removeprefix("worktree ")) for line in listing.splitlines() if line.startswith("worktree ")]


def portable(text: str, trees: Sequence[Path]) -> str:
    for path, name in [*((tree, ".") for tree in sorted(trees, key=lambda tree: -len(str(tree)))), (Path.home(), "~")]:
        text = re.sub(re.escape(str(path)) + r'(?=[/"])', name, text)
    return text


def archive_target(cwd: Path) -> str:
    """The directory of this repository in the archive: ``ARCHIVE/OWNER/REPOSITORY``.

    ``AI_REVIEW_CI_TIMING_ARCHIVE`` names another rclone target than the Dropbox folder.
    A repository with no ``origin`` remote is filed under ``local`` by the name of its directory.
    """
    origin = _git(cwd, "remote", "get-url", "origin") or ""
    named = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", origin)
    place = f"{named[1]}/{named[2]}" if named else f"local/{cwd.resolve().name}"
    return f"{os.environ.get(ARCHIVE_ENV, ARCHIVE).rstrip('/')}/{place}"


def publish(cwd: Path, cut: datetime | None = None) -> Publication:
    """Move the finalized runs of an evidence cut into the archive.

    The pending stores are the clone's: its Git-common-directory store and the ignored run
    stores of every worktree. The cut is the moment of the call unless given. A run belongs
    to it when it opened at or before the cut and every recording process has closed or is
    gone; a still-live run, or one opened after the cut (such as the checkpoint's own hooks),
    stays pending for the next cut. The runs of the cut are sent to the archive in one
    ``rclone copy --immutable``, and a pending source is removed only after that copy succeeded.
    When the archive is not reached, every run of the cut stays pending for the next cut and
    ``unreached`` holds the reason. Nothing is written into the checkout, staged or committed.
    """
    moment = (cut or datetime.now(UTC)).astimezone(UTC)
    root = Path(_git(cwd, "rev-parse", "--show-toplevel") or cwd)
    target = archive_target(root)
    result = Publication(cut=moment.isoformat())
    trees = worktrees(cwd)
    candidates = sorted(pending_dir(cwd).glob("*.jsonl")) + [path for tree in trees for store in LEGACY_STORES for path in sorted((tree / store).glob("*.jsonl"))]
    with tempfile.TemporaryDirectory(prefix="timing-cut-") as held:
        outgoing: list[tuple[Path, Path]] = []
        for path in candidates:
            try:
                opened = _opened_at(path)
                if (opened is not None and datetime.fromisoformat(opened).astimezone(UTC) > moment) or not finalized(path):
                    result.pending.append(path)
                    continue
                copy = Path(held) / path.name
                segment = 1
                while copy.exists():
                    copy = Path(held) / f"{path.stem}.{segment}.jsonl"
                    segment += 1
                copy.write_text(portable(path.read_text(), trees))
                outgoing.append((path, copy))
            except (OSError, ValueError) as error:
                result.pending.append(path)
                result.failures.append(f"{path}: {error}")
        if not outgoing:
            return result
        try:
            sent = subprocess.run(["rclone", "copy", "--immutable", held, target], capture_output=True, text=True, check=False)
            refusal = None if sent.returncode == 0 else (sent.stderr.strip().splitlines() or [f"rclone exited {sent.returncode}"])[-1]
        except OSError as error:
            refusal = str(error)
        if refusal is not None:
            result.unreached = f"{target}: {refusal}"
            result.pending.extend(path for path, _ in outgoing)
            return result
        for path, copy in outgoing:
            path.unlink()
            result.published.append(f"{target}/{copy.name}")
    return result


def finalized(path: Path) -> bool:
    lines = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            lines.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if lines and lines[0].get("type") == "session":
        return lines[-1].get("type") == "finish"
    opened = {event["process"]: event for event in lines if event.get("type") in {"run", "join"}}
    closed = {event["process"] for event in lines if event.get("type") == "close"}
    return bool(opened) and all(process in closed or not owner_alive(event.get("owner", {})) for process, event in opened.items())


def timing_publish(repo: Path = Path()) -> None:
    """Move this checkout's finalized timing runs into the archive, off the disks of the host; nothing is staged or committed.

    Prints one archived run per line after a summary. Exits 1 with each failure on stderr
    when a run of the cut could not be read; those runs stay pending. An archive that is not
    reached is reported on stderr and exits 0: the runs stay pending and go with the next cut.
    """
    result = publish(repo)
    revision = _git(repo, "rev-parse", "HEAD") or "unversioned"
    print(f"Evidence cut {result.cut} at {revision}: archived {len(result.published)} run file(s) in {archive_target(Path(_git(repo, 'rev-parse', '--show-toplevel') or repo))}/; {len(result.pending)} still pending.")
    for path in result.published:
        print(f"  {path}")
    if result.unreached:
        print(f"Timing archive not reached: {result.unreached}", file=sys.stderr)
    if result.failures:
        for failure in result.failures:
            print(f"Timing publication failed: {failure}", file=sys.stderr)
        sys.exit(1)
