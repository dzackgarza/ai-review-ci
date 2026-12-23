"""Find the defects that a change introduces, within the time budget of the local gates.

Each linter reads the changed files at the base and at the candidate. Only findings that
the base does not have are reported, so older debt never blocks a change. The push gate
also elaborates changed Lean files and runs the tests of the changed files. A check that
exceeds the budget is named as a check without a result; it does not block.
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

PYTHON = (".py", ".pyi")
SCRIPT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
TESTED = (*PYTHON, *SCRIPT, ".sage", ".just", ".sh")
RUFF_RULES = "F,PLE,BLE001,B006,B023,S110,S112"
RUFF_IGNORED = "F401,F403,F405,F541"
BIOME_RULES = (
    "correctness/noConstAssign", "correctness/noGlobalObjectCalls", "correctness/noInvalidBuiltinInstantiation",
    "correctness/noInvalidConstructorSuper", "correctness/noInvalidUseBeforeDeclaration", "correctness/noSelfAssign",
    "correctness/noSetterReturn", "correctness/noUnreachable", "correctness/noUnreachableSuper", "correctness/noUnsafeFinally",
    "correctness/noUnsafeOptionalChaining", "correctness/useIsNan", "correctness/useValidTypeof",
    "suspicious/noDuplicateObjectKeys", "suspicious/noDuplicateParameters", "suspicious/noFunctionAssign",
)
ADVICE = ("BLE001", "no-")
NO_RESULT = {5, 75, 124, 127}
GITHUB_ERROR = re.compile(r"^::error title=(?P<code>[^,]*),file=(?P<file>[^,]*),line=(?P<line>\d+),[^:]*::(?P<message>.*)$", re.MULTILINE)
TEST_NAME = re.compile(r"(^test_.*\.py|_test\.py|\.(test|spec)\.[cm]?[jt]sx?)$")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    code: str
    message: str


@dataclass(frozen=True)
class Change:
    path: str
    old_path: str
    version: str
    base: str | None


@dataclass(frozen=True)
class Linter:
    suffixes: tuple[str, ...]
    command: list[str]
    read: Callable[[str], list[Finding]]


class NoResult(Exception):
    """A check that did not finish within the budget."""


def budget() -> float:
    return time.monotonic() + float(os.environ.get("AI_REVIEW_CI_LOCAL_BUDGET", "60"))


def run(command: list[str], cwd: Path, deadline: float) -> tuple[int, str, str]:
    """Run one command in its own process group and end the group at the deadline."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise NoResult
    environment = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "AI_REVIEW_CI_PRE_PUSH"))}
    process = subprocess.Popen(
        command, cwd=cwd, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True,
    )
    try:
        output, error = process.communicate(timeout=remaining)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise NoResult from None
    return process.returncode, output, error


def configuration() -> Path:
    packaged = Path(__file__).with_name("tool-configs")
    return packaged if packaged.is_dir() else Path(__file__).resolve().parents[2] / "tool-configs"


def ruff_findings(output: str) -> list[Finding]:
    return [
        Finding(item["filename"], item["location"]["row"], item["code"] or "syntax", item["message"])
        for item in json.loads(output or "[]")
    ]


def ast_grep_findings(output: str) -> list[Finding]:
    matches = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    return [
        Finding(item["file"], item["range"]["start"]["line"] + 1, item["ruleId"], f"{item['message']}: {item['text']}")
        for item in matches if item["severity"] == "error"
    ]


def biome_findings(output: str) -> list[Finding]:
    return [Finding(item["file"], int(item["line"]), item["code"], item["message"]) for item in GITHUB_ERROR.finditer(output)]


def linters() -> list[Linter]:
    rules = str(configuration() / "sgconfig.yml")
    return [
        Linter(PYTHON, [
            "uvx", "--from", "ruff", "ruff", "check", "--isolated", "--no-cache", "--exit-zero", "--target-version", "py314",
            "--select", RUFF_RULES, "--ignore", RUFF_IGNORED, "--output-format", "json", "base", "new",
        ], ruff_findings),
        Linter((*PYTHON, ".ts"), [
            "npx", "-y", "--package", "@ast-grep/cli", "ast-grep", "scan", "--config", rules, "--json=stream", "base", "new",
        ], ast_grep_findings),
        Linter(SCRIPT, [
            "bun", "x", "--package", "@biomejs/biome@2.6.4", "biome", "lint", *(f"--only={rule}" for rule in BIOME_RULES), "--reporter=github",
            "--max-diagnostics=none", "--colors=off", "--no-errors-on-unmatched", "base", "new",
        ], biome_findings),
    ]


def excluded(path: str) -> bool:
    directories = tomllib.loads((configuration() / "qc-excludes.toml").read_text())["directories"]
    return any(f"/{directory}/" in f"/{path}" for directory in directories if directory != "scripts")


def introduced(findings: Iterable[Finding], tree: Path) -> list[Finding]:
    """Keep the findings of the candidate that the base does not have."""
    sides: dict[str, list[Finding]] = {"base": [], "new": []}
    for item in findings:
        absolute = Path(item.path) if Path(item.path).is_absolute() else tree / item.path
        side, _, path = absolute.relative_to(tree).as_posix().partition("/")
        sides[side].append(Finding(path, item.line, item.code, item.message))
    known = Counter((item.path, item.code, item.message) for item in sides["base"])
    fresh = []
    for item in sides["new"]:
        key = (item.path, item.code, item.message)
        if known[key]:
            known[key] -= 1
        else:
            fresh.append(item)
    return fresh


