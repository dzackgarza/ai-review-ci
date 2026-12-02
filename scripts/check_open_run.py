#!/usr/bin/env python3
"""Refuse a commit in a working tree that holds no open Spec Kit workflow run.

``repo-hooks/pre-commit`` runs this first, in every repository. An open run is
one whose status in ``.specify/workflows/runs/<run id>/state.json`` is neither
``completed`` nor ``aborted``. With an open run present, each one is printed so
that the committer sees which work units the working tree holds. A commit in
``~/ai`` that stages only shared workflow definitions needs no run.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

RUNS = Path(".specify") / "workflows" / "runs"
FINISHED = {"completed", "aborted"}
WORKFLOW_DEFINITIONS = "spec-kit/workflows/"
REFUSAL = """No open Spec Kit run in {root}.
Every work assignment enters through speckit-flow before the work. Start or recover the run for this work, then commit:
    speckit-flow start WORK_UNIT
    speckit-flow start --workflow writing WORK_UNIT    (the deliverable is prose)
Runbook: ~/ai/spec-kit/workflows/README.md"""


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def main() -> int:
    root = Path(git("rev-parse", "--show-toplevel").strip())
    states = [json.loads(path.read_text()) for path in sorted((root / RUNS).glob("*/state.json"))]
    open_runs = [state for state in states if state["status"] not in FINISHED]
    if open_runs:
        print("Open Spec Kit runs in this working tree. Commit only the work of one of them:", file=sys.stderr)
        for state in open_runs:
            print(f"  {state['run_id']}  {state['workflow_id']}  {state['current_step_id']}  {state['inputs']['work_unit']}", file=sys.stderr)
        return 0
    staged = git("diff", "--cached", "--name-only").splitlines()
    if root.resolve() == (Path.home() / "ai").resolve() and staged and all(path.startswith(WORKFLOW_DEFINITIONS) for path in staged):
        return 0
    print(REFUSAL.format(root=root), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
