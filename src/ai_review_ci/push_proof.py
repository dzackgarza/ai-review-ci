"""Choose the fewest tests that together can refute the change of a push.

The cost of a check is its time in every loop. A test that repeats what another chosen test
shows adds time and no evidence, so a push runs one test for each thing that it changes.
CI runs all of them.
"""

import ast
import re
import subprocess
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

PYTHON = (".py", ".pyi")
SCRIPT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
TESTED = (*PYTHON, *SCRIPT, ".sage", ".just", ".sh")
IMPORT = re.compile(
    r"""^[ \t]*(?:import\b[\w\s{},*$]*?from\s*["'][^"']*["']|import\s*["'][^"']*["']|from\s+[\w.]+\s+import[ \t]+(?:\([^)]*\)|.*)|import[ \t]+[\w., \t]+);?[ \t]*$""",
    re.MULTILINE,
)
SILENT = re.compile(r"(describe|suite|context)\b|//|/?\*|#|\W*$")
NAME = re.compile(r"[^\W\d]\w{2,}")
DEFINITION = re.compile(r"(?:export\s+)?(?:async\s+)?(?:def|class|function\*?|const|let|var|type|interface|enum)\s+(\w+)|(\w+)\s*(?::[^=]*)?=")
TITLED = re.compile(r"""(?P<indent>[ \t]*)(?:(?P<group>describe|suite|context)|test|it)\(\s*(?P<quote>["'`])(?P<title>(?:(?!(?P=quote))[^\\\n]|(?!\$\{)\$)+)(?P=quote)\s*,""")
TEST_PATHS = ("test_*.py", "*/test_*.py", "*_test.py", "*.test.*", "*.spec.*")
TEST_NAME = re.compile(r"(^test_.*\.py|_test\.py|\.(test|spec)\.[cm]?[jt]sx?)$")
RECORDS = PurePosixPath("records/timing")

PROSE = re.compile(r""""(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|(?:#|//).*|^[+-]?\s*/?\*.*""", re.MULTILINE)

Claim = tuple[str, str]


@dataclass(frozen=True)
class Change:
    path: str
    old_path: str
    version: str
    base: str | None


@dataclass(frozen=True, order=True)
class Case:
    """One named case of a test file; the name is empty for the whole file."""

    path: str
    case: str

    def __str__(self) -> str:
        return f"{self.path}: {self.case}" if self.case else self.path


def is_test(path: str) -> bool:
    """A test by its name; `focused_test.py` in a `src` tree is a source file whose own name ends in `_test`."""
    parts = PurePosixPath(path).parts
    package = "src" in parts and path.endswith("_test.py") and not {"test", "tests"} & set(parts)
    return TEST_NAME.search(parts[-1]) is not None and "fixtures" not in parts and not package


def supports_tests(path: str) -> bool:
    """A file that a push of tests alone may carry: a test, a file of a test directory, Markdown, or a published timing record.

    Until 31 December 2026 a workflow checkpoint committed the timing records of its evidence cut below `records/timing/`.
    Such a record reports runs and changes no behaviour, so it does not make a red reproduction more than tests.
    New records go to the archive (`timing.publish`) and enter no commit.
    Any other file of that directory can hold code, so it counts as an ordinary change.
    """
    file = PurePosixPath(path)
    record = RECORDS in file.parents and file.suffix == ".jsonl"
    return is_test(path) or bool({"test", "tests", "__tests__"} & set(file.parts)) or path.endswith(".md") or record


def python_functions(source: str, tests: bool) -> Iterator[tuple[str, int, int]]:
    try:
        body = ast.parse(source).body
    except SyntaxError:
        return
    classes = [
        (node.body, f"{node.name}::")
        for node in body
        if isinstance(node, ast.ClassDef)
        and (
            node.name.startswith("Test")
            or (node.bases and node.name.endswith(("Test", "Tests")))
            or any(ast.unparse(base).split(".")[-1] == "TestCase" for base in node.bases)
        )
    ]
    for nodes, prefix in [(body, ""), *classes] if tests else classes:
        for node in nodes:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test") == tests:
                yield (prefix if tests else "") + node.name, min([node, *node.decorator_list], key=lambda item: item.lineno).lineno - 1, node.end_lineno or node.lineno


