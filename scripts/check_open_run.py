#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

RUNS = Path(".specify") / "workflows" / "runs"
FINISHED = {"completed", "aborted"}
WORKFLOW_DEFINITIONS = "spec-kit/workflows/"
REFUSAL = """No open Spec Kit run in {root}.
A work assignment enters through speckit-flow before the work. Start or recover the run for this work, then commit:
    speckit-flow start WORK_UNIT
    speckit-flow start --workflow writing WORK_UNIT    (the deliverable is prose)
A trivial task, as "Spec Kit workflows" in the global instructions defines it, needs no run. Commit it with:
    SPECKIT_TRIVIAL=1 git commit ...
Runbook: ~/ai/spec-kit/workflows/README.md"""


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def main() -> int:
    if os.environ.get("SPECKIT_TRIVIAL") == "1":
        return 0
    root = Path(git("rev-parse", "--show-toplevel").strip())
    statuses = [json.loads(path.read_text())["status"] for path in (root / RUNS).glob("*/state.json")]
    if any(status not in FINISHED for status in statuses):
        return 0
    staged = git("diff", "--cached", "--name-only").splitlines()
    if root.resolve() == (Path.home() / "ai").resolve() and staged and all(path.startswith(WORKFLOW_DEFINITIONS) for path in staged):
        return 0
    print(REFUSAL.format(root=root), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
