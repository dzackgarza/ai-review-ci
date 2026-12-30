"""Bounded, exact Tasty test selection for a Stack-based Haskell project."""

from __future__ import annotations

import argparse
import fcntl
import os
import re
import subprocess
import sys
import time
from pathlib import Path


class SelectionError(ValueError):
    pass


def select_tests(names: list[str], module: str, case: str | None) -> list[str]:
    """Require the Tasty tree to group every test under its source module name."""
    prefix = module + "."
    matches = [name for name in names if name.startswith(prefix) and (case is None or name == prefix + case)]
    if not matches:
        raise SelectionError(f"no tests matched module {module!r} and case {case!r}")
    if len(matches) != len(set(matches)):
        raise SelectionError("duplicate Tasty test names make exact selection ambiguous")
    if case is not None and len(matches) != 1:
        raise SelectionError("case selection must match exactly one Tasty test")
    return matches


def tasty_literal(value: str) -> str:
    """Tasty's AWK-style pattern compares the complete test name using $0."""
    return '$0 == "' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def _run(argv: list[str], deadline: float, cwd: Path) -> subprocess.CompletedProcess[str]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Haskell focused-test budget exhausted")
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=remaining, check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True)
    parser.add_argument("--case")
    parser.add_argument("--suite", default=":spec", help="Stack test-suite component, e.g. :spec")
    parser.add_argument("--system-ghc", action="store_true", help="Use an already installed system GHC")
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    if not 0 < args.timeout <= 60:
        parser.error("focused execution budget must be between 0 and 60 seconds")
    if args.case is not None and (not args.case or any(c in args.case for c in "\r\n")):
        parser.error("case must be a nonempty single-line exact test name")
    if not re.fullmatch(r":[A-Za-z][A-Za-z0-9_-]*", args.suite):
        parser.error("suite must be a single Stack test component, e.g. :spec")
    root = Path.cwd().resolve()
    selected = Path(args.file)
    if selected.is_absolute() or ".." in selected.parts or selected.suffix not in {".hs", ".lhs"}:
        parser.error("file must be one relative Haskell test source path")
    if not selected.parts or selected.parts[0] not in {"test", "tests"} or not (root / selected).is_file():
        parser.error("file must identify an existing source under test/ or tests/")
    if not (root / selected).resolve().is_relative_to((root / selected.parts[0]).resolve()):
        parser.error("file must be one relative Haskell test source path within test/ or tests/")
    module = selected.stem
    if not re.fullmatch(r"[A-Z][A-Za-z0-9_']*", module):
        parser.error("test filename must be a Haskell module name, e.g. PlanSpec.hs")
    if not (root / "stack.yaml").is_file():
        parser.error("a prepared Stack project with stack.yaml is required")
    deadline = time.monotonic() + args.timeout
    state = root / ".ai-review-ci" / "haskell"
    state.mkdir(parents=True, exist_ok=True)
    with (state / "focused.lock").open("a") as lock:
        try:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Haskell focused-test budget exhausted waiting for lock")
                    time.sleep(min(0.05, remaining))
            stack = ["stack", "--no-install-ghc", *(["--system-ghc"] if args.system_ghc else [])]
            built = _run([*stack, "test", args.suite, "--no-terminal", "--no-run-tests"], deadline, root)
            if built.returncode:
                sys.stdout.write(built.stdout)
                sys.stderr.write(built.stderr)
                return built.returncode
            location = _run([*stack, "path", "--dist-dir"], deadline, root)
            if location.returncode:
                sys.stderr.write(location.stderr)
                return location.returncode
            dist = Path(location.stdout.strip())
            if dist.is_absolute() or ".." in dist.parts:
                raise SelectionError("Stack returned an unsafe dist directory")
            suite_name = args.suite[1:]
            executable = (root / dist / "build" / suite_name / suite_name).resolve()
            if not executable.is_relative_to(root) or not executable.is_file():
                raise SelectionError(f"built Tasty suite executable not found: {executable}")
            listed = _run([str(executable), "--list-tests"], deadline, root)
            sys.stdout.write(listed.stdout)
            sys.stderr.write(listed.stderr)
            if listed.returncode:
                return listed.returncode
            names = [line.strip() for line in listed.stdout.splitlines() if line.strip().startswith(module + ".")]
            chosen = select_tests(names, module, args.case)
            for name in chosen:
                result = _run([str(executable), "--pattern", tasty_literal(name)], deadline, root)
                sys.stdout.write(result.stdout)
                sys.stderr.write(result.stderr)
                if result.returncode:
                    return result.returncode
                if "All 1 tests passed" not in result.stdout:
                    raise SelectionError(f"Tasty did not execute exactly one test for {name}")
            print(f"Haskell focused test: {len(chosen)} exact Tasty case(s) passed")
            return 0
        except (SelectionError, TimeoutError, subprocess.TimeoutExpired, OSError) as error:
            print(f"Haskell focused test failed: {error}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
