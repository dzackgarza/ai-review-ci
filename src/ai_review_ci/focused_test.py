"""One-file native test execution with bounded processes and retained evidence."""

import argparse
import fcntl
import importlib.util
import json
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
from tempfile import TemporaryDirectory, mkdtemp


def junit_counts(report: Path) -> tuple[int, int, bool]:
    """Count native test cases, disambiguating Vitest's synthetic suite failures and Bun's unhandled-error case."""
    root = ET.parse(report).getroot()
    if root.tag not in {"testsuites", "testsuite"}:
        raise ValueError(f"{report}: expected a native JUnit testsuite report")
    cases = [case for case in root.iter("testcase") if case.find("skipped") is None]
    unhandled = [case for case in cases if root.get("name") == "bun test" and case.get("name") == "(unhandled error)"]
    cases = [case for case in cases if case not in unhandled]
    failures = sum(case.find("failure") is not None for case in cases)
    errors = bool(unhandled) or any(True for _ in root.iter("error")) or any(
        int(suite.get("errors", "0")) > 0
        for suite in root.iter()
        if suite.tag in {"testsuite", "testsuites"}
    )
    if root.get("name") == "vitest tests":
        native = json.loads(Path(f"{report}.json").read_text())
        try:
            results = native["testResults"]
            statuses = [case["status"] for result in results for case in result["assertionResults"]]
            if any(status not in {"passed", "failed", "pending", "skipped", "todo", "disabled"} for status in statuses):
                raise ValueError("Vitest reported an unknown test status")
            count = sum(status in {"passed", "failed"} for status in statuses)
            failed = statuses.count("failed")
            if native["numTotalTests"] != len(statuses) or native["numFailedTests"] != failed:
                raise ValueError("Vitest native assertion records and totals disagree")
            errors = errors or any(result["message"] for result in results) or (count, failed) != (len(cases), failures)
        except (KeyError, TypeError) as error:
            raise ValueError("Invalid native Vitest JSON evidence") from error
        return count, failed, errors
    return len(cases), failures, errors


def run_logged(command: list[str], cwd: Path, timeout: float, log: Path, env: dict[str, str] | None = None) -> int:
    print(f"Command: {shlex.join(command)}\nFull log: {log}", flush=True)
    started = time.monotonic()
    from ai_review_ci import timing

    native_env = dict(os.environ if env is None else env)
    run = timing.Run(cwd, native_env)
    with log.open("wb") as output, TemporaryDirectory(prefix="qc-", dir=native_env.get("TMPDIR")) as scratch:
        native_env.update(TMPDIR=scratch, TMP=scratch, TEMP=scratch)
        output.write(f"Command: {shlex.join(command)}\nWorking directory: {cwd}\nProcess bound: {timeout:g}s\n\n".encode())
        output.flush()
        try:
            with run.span("command", timing.command_operation(command, cwd, native_env)) as span:
                span.set_attribute("ai_review_ci.endpoints", "start: before process creation; end: after the native process is reaped")
                try:
                    process = subprocess.Popen(
                        command, cwd=cwd, env=run.child_environment(span, native_env),
                        stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
                    )
                except OSError as error:
                    launch = {"class": type(error).__name__, "errno": error.errno, "filename": error.filename}
                    span.set_attribute("ai_review_ci.result", json.dumps({"launch_error": launch}))
                    raise
                run.note(span, "spawned", pid=process.pid)
                status: int | None = None
                try:
                    status = process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    status = 124
                    run.note(span, "interrupt", reason="process bound exceeded", bound_seconds=timeout)
                    print(f"Test process exceeded {timeout:g}s; terminating its process group.", file=sys.stderr)
                except KeyboardInterrupt:
                    status = 130
                    run.note(span, "interrupt", reason="keyboard interrupt")
                finally:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    reaped = process.wait()
                    reported = None if status is None else status if status >= 0 else 128 - status
                    span.set_attribute("ai_review_ci.result", json.dumps({**timing.wait_result(reaped), "reported": reported}))
        finally:
            run.close()
            for failure in run.recorder.failures:
                message = f"Timing record incomplete: {failure}\n"
                output.write(message.encode())
                sys.stderr.write(message)
        assert status is not None
        status = status if status >= 0 else 128 - status
        output.write(f"\nExit status: {status}\nElapsed seconds: {time.monotonic() - started:.2f}\n".encode())
    with log.open("rb") as output:
        shutil.copyfileobj(output, sys.stdout.buffer)
    print(f"Test result: exit {status}; elapsed {time.monotonic() - started:.2f}s; full log: {log}", flush=True)
    return status


