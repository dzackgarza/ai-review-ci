"""Find the defects that a change introduces, within the time budget of the local gates.

Each linter reads the changed files at the base and at the candidate. Only findings that
the base does not have are reported, so older debt never blocks a change. The push gate
also runs the fewest test cases that can refute the change; local_lean compiles Lean files in both gates.
A check that exceeds the budget is named as a check without a result and refuses the change.
"""

import hashlib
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
from pathlib import Path

from ai_review_ci.push_proof import PYTHON, SCRIPT, Case, Change, proof_of, supports_tests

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
NO_TEST = 5
NO_RESULT = {NO_TEST, 75, 124, 127}
GITHUB_ERROR = re.compile(r"^::error title=(?P<code>[^,]*),file=(?P<file>[^,]*),line=(?P<line>\d+),[^:]*::(?P<message>.*)$", re.MULTILINE)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    code: str
    message: str


@dataclass(frozen=True)
class Linter:
    suffixes: tuple[str, ...]
    command: list[str]
    read: Callable[[str], list[Finding]]


class NoResult(Exception):
    """A check that did not finish within the budget; its arguments are the output that it gave in time."""


def limit() -> float:
    return float(os.environ.get("AI_REVIEW_CI_LOCAL_BUDGET", "60"))


def budget() -> float:
    return time.monotonic() + limit()


def ended(started: float) -> str:
    """The time of the step that stopped, from its own start, and the budget, for a `No result` line."""
    return f"({time.monotonic() - started:.1f} s of {limit():g} s)"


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
        raise NoResult(*process.communicate()) from None
    return process.returncode, output, error


def configuration() -> Path:
    packaged = Path(__file__).with_name("tool-configs")
    return packaged if packaged.is_dir() else Path(__file__).resolve().parents[2] / "tool-configs"


