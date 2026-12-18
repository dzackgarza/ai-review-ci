r"""Record each pytest run in the shared timing representation.

Loaded by the Python and Sage pytest recipes (``-p qc_test_history --qc-history-dir DIR``).
The events are those of ``ai_review_ci.timing`` (``schema`` 2): every line carries its
run and a stable event id, and is written as it happens.

- ``run`` (or ``join``): the recording process, its owner identity, the source
  revision, dirty state and input fingerprint, and tool versions;
- ``start``/``end`` for the session span and for each test span, with the measured
  monotonic interval and native result (the session's exit status, a test's outcome);
- ``close``: written when the session ends normally, with the capture state.

When pytest runs inside a measured command of the same repository
(``AI_REVIEW_CI_TIMING_RUN`` names a run in this checkout's pending store and the W3C
``TRACEPARENT`` is set), it joins that run file under the propagated parent span.
Otherwise it starts its own run file in ``DIR``, keeping a propagated parent span and
naming the inherited run as ``parent_run``. A run without ``close`` whose process
is still alive reads as pending; one whose process is gone reads as incomplete.

This plugin runs inside the caller's interpreter, which does not carry the QC package,
so it writes the shared format with the standard library and the W3C trace-context
``traceparent`` format instead of importing the OpenTelemetry SDK. Setup, call and
teardown phases and fixture events belong to QC T003.
"""

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

SCHEMA = 2
RUN_ENV = "AI_REVIEW_CI_TIMING_RUN"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--qc-history-dir", help="directory receiving one JSONL timing run per pytest session")


def _git(root: Path, *arguments: str) -> str | None:
    result = subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _start_ticks(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    return int(stat[stat.rindex(")") + 2 :].split()[19])


def _source(root: Path) -> dict[str, Any]:
    toplevel = _git(root, "rev-parse", "--show-toplevel")
    if toplevel is None:
        return {"revision": None, "dirty": None, "input": None, "worktree": str(root), "common_dir": None}
    top = Path(toplevel)
    revision = _git(top, "rev-parse", "--verify", "--quiet", "HEAD")
    digest = hashlib.sha256()
    diff = ["git", "diff", "HEAD", "--binary"] if revision else ["git", "diff", "--binary"]
    digest.update(subprocess.run(diff, cwd=top, capture_output=True, check=False).stdout)
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=top, capture_output=True, check=False)
    for name in sorted(name for name in untracked.stdout.decode(errors="surrogateescape").split("\0") if name):
        digest.update(b"\0untracked\0" + name.encode(errors="surrogateescape") + b"\0")
        path = top / name
        if path.is_file() and not path.is_symlink():
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    status = _git(top, "status", "--porcelain")
    return {
        "revision": revision,
        "dirty": bool(status) if status is not None else None,
        "input": digest.hexdigest(),
        "worktree": str(top),
        "common_dir": _git(top, "rev-parse", "--path-format=absolute", "--git-common-dir"),
    }


def _parent(env: dict[str, str]) -> str | None:
    """The parent span id of a valid W3C ``traceparent`` (version-traceid-spanid-flags)."""
    parts = env.get("TRACEPARENT", "").split("-")
    if len(parts) == 4 and len(parts[2]) == 16 and parts[2] != "0" * 16:
        return parts[2]
    return None


