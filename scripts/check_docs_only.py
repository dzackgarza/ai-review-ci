#!/usr/bin/env python3
"""Exit 0 when a commit or push changes only Markdown documents; exit 1 otherwise.

With no argument, judge the staged paths. With a file of pre-push ref lines, judge
every outgoing commit. A new or deleted remote ref is never documentation-only.
"""

import subprocess
import sys
from pathlib import Path


def names(*command: str) -> set[str]:
    output = subprocess.run(["git", *command, "--name-only", "--no-renames", "-z"], check=True, capture_output=True, text=True).stdout
    return {name for name in output.split("\0") if name}


def outgoing(refs: str) -> set[str]:
    paths: set[str] = set()
    for line in refs.splitlines():
        _, new, _, old = line.split()
        if "0" * len(new) in (new, old):
            return set()
        paths |= names("diff", old, new) | names("log", "--no-merges", "--format=", f"{old}..{new}")
    return paths


changed = outgoing(Path(sys.argv[1]).read_text()) if len(sys.argv) > 1 else names("diff", "--cached")
raise SystemExit(not changed or any(not name.endswith(".md") for name in changed))