def prepared(tool: str, runner: list[str]) -> list[str]:
    """The tool in the prepared runtime of this package; a runtime prepared before the tool was added to it uses the runner."""
    directories = (Path(sys.executable).parent, Path(__file__).resolve().parents[2] / ".venv" / "bin")
    return next(([str(directory / tool)] for directory in directories if (directory / tool).is_file()), runner)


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
            *prepared("ruff", ["uvx", "--from", "ruff", "ruff"]), "check", "--isolated", "--no-cache", "--exit-zero", "--target-version", "py314",
            "--select", RUFF_RULES, "--ignore", RUFF_IGNORED, "--output-format", "json", "base", "new",
        ], ruff_findings),
        Linter((*PYTHON, ".ts"), [
            *prepared("ast-grep", ["npx", "-y", "--package", "@ast-grep/cli", "ast-grep"]), "scan", "--config", rules, "--json=stream", "base", "new",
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
    from ai_review_ci.local_check import interpreter

    selected = [change for change in changes if not excluded(change.path) and (
        change.path.endswith((*PYTHON, *SCRIPT))
        or (content := read(change.path, change.version)) is not None and interpreter(change.path, content) == "python"
    )]
    python_scripts = {change.path for change in selected if not change.path.endswith((*PYTHON, *SCRIPT))}
    active = [linter for linter in linters() if any(
        change.path.endswith(linter.suffixes) or (change.path in python_scripts and ".py" in linter.suffixes)
        for change in selected
    )]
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
                    target = tree / side / (change.path + ".py" if change.path in python_scripts else change.path)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)

        def examine(linter: Linter) -> tuple[list[Finding], str]:
            name = " ".join(linter.command[:5])
            started = time.monotonic()
            try:
                status, output, error = run(linter.command, tree, deadline)
            except NoResult:
                return [], f"No result: {name}: the time budget ended {ended(started)}"
            except OSError as failure:
                return [], f"{name}: {failure}"
            findings = linter.read(output)
            if status > 1 or (status == 1 and not findings and error.strip()):
                return [], f"{name} did not complete (exit {status}):\n{output}{error}"
            return introduced(findings, tree), ""

        with ThreadPoolExecutor() as pool:
            results = list(pool.map(examine, active))
    failures = [failure for _, failure in results if failure]
    findings = sorted({
        Finding(item.path[:-3], item.line, item.code, item.message) if item.path.endswith(".py") and item.path[:-3] in python_scripts else item
        for found, _ in results for item in found
    }, key=lambda item: (item.path, item.line, item.code))
    for failure in failures:
        print(f"ERROR: check unavailable: {failure}", file=sys.stderr)
    for item in findings:
        label = "advice: " if item.code.startswith(ADVICE) else ""
        print(f"{label}{item.path}:{item.line}: {item.code}: {item.message}", file=sys.stderr)
    return sum(not item.code.startswith(ADVICE) for item in findings) + len(failures)


def recipe_parameters(name: str, root: Path) -> int:
    """How many parameters a recipe of the repository has; none when the repository has no such recipe."""
    dump = subprocess.run(["just", "--dump", "--dump-format", "json"], cwd=root, capture_output=True, text=True, check=False).stdout
    return len(json.loads(dump or "{}").get("recipes", {}).get(name, {}).get("parameters", []))


def inputs(test: Case, root: Path) -> str:
    """The digest of what a test can read, or nothing when the worktree differs from the commit there.

    The repository's `test-inputs FILE` recipe prints one Git pathspec per line; without it, a test can read every tracked file.
    """
    named = ["."]
    if recipe_parameters("test-inputs", root):
        listed = subprocess.run(["just", "test-inputs", test.path], cwd=root, capture_output=True, text=True, check=True).stdout.splitlines()
        named = [*filter(None, listed), test.path, "justfile"]
    if subprocess.run(["git", "status", "--porcelain", "--", *named], cwd=root, capture_output=True, text=True, check=True).stdout:
        return ""
    files = subprocess.run(["git", "ls-files", "--stage", "--", *named], cwd=root, capture_output=True, text=True, check=True).stdout
    return hashlib.sha256(json.dumps([test.path, test.case, files]).encode()).hexdigest()


def passed(root: Path) -> Path:
    """The directory with one empty file for each test that passed, named by the digest of its inputs."""
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    return Path(common, "ai-review-ci", "passed")


def test_changes(changes: list[Change], root: Path) -> int:
    """Run the chosen tests, and the whole file of a case that the runner names in another way than the source."""
    chosen, left_out = proof_of(changes, root)
    if not chosen:
        return 0
    parameters = recipe_parameters("test-file", root)
    if not parameters:
        print(f"Not run: {len(chosen)} test(s) of this change: the repository has no test-file recipe, so only CI runs them (README, Hook timing)")
        return 0
    if parameters == 1:
        chosen = list(dict.fromkeys(Case(test.path, "") for test in chosen))
    proof_only = all(supports_tests(change.path) for change in changes)
    failed = unfinished = 0
    late: list[Case] = []
    known = passed(root)
    digests = {test: inputs(test, root) for test in chosen}
    earlier = [test for test in chosen if digests[test] and (known / digests[test]).exists()]
    for test in earlier:
        print(f"Test passed earlier: {test}: nothing that it reads has changed since")
    fresh = [test for test in chosen if test not in earlier]
    deadline = budget()
    for test in fresh:
        started = time.monotonic()
        if late or (test != fresh[0] and started >= deadline):
            late.append(test)
            continue
        digest, asked = digests[test], test
        try:
            ends = budget()
            status, output, error = run(["just", "test-file", test.path, *([test.case] if test.case else [])], root, ends)
            if status == NO_TEST and test.case:
                test = Case(test.path, "")
                status, output, error = run(["just", "test-file", test.path], root, ends)
        except NoResult:
            print(f"No result: {test}: the time budget ended {ended(started)}", file=sys.stderr)
            unfinished += 1
            continue
        if status == 0:
            print(f"Test passed: {test}")
            if digest and digest == inputs(asked, root):
                known.mkdir(parents=True, exist_ok=True)
                (known / digest).touch()
        elif status in NO_RESULT:
            print(f"No result: {test}: exit {status}\n{error}", file=sys.stderr)
            unfinished += 1
        else:
            print(f"Test failed: {test}\n{output}{error}", file=sys.stderr)
            failed += 1
    for test in late:
        print(f"Not run: {test}: the time of this push's tests ended")
    ran = {test.path for test in chosen}
    whole = {test.path for test in chosen if not test.case}
    for path, count in sorted(left_out.items()):
        if path not in whole:
            print(f"Not run: {path}{f': {count} other case(s)' if path in ran else ''}: the chosen tests cover its changed lines and names")
    if late or left_out:
        print(f"Tests: {len(fresh) - len(late)} test(s) ran{f' and {len(earlier)} passed earlier' if earlier else ''}, from {len(ran - {test.path for test in late})} of {len(ran | set(left_out))} related test files. CI runs the rest; this push says nothing about them.")
    if unfinished:
        print(f"{unfinished} check(s) without a result: a test that did not run or did not finish proves nothing about the change, so it refuses the push (README, Hook timing).", file=sys.stderr)
    if failed and proof_only:
        print("This push changes only tests, so a failing test is a reproduction and does not block it.")
        return unfinished
    return failed + unfinished


def verify(changes: list[Change]) -> int:
    """Run the tests of a push of the checked-out commit."""
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip())
    head = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    outgoing = [change for change in dict.fromkeys(changes) if change.version == head and not excluded(change.path)]
    return test_changes(outgoing, root) if outgoing else 0