def git_path(repo: Path, *args: str) -> Path:
    return Path(subprocess.run(["git", "rev-parse", *args], cwd=repo, text=True, stdout=subprocess.PIPE, check=True).stdout.strip())


def _prepared_interpreter() -> None:
    """Hand a focused run to this checkout's prepared interpreter when the timing SDK is absent.

    The shared timing record uses the declared OpenTelemetry SDK, which the central
    preparation route (``uv sync --locked``, the ``_prepare-test`` recipe) installs into the
    QC checkout's ``.venv``. A focused run never installs anything: an interpreter without
    the prepared dependencies hands over to the prepared one or stops with that command.
    """
    if all(importlib.util.find_spec(package) is not None for package in ("opentelemetry", "opentelemetry.sdk")):
        return
    root = Path(__file__).resolve().parents[2]
    prepared = root / ".venv" / "bin" / "python"
    if prepared.is_file() and Path(sys.prefix).resolve() != prepared.parents[1].resolve():
        os.execv(prepared, [str(prepared), sys.argv[0], *sys.argv[1:]])
    sys.exit(f"ERROR: the focused runner's environment is not prepared. FIX: uv sync --locked --project {root}")


def main() -> int:
    started = time.monotonic()
    _prepared_interpreter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runner", choices=["bun", "pytest", "mocha", "vitest", "playwright", "node-script", "lean"], required=True)
    parser.add_argument("--file", type=Path, required=True, help="One literal test or Lean source file in the current repository.")
    parser.add_argument("--case", help="One literal test title, with as many of its group titles before it as identify it, or a pytest node suffix.")
    parser.add_argument("--launcher", type=Path, help="Prepared Mocha wrapper that preserves project setup.")
    parser.add_argument("--require", action="append", default=[], help="Mocha setup module; repeat for multiple modules.")
    parser.add_argument("--node-import", action="append", default=[], help="Node import for Mocha or a standalone Node test script.")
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
    if args.runner == "lean" and (
        source.suffix != ".lean" or re.search(r"[*?\[]", str(args.file)) or args.case is not None or args.junit_report is not None
    ):
        parser.error("Lean checks one literal .lean file without a test case or JUnit report")
    if args.runner not in {"pytest", "lean"} and source.suffix not in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".mts", ".cjs", ".cts"}:
        parser.error("--file requires a JavaScript or TypeScript test file for this runner")
    if args.runner != "pytest" and args.python is not None:
        parser.error("--python applies only to pytest")
    if args.runner != "mocha" and (args.launcher is not None or args.require):
        parser.error("--launcher and --require apply only to Mocha")
    if args.runner not in {"mocha", "node-script"} and args.node_import:
        parser.error("--node-import applies only to Mocha and standalone Node scripts")
    if args.runner == "node-script" and (args.case is not None or args.junit_report is not None):
        parser.error("A standalone Node script has no native case selector or JUnit reporter")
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
        if args.runner == "lean":
            from ai_review_ci import local_lean

            try:
                package, command = local_lean.focused_command(root, source)
                remaining = min(60, args.timeout) - (time.monotonic() - started)
                if remaining <= 0:
                    parser.error("Lean check timed out before elaboration")
                return run_logged(command, package, remaining, run / "output.log")
            except (local_lean.Unavailable, OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
                parser.error(f"Lean check unavailable: {error}")
        configured_report = args.junit_report or os.environ.get("AI_REVIEW_CI_JUNIT_REPORT")
        report = Path(configured_report).resolve() if configured_report else run / "junit.xml"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.unlink(missing_ok=True)
        selected = f"(^| ){re.escape(args.case or '')}$"
        if args.runner == "pytest":
            python = args.python or os.environ.get("AI_REVIEW_CI_TEST_PYTHON") or str(cwd / ".venv/bin/python")
            command = [python, "-m", "pytest", "-q", f"--junitxml={report}", str(source)]
            if args.case is not None:
                command[-1] += f"::{args.case}"
        elif args.runner == "bun":
            command = ["bun", "test", "--no-install", str(source), "--reporter=junit", f"--reporter-outfile={report}"]
            if args.case is not None:
                command.extend(["--test-name-pattern", selected])
        elif args.runner == "mocha":
            launcher = args.launcher.resolve() if args.launcher is not None else cwd / "node_modules/.bin/mocha"
            command = [str(launcher), "--no-config", "--no-package", "--fail-zero", "--forbid-only", "--timeout", "30000", "--reporter", "xunit", "--reporter-option", f"output={report}"]
            for module in args.node_import:
                command.extend(["--node-option", f"import={module}"])
            for module in args.require:
                command.extend(["--require", module])
            command.append(str(source))
            if args.case is not None:
                command.extend(["--grep", selected])
        elif args.runner == "vitest":
            Path(f"{report}.json").unlink(missing_ok=True)
            command = ["bun", "run", "--no-install", "vitest", "run", str(source), "--no-file-parallelism", "--maxWorkers=1", "--reporter=default", "--reporter=junit", "--reporter=json", f"--outputFile.junit={report}", f"--outputFile.json={report}.json"]
            if args.case is not None:
                command.extend(["--testNamePattern", selected])
        elif args.runner == "playwright":
            command = ["bun", "run", "--no-install", "playwright", "test", "^" + re.escape(str(source)) + "$", "--workers=1", "--retries=0", "--repeat-each=1", "--reporter=line,junit", "--trace=on", f"--output={run / 'artifacts'}"]
            if args.case is not None:
                command.extend(["--grep", selected])
        else:
            command = ["node"]
            for module in args.node_import:
                command.extend(["--import", module])
            command.append(str(source))
        environment = dict(os.environ)
        artifacts = run / "artifacts"
        artifacts.mkdir()
        environment["AI_REVIEW_CI_ARTIFACTS_DIR"] = str(artifacts)
        if args.runner == "playwright":
            environment["PLAYWRIGHT_JUNIT_OUTPUT_FILE"] = str(report)
        try:
            started = time.monotonic()
            status = run_logged(command, cwd, args.timeout, run / "output.log", environment)
            remaining = args.timeout - (time.monotonic() - started)
            if args.runner == "pytest" and status == 5 and remaining > 0:
                print("The default options deselect every test of this selector; running it without their marker expression.", flush=True)
                status = run_logged([*command[:-1], "-m", "", command[-1]], cwd, remaining, run / "output-all-markers.log", environment)
        except OSError as error:
            print(f"Test runtime unavailable; prepare the environment once or supply --python: {error}", file=sys.stderr)
            return 127
        if status in {124, 130}:
            return status
        if args.runner == "node-script":
            print("Standalone script result only; no framework test count or native JUnit report.")
            return status
        try:
            count, failures, errors = junit_counts(report)
        except (OSError, ET.ParseError, ValueError) as error:
            print(f"No valid test report: {error}", file=sys.stderr)
            return status or 2
        print(f"JUnit: {report}; reported non-skipped cases {count}; failure elements {failures}; errors {errors}")
        if count == 0:
            print("The selector executed no tests. Supply one existing file and an exact case name.", file=sys.stderr)
            return status or 2 if errors else 5
        if errors or (failures and status == 0):
            return status or 2
        return status


if __name__ == "__main__":
    sys.exit(main())