def python_cases(source: str) -> Iterator[tuple[str, int, int]]:
    return python_functions(source, True)


def script_cases(source: str) -> Iterator[tuple[str, int, int]]:
    lines = source.splitlines()
    groups: list[tuple[str, int]] = []
    for start, line in enumerate(lines):
        groups = [group for group in groups if start < group[1]]
        found = TITLED.match("\n".join(lines[start:start + 2]))
        if not found or not line.strip():
            continue
        end = next((at + 1 for at in range(start, len(lines)) if re.match(rf"{found['indent']}[}})]", lines[at]) or (at == start and line.endswith(");"))), len(lines))
        if found["group"]:
            groups.append((found["title"], end))
        else:
            yield " ".join([*(title for title, _ in groups), found["title"]]), start, end


def definitions_of(lines: list[str]) -> list[str]:
    """The definition at the left margin that each line belongs to; none for a statement that defines nothing."""
    owners: list[str] = []
    current = ""
    for line in lines:
        if re.match(r"[^\s})\]]", line):
            head = DEFINITION.match(line)
            current = (head[1] or head[2]) if head else ""
        owners.append(current)
    for at in reversed(range(len(lines) - 1)):
        if lines[at].startswith("@"):
            owners[at] = owners[at + 1]
    return owners


@dataclass(frozen=True)
class Contents:
    """The lines that a test file states, and the names that each of its cases reaches through the file's own definitions."""

    lines: dict[str, set[str]]
    names: dict[str, set[str]]

    @classmethod
    def read(cls, path: str, source: str) -> "Contents":
        stated = [line.strip() for line in IMPORT.sub(lambda found: "\n" * found.group().count("\n"), source).splitlines()]
        found = list(python_cases(source) if path.endswith(PYTHON) else script_cases(source))
        raw = source.splitlines()
        owner = [""] * len(raw)
        for case, start, end in found:
            owner[start:end] = [case] * (end - start)
        within = definitions_of(raw)
        if path.endswith(PYTHON):
            for method, start, end in python_functions(source, False):
                within[start:end] = [method] * (end - start)
        bodies: dict[str, set[str]] = {}
        definitions: dict[str, set[str]] = {}
        for at, line in enumerate(raw):
            home = bodies.setdefault(owner[at], set()) if owner[at] else definitions.setdefault(within[at], set())
            home.update(NAME.findall(line))
        names = {}
        for case, direct in bodies.items():
            reached, fresh = set(), set(direct)
            while fresh:
                reached |= fresh
                fresh = set().union(*(definitions[name] for name in fresh if name in definitions)) - reached
            names[case] = reached
        lines: dict[str, set[str]] = {case: set() for case in ("", *names)}
        for at, text in enumerate(stated):
            if SILENT.match(text):
                continue
            lines[""].add(text)
            for case in [owner[at]] if owner[at] else [case for case in names if within[at] in names[case]]:
                lines[case].add(text)
        return cls(lines, {"": set(NAME.findall("\n".join(lines[""]))), **names})


def users_of(path: str, root: Path) -> tuple[str, list[str]]:
    """The name under which other files use a source file, and the test files that import or name it, or that have its name.

    A test file that drives a source file only through a command does not name it in its text.
    """
    source = PurePosixPath(path)
    stem = source.parent.name if source.stem in {"__init__", "index"} else source.stem
    if supports_tests(path) or source.suffix not in TESTED or not stem:
        return stem, []
    pattern = rf"(import|from|require).*\b{re.escape(stem)}\b|\b{re.escape(source.name)}\b"
    named = [f":(glob)**/{name}" for name in (f"test_{stem}.py", f"{stem}_test.py", f"{stem}.test.*", f"{stem}.spec.*")]
    found = "".join(
        subprocess.run(["git", "grep", "-lE", text, "HEAD", "--", *paths], cwd=root, capture_output=True, text=True, check=False).stdout
        for text, paths in ((pattern, TEST_PATHS), ("", named))
    )
    return stem, sorted({user for line in found.splitlines() if is_test(user := line.removeprefix("HEAD:"))})