class HistoryRecorder:
    def __init__(self, config: pytest.Config) -> None:
        env = dict(os.environ)
        inherited = env.get(RUN_ENV)
        common = _git(config.rootpath, "rev-parse", "--path-format=absolute", "--git-common-dir")
        store = Path(common) / "ai-review-ci" / "timing" / "pending" if common else None
        # Join only a run of this same repository; a session in another checkout starts its
        # own run under the propagated parent span and names the run it came from.
        joined = bool(inherited) and store is not None and Path(inherited).resolve().parent == store.resolve()
        parent_run = Path(inherited).name.removesuffix(".jsonl") if inherited and not joined else None
        if joined:
            self.path = Path(inherited)
            self.run = self.path.name.removesuffix(".jsonl")
            kind = "join"
        else:
            directory = Path(config.getoption("--qc-history-dir"))
            directory.mkdir(parents=True, exist_ok=True)
            self.run = f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}-{os.urandom(8).hex()}"
            self.path = directory / f"{self.run}.jsonl"
            kind = "run"
        self.failures: list[str] = []
        self.process = f"{os.getpid()}-{os.urandom(4).hex()}"
        self.started: dict[str, tuple[str, int]] = {}
        self.outcomes: dict[str, str] = {}
        self._write(
            kind,
            f"{self.process}:open",
            process=self.process,
            at=_now(),
            clock={"monotonic_ns": time.monotonic_ns()},
            owner={"pid": os.getpid(), "start_ticks": _start_ticks(os.getpid())},
            source=_source(config.rootpath),
            tools={"python": sys.version.split()[0], "platform": platform.platform(), "pytest": pytest.__version__},
            **({"parent_run": parent_run} if parent_run else {}),
        )
        self.session = os.urandom(8).hex()
        arguments = [str(argument) for argument in config.invocation_params.args]
        operation = {"kind": "pytest-session", "args": arguments, "cwd": str(config.invocation_params.dir)}
        self.session_started = self._start(self.session, _parent(env), "pytest-session", operation)

    def _write(self, kind: str, event: str, **fields: Any) -> None:
        line = json.dumps({"schema": SCHEMA, "run": self.run, "event": event, "type": kind, **fields}, sort_keys=True) + "\n"
        try:
            descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o644)
            try:
                os.write(descriptor, line.encode())
            finally:
                os.close(descriptor)
        except OSError as error:
            self.failures.append(f"{kind} {event}: {error}")

    def _start(self, span: str, parent: str | None, name: str, operation: dict[str, Any]) -> int:
        started = time.monotonic_ns()
        self._write("start", f"{span}:start", span=span, parent=parent, name=name, at=_now(), monotonic_ns=started, operation=operation)
        return started

    def _end(self, span: str, started: int, result: dict[str, Any], endpoints: str) -> None:
        ended = time.monotonic_ns()
        self._write("end", f"{span}:end", span=span, at=_now(), monotonic_ns=ended, duration_ns=ended - started, result=result, endpoints=endpoints)

    def pytest_runtest_logstart(self, nodeid: str) -> None:
        span = os.urandom(8).hex()
        self.started[nodeid] = (span, self._start(span, self.session, "pytest-test", {"kind": "pytest-test", "nodeid": nodeid}))

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        match (report.when, report.outcome):
            case ("call", "failed"):
                self.outcomes[report.nodeid] = "failed"
            case (_, "failed"):
                self.outcomes[report.nodeid] = "error"
            case (_, "skipped"):
                self.outcomes[report.nodeid] = "skipped"
            case (_, "passed"):
                self.outcomes.setdefault(report.nodeid, "passed")

    def pytest_runtest_logfinish(self, nodeid: str) -> None:
        span, started = self.started.pop(nodeid)
        self._end(span, started, {"outcome": self.outcomes[nodeid]}, "start: pytest_runtest_logstart; end: pytest_runtest_logfinish")

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        self._end(self.session, self.session_started, {"exit": int(exitstatus)}, "start: pytest_configure; end: pytest_sessionfinish")
        capture = "complete" if not self.failures else "incomplete"
        self._write("close", f"{self.process}:close", process=self.process, at=_now(), capture=capture, failures=list(self.failures))
        for failure in self.failures:
            sys.stderr.write(f"Timing record incomplete: {failure}\n")


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("--qc-history-dir") is None:
        raise pytest.UsageError("qc_test_history requires --qc-history-dir")
    config.pluginmanager.register(HistoryRecorder(config), "qc_test_history_recorder")
