"""One-file native test execution with bounded processes and retained evidence."""

import argparse
import fcntl
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from contextlib import suppress
from pathlib import Path
from tempfile import mkdtemp


def junit_counts(report: Path) -> tuple[int, int, bool]:
    root = ET.parse(report).getroot()
    if root.tag not in {"testsuites", "testsuite"}:
        raise ValueError(f"{report}: expected a native JUnit testsuite report")
    cases = [case for case in root.iter("testcase") if case.find("skipped") is None]
    failures = sum(case.find("failure") is not None for case in cases)
    errors = any(True for _ in root.iter("error")) or any(
        int(suite.get("errors", "0")) > 0
        for suite in root.iter()
        if suite.tag in {"testsuite", "testsuites"}
    )
    return len(cases), failures, errors


def run_logged(command: list[str], cwd: Path, timeout: float, log: Path, env: dict[str, str] | None = None) -> int:
    print(f"Command: {shlex.join(command)}\nFull log: {log}", flush=True)
    started = time.monotonic()
    with log.open("wb") as output:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            status = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            status = 124
            print(f"Test process exceeded {timeout:g}s; terminating its process group.", file=sys.stderr)
        except KeyboardInterrupt:
            status = 130
        finally:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    with log.open("rb") as output:
        shutil.copyfileobj(output, sys.stdout.buffer)
    status = status if status >= 0 else 128 - status
    print(f"Test result: exit {status}; elapsed {time.monotonic() - started:.2f}s; full log: {log}", flush=True)
    return status


def git_path(repo: Path, *args: str) -> Path:
    return Path(subprocess.run(["git", "rev-parse", *args], cwd=repo, text=True, stdout=subprocess.PIPE, check=True).stdout.strip())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runner", choices=["bun", "pytest"], required=True)
    parser.add_argument("--file", type=Path, required=True, help="One literal test file in the current repository.")
    parser.add_argument("--case", help="One exact test name (pytest node suffix, Bun full test name).")
    parser.add_argument("--python", help="Prepared Python interpreter; defaults to .venv/bin/python.")
    parser.add_argument("--junit-report", type=Path, help="Native JUnit output; otherwise retained beside the full log.")
    parser.add_argument("--timeout", type=float, default=60, help="Whole-process budget in seconds (default: 60).")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be a finite positive number")
    if args.case is not None and (not args.case.strip() or "\n" in args.case):
        parser.error("--case requires one nonempty exact test name")
    cwd = Path.cwd().resolve()
    root = git_path(cwd, "--show-toplevel").resolve()
    source = args.file.resolve()
    if not source.is_file() or not source.is_relative_to(root):
        parser.error("--file must identify one existing file inside this repository")
    if args.runner == "pytest" and source.suffix != ".py":
        parser.error("pytest --file requires a Python test file")
    if args.runner == "bun" and source.suffix not in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".mts", ".cjs", ".cts"}:
        parser.error("bun --file requires a JavaScript or TypeScript test file")
    if args.runner != "pytest" and args.python is not None:
        parser.error("--python applies only to pytest")
    state = git_path(root, "--path-format=absolute", "--git-common-dir") / "ai-review-ci"
    state.mkdir(exist_ok=True)
    with (state / "test-focus.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"Another focused test is running for {root}. Wait for it to finish before retrying; lock: {lock.name}", file=sys.stderr)
            return 75
        runs = state / "test-focus"
        runs.mkdir(exist_ok=True)
        run = Path(mkdtemp(prefix="run-", dir=runs))
        configured_report = args.junit_report or os.environ.get("AI_REVIEW_CI_JUNIT_REPORT")
        report = Path(configured_report).resolve() if configured_report else run / "junit.xml"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.unlink(missing_ok=True)
        if args.runner == "pytest":
            python = args.python or os.environ.get("AI_REVIEW_CI_TEST_PYTHON") or str(cwd / ".venv/bin/python")
            command = [python, "-m", "pytest", "-q", f"--junitxml={report}", str(source)]
            if args.case is not None:
                command[-1] += f"::{args.case}"
        else:
            command = ["bun", "test", str(source), "--reporter=junit", f"--reporter-outfile={report}"]
            if args.case is not None:
                command.extend(["--test-name-pattern", "^" + re.escape(args.case) + "$"])
        try:
            status = run_logged(command, cwd, args.timeout, run / "output.log")
        except OSError as error:
            print(f"Test runtime unavailable; prepare the environment once or supply --python: {error}", file=sys.stderr)
            return 127
        if status in {124, 130}:
            return status
        try:
            count, failures, errors = junit_counts(report)
        except (OSError, ET.ParseError, ValueError) as error:
            print(f"No valid test report: {error}", file=sys.stderr)
            return status or 2
        print(f"JUnit: {report}; executed {count}; failing test cases {failures}; errors {errors}")
        if count == 0:
            print("The selector executed no tests. Supply one existing file and an exact case name.", file=sys.stderr)
            return status or 5
        if errors or (failures and status == 0):
            return status or 2
        return status


if __name__ == "__main__":
    sys.exit(main())