def names_changed(change: Change, root: Path) -> set[str]:
    """The names on the changed lines of a source file, and the definition that Git finds above each of them."""
    if change.base is None:
        return set()
    blobs = [f"{change.base}:{change.old_path}", f"{change.version}:{change.path}"]
    difference = subprocess.run(["git", "diff", "-U0", "-w", *blobs], cwd=root, capture_output=True, text=True, errors="replace", check=False).stdout
    hunks = [line for line in difference.splitlines()[4:] if line.startswith(("@@", "+", "-"))]
    return set(NAME.findall(PROSE.sub("", "\n".join(hunks))))


def texts(files: Iterable[tuple[str, str]], root: Path) -> dict[tuple[str, str], str]:
    """The text of each (path, commit), read by one Git process; a file that the commit lacks has none."""
    wanted = sorted(set(files))
    names = "".join(f"{version}:{path}\n" for path, version in wanted).encode()
    output = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=names, capture_output=True, check=True).stdout
    found, position = {}, 0
    for file in wanted:
        end = output.index(b"\n", position)
        header, position = output[position:end].split(), end + 1
        if header[-1].isdigit():
            size = int(header[-1])
            found[file] = output[position:position + size].decode("utf-8", errors="replace")
            position += size + 1
    return found


def proof_of(changes: list[Change], root: Path) -> tuple[list[Case], dict[str, int]]:
    """Choose the tests; also return, for each related test file, the number of its cases left out.

    A test of a changed test file can refute the lines that it states anew, itself or through a
    definition of its file. A line that the base has in any changed test file only moved, and a
    line that several tests gain needs one of them.
    A test that uses a changed source file can refute that file and each changed name that it reaches.
    A whole file runs only for what no named case of it reaches.
    """
    old = {(change.old_path, change.base) for change in changes if change.base and is_test(change.path)}
    for base, version in {(change.base, change.version) for change in changes if change.base}:
        deleted = subprocess.run(["git", "diff", "--name-only", "--diff-filter=D", base, version], cwd=root, capture_output=True, text=True, check=False).stdout
        old |= {(path, base) for path in deleted.splitlines() if is_test(path)}
    known = {line for (path, _), text in texts(old, root).items() for line in Contents.read(path, text).lines[""]}
    read = {
        path: Contents.read(path, text)
        for (path, _), text in texts(((change.path, change.version) for change in changes if is_test(change.path)), root).items()
    }
    claims: dict[Case, set[Claim]] = {
        Case(path, case): {("tests", ""), *(("tests", line) for line in lines - known)} for path, file in read.items() for case, lines in file.lines.items()
    }
    namesakes: dict[str, set[Claim]] = {}
    for change in changes:
        stem, users = users_of(change.path, root)
        names = names_changed(change, root) if users else set()
        read |= {user: Contents.read(user, text) for (user, _), text in texts(((user, change.version) for user in users if user not in read), root).items()}
        for user in users:
            if stem in user:
                namesakes.setdefault(user, set()).add((change.path, ""))
            for case, reached in read[user].names.items():
                claims.setdefault(Case(user, case), set()).update({(change.path, "")}, ((change.path, name) for name in names & reached))
    chosen: list[Case] = []
    uncovered = set().union(*claims.values())
    for tests in ([test for test in claims if test.case], [test for test in claims if not test.case]):
        while tests and (best := min(tests, key=lambda test: (namesakes.get(test.path, set()).isdisjoint(uncovered), -len(claims[test] & uncovered), test))):
            if not claims[best] & uncovered:
                break
            chosen.append(best)
            uncovered -= claims[best]
    whole = {test.path for test in chosen if not test.case}
    whole |= {path for path, file in read.items() if len(file.names) > 1 and {Case(path, case) for case in file.names if case} <= set(chosen)}
    chosen = list(dict.fromkeys(Case(test.path, "") if test.path in whole else test for test in chosen))
    left = {path: len(file.names) - 1 - sum(test.path == path for test in chosen) for path, file in read.items() if path not in whole}
    return chosen, left
