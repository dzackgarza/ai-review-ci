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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_review_ci.local_lean import import_graph, importing

DESCRIPTION = "Time the shared Lean commit and push tiers on a copy of a prepared Lake project."
CHECKOUT = Path(__file__).resolve().parents[1]
RECORD = CHECKOUT / "records" / "tier-timing.tsv"
COLUMNS = ("date", "project", "revision", "tier", "run", "seconds", "result")
LARGEST = 600
QUIET = ("-c", "core.hooksPath=/dev/null", "-c", "user.name=measure-lean-tiers", "-c", "user.email=measure@localhost")


def push_budget(median: float) -> int:
    """The push budget by the rule: twice the median, rounded up to ten seconds, between 60 and 600."""
    return min(LARGEST, max(60, 10 * math.ceil(2 * median / 10)))


def classify(status: int, output: str) -> str:
    if any(line.startswith("No result") for line in output.splitlines()):
        return "no-result"
    return "failed" if status != 0 else "result"


def summary(runs: int, commit: float, push: float) -> str:
    """The medians of the measured runs and the push budget that the rule derives from the push median."""
    return f"{runs} run{'' if runs == 1 else 's'}: commit tier median {commit:.1f} s, push tier median {push:.1f} s; push budget {push_budget(push)} s"


def row(date: str, project: str, revision: str, tier: str, run: int, seconds: float, result: str) -> str:
    return "\t".join((date, project, revision, tier, str(run), f"{seconds:.1f}", result))


def most_imported(copy: Path) -> Path:
    """The tracked Lean file that the most project files import, directly or not."""
    listed = subprocess.run(["git", "ls-files", "-z", "--", "*.lean"], cwd=copy, stdout=subprocess.PIPE, text=True, check=True).stdout
    files = [path for path in listed.split("\0") if path]
    graph = import_graph(copy, "HEAD")
    return copy / max(files, key=lambda path: (len(importing([path], graph, True, copy).checked), path))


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
    subprocess.run(["git", *QUIET, *arguments], cwd=directory, check=True, stdout=sys.stderr)


def scratch(project: Path, into: Path) -> Path:
    """A copy of the project that links its packages, built once, in a repository with a bare origin."""
    copy = into / project.name
    shutil.copytree(project, copy, ignore=lambda directory, names: ["packages"] if Path(directory).name == ".lake" else [".git"] if Path(directory) == project else [])
    (copy / ".lake").mkdir(exist_ok=True)
    (copy / ".lake" / "packages").symlink_to((project / ".lake" / "packages").resolve())
    subprocess.run(["lake", "build"], cwd=copy, check=True, stdout=sys.stderr)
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
    """The last commit that changed the measured project directory."""
    found = subprocess.run(["git", "log", "-1", "--format=%h", "--", "."], cwd=project, stdout=subprocess.PIPE, text=True, check=True).stdout.strip()
    if not found:
        raise SystemExit(f"{project}: no commit holds this project; commit it before measuring")
    return found


def record(rows: list[str]) -> None:
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    fresh = not RECORD.exists()
    with RECORD.open("a") as handle:
        if fresh:
            handle.write("\t".join(COLUMNS) + "\n")
        handle.writelines(line + "\n" for line in rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--leaf", type=Path, help="the Lean file to change; default: the file that the most project files import")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--first-run", type=int, default=1, help="the number of the first run, for a project that is measured in pieces")
    arguments = parser.parse_args()
    project = arguments.directory.resolve()
    if not (project / ".lake" / "packages" / "mathlib").is_dir():
        print(f"{arguments.directory}: Mathlib is not prepared; run `lake exe cache get` in that directory first", file=sys.stderr)
        return 2
    date = datetime.datetime.now(datetime.UTC).date().isoformat()
    name, base = project.name, revision(project)
    rows: list[str] = []
    seconds: dict[str, list[float]] = {"commit": [], "push": []}
    unfinished = False
    with tempfile.TemporaryDirectory(prefix="measure-lean-tiers-") as directory:
        copy = scratch(project, Path(directory))
        target = copy / arguments.leaf if arguments.leaf else most_imported(copy)
        for run in range(arguments.first_run, arguments.first_run + arguments.runs):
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
    print(summary(arguments.runs, statistics.median(seconds["commit"]), statistics.median(seconds["push"])))
    return 1 if unfinished else 0


if __name__ == "__main__":
    sys.exit(main())
