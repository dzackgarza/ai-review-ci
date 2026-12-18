#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Report measured operations across local pending runs and published timing history.

Usage:
  uv run pytest_history.py HISTORY_DIR [SUBSTRING ...]

At a caller, ``HISTORY_DIR`` is normally ``records/timing/``, the tracked published
history. The reader also reads that checkout's local pending observations: the
run-owned files under ``<git-common-dir>/ai-review-ci/timing/pending/`` and the
worktree pytest stores under ``.ai-review-ci/{python,sage}/pytest-history/``. Every
shared event carries its run and event identity, so a run seen both locally and in
published history is shown once.

Each operation whose test node id or command contains any SUBSTRING (all when none is
given) is printed with one row per measurement, oldest first:

  python -c 'raise SystemExit(7)'
    20261218T101500123456Z  0123456789ab        3f2a91c0  exit 7      0.104s
    20261218T101700654321Z  0123456789ab+dirty  9b1d02e4  unfinished  -  (pending)

Run states: ``pending`` while a recording process is still alive; ``incomplete`` when a
recording process ended without closing its capture or a write failed; ``interrupted``
only when an interruption was observed. Records written before the shared format
(``schema`` absent) keep their actual fields: a missing finish line there is reported
as such, not as an interruption. Unreadable lines are reported by path and line only.
"""

import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

PENDING = Path("ai-review-ci/timing/pending")
LEGACY_STORES = (Path(".ai-review-ci/python/pytest-history"), Path(".ai-review-ci/sage/pytest-history"))


def git(*args: str) -> str | None:
    result = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def sources(history: Path) -> list[Path]:
    directories = [history]
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    toplevel = git("rev-parse", "--show-toplevel")
    if common is not None:
        directories.append(Path(common) / PENDING)
    else:
        directories.append(Path.cwd() / ".ai-review-ci/timing/pending")
    root = Path(toplevel) if toplevel else Path.cwd()
    directories.extend(root / store for store in LEGACY_STORES)
    seen: set[Path] = set()
    paths: list[Path] = []
    for directory in directories:
        for path in sorted(directory.glob("*.jsonl")):
            if path.resolve() not in seen:
                seen.add(path.resolve())
                paths.append(path)
    return paths


def load(path: Path) -> list[dict[str, Any]]:
    events = []
    for number, line in enumerate(path.read_text(errors="replace").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            print(f"WARNING: {path}:{number} is not a JSON record; skipped", file=sys.stderr)
            continue
        if isinstance(event, dict):
            events.append(event)
        else:
            print(f"WARNING: {path}:{number} is not a JSON object; skipped", file=sys.stderr)
    return events


def process_start_ticks(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    return int(stat[stat.rindex(")") + 2 :].split()[19])


def alive(owner: dict[str, Any]) -> bool:
    pid, ticks = owner.get("pid"), owner.get("start_ticks")
    return isinstance(pid, int) and ticks is not None and process_start_ticks(pid) == ticks


def revision_label(source: dict[str, Any] | None) -> tuple[str, str]:
    if not source or not source.get("revision"):
        return "unversioned", ((source or {}).get("input") or "-")[:8]
    label = source["revision"][:12] + ("+dirty" if source.get("dirty") else "")
    return label, (source.get("input") or "-")[:8]


def result_label(result: dict[str, Any] | None) -> str:
    if not isinstance(result, dict):
        return "unrecorded"
    if "exit" in result:
        text = f"exit {result['exit']}"
    elif "signal" in result:
        text = f"signal {result['signal']}"
    elif "launch_error" in result:
        error = result["launch_error"]
        text = f"launch error {error.get('class')} errno {error.get('errno')}"
    elif "outcome" in result:
        text = str(result["outcome"])
    else:
        return "unrecorded"
    reported = result.get("reported")
    if reported is not None and result.get("exit") != reported:
        text += f" (reported {reported})"
    return text


def item(start: dict[str, Any]) -> str:
    operation = start.get("operation") or {}
    if operation.get("nodeid"):
        return str(operation["nodeid"])
    if operation.get("argv"):
        return shlex.join(operation["argv"])
    return str(start.get("name"))


def run_state(events: dict[str, dict[str, Any]]) -> str:
    opens = [event for event in events.values() if event.get("type") in {"run", "join"}]
    closes = {event.get("process"): event for event in events.values() if event.get("type") == "close"}
    if any(close.get("capture") != "complete" for close in closes.values()):
        return "  (incomplete: recording failed)"
    if opens and all(event.get("process") in closes for event in opens):
        return ""
    if any(alive(event.get("owner") or {}) for event in opens if event.get("process") not in closes):
        return "  (pending)"
    return "  (incomplete: recorder ended without closing)"


def shared_rows(runs: dict[str, dict[str, dict[str, Any]]]) -> list[tuple[str, str, str]]:
    rows = []
    for run, events in runs.items():
        opens = [event for event in events.values() if event.get("type") in {"run", "join"}]
        header = next((event for event in opens if event["type"] == "run"), opens[0] if opens else {})
        revision, fingerprint = revision_label(header.get("source"))
        state = run_state(events)
        interrupts = {event.get("span"): event for event in events.values() if event.get("type") == "interrupt"}
        ends = {event.get("span"): event for event in events.values() if event.get("type") == "end"}
        label = run.split("-", 1)[0]
        for start in (event for event in events.values() if event.get("type") == "start"):
            end = ends.get(start.get("span"))
            if end is not None:
                cell = f"{result_label(end.get('result')):<10}  {end['duration_ns'] / 1e9:.3f}s"
            else:
                cell = f"{'unfinished':<10}  -"
            interrupt = interrupts.get(start.get("span"))
            note = f"  (interrupted: {interrupt.get('reason')})" if interrupt else ""
            rows.append((item(start), str(start.get("at", "")), f"  {label}  {revision:<18}  {fingerprint:<8}  {cell}{note}{state}"))
    return rows


def legacy_rows(path: Path, events: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    session = events[0]
    run = path.stem.split("-", 1)[0]
    commit = session["commit"][:12] if session.get("commit") else "unversioned"
    if session.get("dirty"):
        commit += "+dirty"
    state = "" if events[-1].get("type") == "finish" else "  (no finish line recorded)"
    finished = {event["nodeid"]: event for event in events if event.get("type") == "test"}
    rows = []
    for event in events:
        if event.get("type") != "start":
            continue
        test = finished.get(event["nodeid"])
        cell = f"{test['outcome']:<10}  {test['duration']:.3f}s" if test else f"{'unfinished':<10}  -"
        rows.append((event["nodeid"], str(session.get("started", "")), f"  {run}  {commit:<18}  {'-':<8}  {cell}{state}"))
    return rows


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("usage: pytest_history.py HISTORY_DIR [SUBSTRING ...]")
    history = Path(sys.argv[1])
    substrings = sys.argv[2:]
    paths = sources(history)
    if not paths:
        sys.exit(f"ERROR: no timing records in {history} or in this checkout's pending stores")

    runs: dict[str, dict[str, dict[str, Any]]] = {}
    legacy: dict[str, tuple[Path, list[dict[str, Any]]]] = {}
    for path in paths:
        events = load(path)
        if not events:
            continue
        if "schema" not in events[0]:
            if events[0].get("type") != "session":
                print(f"WARNING: {path} does not begin with a session line; skipped", file=sys.stderr)
                continue
            legacy.setdefault(path.name.split(".", 1)[0], (path, events))
            continue
        for event in events:
            runs.setdefault(str(event.get("run")), {}).setdefault(str(event.get("event")), event)

    rows: dict[str, list[tuple[str, str]]] = {}
    for key, at, row in shared_rows(runs) + [row for path, events in legacy.values() for row in legacy_rows(path, events)]:
        if substrings and not any(substring in key for substring in substrings):
            continue
        rows.setdefault(key, []).append((at, row))
    if not rows:
        sys.exit(f"ERROR: no recorded operation matches {substrings}")
    for key in sorted(rows):
        print(key)
        print("\n".join(row for _, row in sorted(rows[key])))


if __name__ == "__main__":
    main()