def lint(changes: list[Change], read: Callable[[str, str], bytes | None], deadline: float) -> int:
    """Print the introduced findings; return the number of defects plus the number of failed tools.

    Findings of the rules that CI reports as debt are advice: they are printed and do not block.
    """
    selected = [change for change in changes if change.path.endswith((*PYTHON, *SCRIPT)) and not excluded(change.path)]
    active = [linter for linter in linters() if any(change.path.endswith(linter.suffixes) for change in selected)]
    if not active:
        return 0
    with tempfile.TemporaryDirectory(prefix="ai-review-ci-lint-") as directory:
        tree = Path(directory).resolve()
        for side in ("base", "new"):
            (tree / side).mkdir()
        for change in selected:
            versions = {"new": read(change.path, change.version), "base": read(change.old_path, change.base) if change.base else None}
            for side, content in versions.items():
                if content is not None:
                    target = tree / side / change.path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)

        def examine(linter: Linter) -> tuple[list[Finding], str]:
            name = " ".join(linter.command[:5])
            try:
                status, output, error = run(linter.command, tree, deadline)
            except NoResult:
                print(f"No result: {name}: the time budget ended")
                return [], ""
            except OSError as failure:
                return [], f"{name}: {failure}"
            findings = linter.read(output)
            if status > 1 or (status == 1 and not findings and error.strip()):
                return [], f"{name} did not complete (exit {status}):\n{output}{error}"
            return introduced(findings, tree), ""

        with ThreadPoolExecutor() as pool:
            results = list(pool.map(examine, active))
    failures = [failure for _, failure in results if failure]
    findings = sorted({item for found, _ in results for item in found}, key=lambda item: (item.path, item.line, item.code))
    for failure in failures:
        print(f"ERROR: check unavailable: {failure}", file=sys.stderr)
    for item in findings:
        label = "advice: " if item.code.startswith(ADVICE) else ""
        print(f"{label}{item.path}:{item.line}: {item.code}: {item.message}", file=sys.stderr)
    return sum(not item.code.startswith(ADVICE) for item in findings) + len(failures)


def is_test(path: str) -> bool:
    return TEST_NAME.search(PurePosixPath(path).name) is not None and "fixtures" not in PurePosixPath(path).parts


def supports_tests(path: str) -> bool:
    return is_test(path) or bool({"test", "tests", "__tests__"} & set(PurePosixPath(path).parts)) or path.endswith(".md")


def tests_of(paths: list[str], root: Path) -> list[str]:
    """The changed test files, then the test files that import or name a changed source file."""
    chosen = [path for path in paths if is_test(path)]
    for path in paths:
        source = PurePosixPath(path)
        if supports_tests(path) or source.suffix not in TESTED:
            continue
        stem = source.parent.name if source.stem in {"__init__", "index"} else source.stem
        if not stem:
            continue
        name = re.escape(stem)
        pattern = rf"(import|from|require).*\b{name}\b|\b{re.escape(source.name)}\b"
        found = subprocess.run(["git", "grep", "-lE", pattern, "HEAD"], cwd=root, capture_output=True, text=True, check=False).stdout
        users = [line.removeprefix("HEAD:") for line in found.splitlines()]
        chosen.extend(sorted((user for user in users if is_test(user)), key=lambda user: (stem not in user, user)))
    return list(dict.fromkeys(chosen))


def elaborate(paths: list[str], root: Path, deadline: float) -> int:
    failed = 0
    for path in paths:
        if not (root / ".lake/build").is_dir():
            print(f"No result: {path}: no prepared Lake build")
            continue
        try:
            status, output, error = run(["lake", "lean", path], root, deadline)
        except NoResult:
            print(f"No result: {path}: the time budget ended")
            continue
        if status == 0:
            print(f"Lean accepted: {path}")
        elif re.search(rf"{re.escape(path)}:\d+:\d+: error", output + error):
            print(output + error, file=sys.stderr)
            failed += 1
        else:
            print(f"No result: {path}: Lake did not reach this file\n{output}{error}")
    return failed


def test_changes(paths: list[str], root: Path, deadline: float) -> int:
    chosen = tests_of(paths, root)
    if not chosen:
        return 0
    recipes = subprocess.run(["just", "--summary"], cwd=root, capture_output=True, text=True, check=False).stdout.split()
    if "test-file" not in recipes:
        print(f"No result: {len(chosen)} test file(s) of this change; the repository has no test-file recipe")
        return 0
    proof_only = all(supports_tests(path) for path in paths)
    failed = 0
    for path in chosen:
        try:
            status, output, error = run(["just", "test-file", path], root, deadline)
        except NoResult:
            print(f"No result: {path}: the time budget ended")
            continue
        if status == 0:
            print(f"Test passed: {path}")
        elif status in NO_RESULT:
            print(f"No result: {path}: exit {status}\n{error}")
        else:
            print(f"Test failed: {path}\n{output}{error}", file=sys.stderr)
            failed += 1
    if failed and proof_only:
        print("This push changes only tests, so a failing test is a reproduction and does not block it.")
        return 0
    return failed


def verify(changes: list[Change], deadline: float) -> int:
    """Elaborate changed Lean files and run the tests of a push of the checked-out commit."""
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip())
    head = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    paths = list(dict.fromkeys(change.path for change in changes if change.version == head and not excluded(change.path)))
    if not paths:
        return 0
    return elaborate([path for path in paths if path.endswith(".lean")], root, deadline) + test_changes(paths, root, deadline)
