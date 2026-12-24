#!/usr/bin/env python3
"""Time the shared Lean commit and push tiers on a copy of a prepared Lake project.

Each run appends one exported theorem to the leaf file, times `test-commit` with the change staged,
then commits it and times `test-push` with the largest budget of the rule. Every run is one row of
`records/tier-timing.tsv`; the script prints the medians and the push budget that the rule derives.
"""

import argparse
import datetime
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[1]
RECORD = CHECKOUT / "records" / "tier-timing.tsv"
COLUMNS = ("date", "project", "revision", "tier", "run", "seconds", "result")
LARGEST = 600
QUIET = ("-c", "core.hooksPath=/dev/null", "-c", "user.name=measure-lean-tiers", "-c", "user.email=measure@localhost")
IMPORT = re.compile(r"^\s*(?:public\s+|meta\s+|private\s+)*import\s+(.+)$")


def push_budget(median: float) -> int:
    """The push budget by the rule: twice the median, rounded up to ten seconds, between 60 and 600."""
    return min(LARGEST, max(60, 10 * math.ceil(2 * median / 10)))


def classify(status: int, output: str) -> str:
    if any(line.startswith("No result") for line in output.splitlines()):
        return "no-result"
    return "failed" if status != 0 else "result"


def row(date: str, project: str, revision: str, tier: str, run: int, seconds: float, result: str) -> str:
    return "\t".join((date, project, revision, tier, str(run), f"{seconds:.1f}", result))


def module_of(path: Path, root: Path) -> str:
    return ".".join(path.relative_to(root).with_suffix("").parts)


def importers(root: Path) -> dict[Path, int]:
    """For each Lean file of the project, the number of project files that import it, directly or not."""
    files = [path for path in root.rglob("*.lean") if ".lake" not in path.relative_to(root).parts]
    modules = {module_of(path, root): path for path in files}
    direct: dict[Path, set[Path]] = {path: set() for path in files}
    for path in files:
        for line in path.read_text().splitlines():
            found = IMPORT.match(line)
            if found:
                for name in found.group(1).split():
                    if name in modules:
                        direct[modules[name]].add(path)
    counts = {}
    for path in files:
        seen: set[Path] = set()
        pending = list(direct[path])
        while pending:
            user = pending.pop()
            if user not in seen:
                seen.add(user)
                pending.extend(direct[user])
        counts[path] = len(seen)
    return counts


def append_probe(text: str, run: int) -> str:
    """Append the run's exported theorem, inside the last namespace when the file ends by closing it."""
    probe = f"public theorem timingProbe{run} : True := trivial\n"
    lines = text.rstrip("\n").split("\n")
    opened = re.findall(r"^namespace\s+(\S+)\s*$", text, flags=re.MULTILINE)
    closing = re.fullmatch(r"end\s+(\S+)\s*", lines[-1])
    if closing and closing.group(1) in opened:
        return "\n".join([*lines[:-1], "", probe.rstrip("\n"), "", lines[-1]]) + "\n"
    return "\n".join([*lines, "", probe.rstrip("\n")]) + "\n"


def git(directory: Path, *arguments: str) -> None:
    subprocess.run(["git", *QUIET, *arguments], cwd=directory, check=True, capture_output=True)


def scratch(project: Path, into: Path) -> Path:
    """A copy of the project that links its packages, built once, in a repository with a bare origin."""
    copy = into / project.name
    shutil.copytree(project, copy, ignore=lambda directory, names: ["packages"] if Path(directory).name == ".lake" else [".git"] if Path(directory) == project else [])
    (copy / ".lake").mkdir(exist_ok=True)
    (copy / ".lake" / "packages").symlink_to((project / ".lake" / "packages").resolve())
    subprocess.run(["lake", "build"], cwd=copy, check=True, capture_output=True)
    origin = into / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    git(copy, "init", "-q", "-b", "main")
    git(copy, "add", "-A")
    git(copy, "commit", "-qm", "base")
    git(copy, "remote", "add", "origin", str(origin))
    git(copy, "push", "-q", "-u", "origin", "main")
    return copy


def timed(copy: Path, tier: str, environment: dict[str, str]) -> tuple[float, str]:
    started = time.monotonic()
    result = subprocess.run(
        ["just", "-f", str(CHECKOUT / "justfiles" / "lean.just"), "-d", str(copy), f"test-{tier}"],
        cwd=copy, env=environment, capture_output=True, text=True,
    )
    seconds = time.monotonic() - started
    output = result.stdout + result.stderr
    sys.stderr.write(output)
    return seconds, classify(result.returncode, output)


def revision(project: Path) -> str:
    found = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=project, capture_output=True, text=True)
    return found.stdout.strip() or "unknown"


def record(rows: list[str]) -> None:
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    fresh = not RECORD.exists()
    with RECORD.open("a") as handle:
        if fresh:
            handle.write("\t".join(COLUMNS) + "\n")
        handle.writelines(line + "\n" for line in rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--leaf", type=Path, help="the Lean file to change; default: the file with the most importers")
    parser.add_argument("--runs", type=int, default=3)
    arguments = parser.parse_args()
    project = arguments.directory.resolve()
    if not (project / ".lake" / "packages" / "mathlib").is_dir():
        print(f"{arguments.directory}: Mathlib is not prepared; run `lake exe cache get` in that directory first", file=sys.stderr)
        return 2
    counts = importers(project)
    leaf = (project / arguments.leaf).resolve() if arguments.leaf else max(counts, key=lambda path: (counts[path], str(path)))
    date = datetime.datetime.now(datetime.UTC).date().isoformat()
    name, base = project.name, revision(project)
    rows, seconds = [], {"commit": [], "push": []}
    unfinished = False
    with tempfile.TemporaryDirectory(prefix="measure-lean-tiers-") as directory:
        copy = scratch(project, Path(directory))
        target = copy / leaf.relative_to(project)
        for run in range(1, arguments.runs + 1):
            target.write_text(append_probe(target.read_text(), run))
            git(copy, "add", "--", str(target.relative_to(copy)))
            for tier, environment in (("commit", dict(os.environ)), ("push", {**os.environ, "AI_REVIEW_CI_LOCAL_BUDGET": str(LARGEST)})):
                if tier == "push":
                    git(copy, "commit", "-qm", f"timing probe {run}")
                elapsed, result = timed(copy, tier, environment)
                rows.append(row(date, name, base, tier, run, elapsed, result))
                seconds[tier].append(elapsed)
                unfinished |= result != "result"
            git(copy, "push", "-q", "origin", "main")
    record(rows)
    commit, push = statistics.median(seconds["commit"]), statistics.median(seconds["push"])
    print(
        f"commit tier: {arguments.runs} runs, median {commit:.1f} s; push tier: {arguments.runs} runs, median {push:.1f} s; "
        f"push budget by the rule: {push_budget(push)} s"
    )
    return 1 if unfinished else 0


if __name__ == "__main__":
    sys.exit(main())
