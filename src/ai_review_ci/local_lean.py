"""Compile and lint the Lean part of a change with Lake, within the time budget of the local gates.

Lake builds the changed files and the files that import them, so a changed declaration that
breaks an importer is found. The commit gate takes the direct importers and the push gate all
importers. Lean's own linters run in that build with the options of the project. When the
candidate has findings, Lake builds the same files at the base, and only the findings that
the base does not have count.

The worktree is built in place while its Lean files equal the candidate, so finished modules
stay for the next run. Otherwise a snapshot of the candidate is built from the same outputs.
The gate never fetches a dependency: a missing or outdated one is an environment failure.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

from ai_review_ci.local_feedback import Finding, NoResult, excluded, run, supports_tests

CONFIGURATION = ("lakefile.lean", "lakefile.toml", "lean-toolchain", "lake-manifest.json")
SOURCES = ("*.lean", "*lakefile.toml", "*lean-toolchain", "*lake-manifest.json")
ADVICE = "linter.style."
UNPROVED = re.compile(r"\.conjecture|(^|/)AiReviewCi/Answer\.lean$")
IMPORT = re.compile(r"\bimport\s+(?:all\s+)?([^\s-]+)")
IMPORT_LINE = r"^[[:space:]]*((public|private|meta)[[:space:]]+)*import[[:space:]]"
BUILD_MESSAGE = re.compile(r"^(?P<level>error|warning|info)(?:\([^)]*\))?: (?P<path>[^:\s][^:]*\.lean):(?:(?P<line>\d+):\d+:)? ?(?P<text>.*)$")
FILE_MESSAGE = re.compile(r"^(?P<path>/[^:]*\.lean):(?P<line>\d+):\d+: (?P<level>error|warning|info)(?:\([^)]*\))?: (?P<text>.*)$")
MESSAGE_END = re.compile(r"^(?:(?:error|warning|info|trace): |[✔⚠✖ℹ] \[|Some required targets logged failures:|Build completed)")
LINTER = re.compile(r"set_option (linter\.[\w.]+) false")
BAD_IMPORT = re.compile(r"^bad import '([^']+)'")
UNSTABLE = re.compile(r"\?[\w✝]+(?:\.\d+)*|✝[⁰¹²³⁴⁵⁶⁷⁸⁹]*")
REQUIRE = re.compile(r"^\s*(?:require\s|\[\[require\]\])", re.MULTILINE)
WAITING = "waiting for the machine-wide QC lock"
ACQUIRED = re.compile(r"^# acquired the machine-wide QC lock after (\d+)s", re.MULTILINE)


class Unavailable(Exception):
    """Lake cannot judge the change in this environment."""


@dataclass
class Build:
    """The messages of one build; an unfinished build has the messages that Lake printed in time."""

    findings: list[Finding] = field(default_factory=list)
    finished: bool = True
    waited: bool = False
    queued: int = 0


def git(root: Path, *arguments: str, index: Path | None = None) -> str:
    environment = {**os.environ, "GIT_INDEX_FILE": str(index)} if index else None
    return os.fsdecode(subprocess.run(["git", *arguments], cwd=root, env=environment, stdout=subprocess.PIPE, check=True).stdout)


def names(output: str) -> list[str]:
    return [name for name in output.split("\0") if name]


def lean_changes(root: Path, version: str, base: str | None) -> tuple[dict[str, str | None], list[str]]:
    """Each changed or new Lean input with its path at the base, then the paths that the change removes."""
    if base is None:
        listed = ["ls-files"] if version == "index" else ["ls-tree", "-r", "--name-only", version]
        everything = names(git(root, *listed, "-z"))
        return {path: None for path in everything if path.endswith((".lean", *CONFIGURATION))}, []
    sides = ["--cached", base] if version == "index" else [base, version]
    fields = iter(git(root, "diff", "--name-status", "--find-renames", "-z", *sides, "--", *SOURCES).split("\0"))
    changed: dict[str, str | None] = {}
    removed = []
    for status in fields:
        if not status:
            continue
        old = next(fields)
        path = next(fields) if status[0] in "RC" else old
        if status[0] in "RD":
            removed.append(old)
        if status[0] != "D":
            changed[path] = None if status[0] == "A" else old
    return changed, removed


def import_graph(root: Path, version: str) -> dict[str, set[str]]:
    """The files that import each module, by the relative source path of the module."""
    tree = ["--cached", "-E", IMPORT_LINE] if version == "index" else ["-E", IMPORT_LINE, version]
    listed = subprocess.run(["git", "grep", "-z", *tree, "--", "*.lean"], cwd=root, capture_output=True, text=True, errors="replace", check=False).stdout
    importers: dict[str, set[str]] = {}
    for line in listed.splitlines():
        path, _, statement = line.partition("\0")
        for module in IMPORT.findall(statement):
            importers.setdefault(module.translate({171: None, 187: None}).replace(".", "/") + ".lean", set()).add(path.removeprefix(f"{version}:"))
    return importers


def importing(paths: list[str], graph: dict[str, set[str]], transitive: bool) -> list[str]:
    seen = dict.fromkeys(paths)
    pending = list(paths)
    found = []
    while pending:
        parts = PurePosixPath(pending.pop(0)).parts
        for start in range(len(parts)):
            for path in sorted(graph.get("/".join(parts[start:]), ())):
                if path not in seen and not excluded(path):
                    seen[path] = None
                    found.append(path)
                    if transitive:
                        pending.append(path)
    return found


def package_of(path: str, tree: Path) -> str | None:
    """The nearest directory above the file that has a Lake configuration."""
    for directory in PurePosixPath(path).parents:
        if any((tree / directory / name).is_file() for name in ("lakefile.lean", "lakefile.toml")):
            return directory.as_posix()
    return None


def packages_directory(package: Path) -> tuple[Path, list[dict[str, str]]]:
    manifest = package / "lake-manifest.json"
    content = json.loads(manifest.read_text()) if manifest.is_file() else {}
    return Path(content.get("packagesDir") or ".lake/packages"), content.get("packages", [])


def checked_out(repository: Path) -> str:
    """The commit of a dependency checkout; the Git variables of the hook name the calling repository."""
    if not repository.is_dir():
        return ""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    command = ["git", "-c", "safe.directory=*", "-C", str(repository), "rev-parse", "HEAD"]
    return subprocess.run(command, env=environment, capture_output=True, text=True, check=False).stdout.strip()


def require_dependencies(tree: Path, package: str) -> None:
    """Refuse a package whose locked dependencies are not checked out and built.

    Lake would clone them, and it would compile Mathlib from source.
    """
    directory, dependencies = packages_directory(tree / package)
    missing = []
    if not (tree / package / "lake-manifest.json").is_file() and any(
        REQUIRE.search((tree / package / name).read_text()) for name in ("lakefile.lean", "lakefile.toml") if (tree / package / name).is_file()
    ):
        missing.append("no lake-manifest.json locks them")
    for dependency in dependencies:
        checkout = tree / package / directory / dependency["name"]
        if dependency["type"] != "git":
            continue
        if checked_out(checkout) != dependency["rev"]:
            missing.append(f"{dependency['name']} is not checked out at the locked revision")
        elif dependency["name"] == "mathlib" and not (checkout / ".lake/build/lib").is_dir():
            missing.append("mathlib has no prebuilt files")
    if missing:
        where = "" if package == "." else f" of {package}"
        raise Unavailable(
            f"the Lean dependencies{where} are not prepared: {'; '.join(missing)}. Prepare them once with the repository's own "
            f"setup recipe, or with: just -f ~/ai-review-ci/justfiles/lean.just -d {package} _lean-build"
        )


def lock_script() -> Path:
    packaged = Path(__file__).with_name("heavy-gate-lock.sh")
    return packaged if packaged.is_file() else Path(__file__).resolve().parents[2] / "tool-artifacts/scripts/heavy-gate-lock.sh"


def pinned_toolchain(package: Path) -> str:
    """The programs of the toolchain that lean-toolchain pins, or an empty string when nothing pins a release.

    Another Lean on PATH would rebuild every dependency with the wrong compiler.
    """
    pin = next((name for directory in (package, *package.parents) if (name := directory / "lean-toolchain").is_file()), None)
    toolchain = pin.read_text().strip() if pin else ""
    if not re.search(r":(?:v\d|nightly-\d)", toolchain):
        return ""
    home = Path(os.environ.get("ELAN_HOME") or Path.home() / ".elan")
    programs = home / "toolchains" / toolchain.replace("/", "--").replace(":", "---") / "bin"
    if (programs / "lake").is_file():
        return str(programs)
    found = shutil.which("lake")
    elan = shutil.which("elan")
    if elan:
        beside = Path(elan).with_name("lake")
        found = str(beside) if beside.exists() and beside.resolve() == Path(elan).resolve() else None
    if found:
        version = subprocess.run([found, "--version"], capture_output=True, text=True, check=False, cwd=package).stdout
        if f"Lean version {toolchain.rpartition(':')[2].removeprefix('v')})" in version:
            return str(Path(found).parent)
    raise Unavailable(f"the pinned Lean toolchain is not installed; install it with: elan toolchain install {toolchain}")


def lake(arguments: list[str], package: Path, deadline: float) -> tuple[int, str]:
    """Run Lake while holding the machine-wide slot of the heavy gates."""
    programs = pinned_toolchain(package)
    if not programs and shutil.which("lake") is None:
        raise Unavailable("lake is not on PATH; install elan, which provides the toolchain of lean-toolchain")
    path = f"PATH={os.pathsep.join(filter(None, [programs, os.environ['PATH']]))}"
    wait = f"AI_REVIEW_CI_HEAVY_GATE_WAIT={max(1, int(deadline - time.monotonic()) + 1)}"
    script = 'source "$1"; shift; exec lake "$@"'
    status, output, error = run(["env", path, wait, "bash", "-euc", script, "lake", str(lock_script()), *arguments], package, deadline)
    return status, output + error


def read_messages(output: str, tree: Path, package: str) -> list[Finding]:
    """The errors, linter findings and uses of sorry in the output of Lake, by repository path."""
    found: list[tuple[str, str, int, list[str]]] = []
    body: list[str] | None = None
    for line in output.splitlines():
        if match := BUILD_MESSAGE.match(line) or FILE_MESSAGE.match(line):
            body = [match["text"]]
            source = Path(os.path.normpath(tree / package / match["path"]))
            relative = source.relative_to(tree).as_posix() if source.is_relative_to(tree) else ""
            if relative and not relative.startswith(".lake/") and "/.lake/" not in relative:
                found.append((match["level"], relative, int(match["line"] or 0), body))
        elif MESSAGE_END.match(line):
            body = None
        elif body is not None:
            body.append(line)
    findings = []
    for level, path, number, lines in found:
        text = "\n".join(lines).strip()
        code = "error"
        if level == "warning":
            linter = LINTER.search(text)
            code = linter[1] if linter else "warning"
            if "declaration uses" in text and "sorry" in text:
                code = "sorry"
            elif "has been deprecated" in text:
                code = "deprecated"
        if level != "info" and not (code == "sorry" and UNPROVED.search(path)):
            findings.append(Finding(path, number, code, text))
    broken = [item.path for item in findings if item.code == "error" and not BAD_IMPORT.match(item.message)]
    return [item for item in findings if not follows_from(item, broken)]


def follows_from(item: Finding, broken: list[str]) -> bool:
    """Lake also reports an import of a module that itself did not compile."""
    missing = BAD_IMPORT.match(item.message)
    if missing is None:
        return False
    source = missing[1].replace(".", "/") + ".lean"
    return any(f"/{path}".endswith(f"/{source}") for path in broken)


def compile_files(paths: list[str], tree: Path, package: str, deadline: float, *, everything: bool = False) -> Build:
    """Build library modules together and elaborate the other files one by one."""
    build = Build()
    directory = tree / package
    files = [PurePosixPath(path).relative_to(package).as_posix() for path in paths]

    def attempt(arguments: list[str]) -> tuple[int, str]:
        try:
            status, output = lake(arguments, directory, deadline)
        except NoResult as partial:
            output = "".join(str(part) for part in partial.args)
            build.finished = False
            build.waited = build.waited or WAITING in output and not ACQUIRED.search(output)
            status = 0
        build.queued += sum(map(int, ACQUIRED.findall(output)))
        return status, output

    def judge(status: int, output: str) -> None:
        findings = read_messages(output, tree, package)
        if status and not any(item.code == "error" for item in findings):
            raise Unavailable(f"Lake did not complete in {directory} (exit {status}):\n{output.strip()}")
        build.findings.extend(findings)

    unknown = r"^error: unknown (?:package|target|module)"
    modules, single = files, []
    status, output = attempt(["build", "--no-ansi", *files]) if files else (0, "")
    if status and re.search(unknown, output, re.MULTILINE):

        def belongs(file: str) -> bool:
            return not re.search(unknown, attempt(["build", "--no-ansi", "--no-build", f"{file}:deps"])[1], re.MULTILINE)

        modules = [file for file in files if belongs(file)]
        single = [file for file in files if file not in modules]
        status, output = attempt(["build", "--no-ansi", *modules]) if modules and build.finished else (0, "")
    judge(status, output)
    if everything and build.finished:
        judge(*attempt(["build", "--no-ansi"]))
    for file in single:
        if build.finished:
            judge(*attempt(["lean", file]))
    build.findings = list(dict.fromkeys(build.findings))
    return build


@contextmanager
def snapshot(root: Path, version: str) -> Iterator[Path]:
    """The files of one version with links to the build outputs of the worktree.

    Lake replaces every output that it rebuilds except traces and setup files, which it
    rewrites in place, so the snapshot has its own copies of those.
    """
    store = Path(os.path.normpath(root / git(root, "rev-parse", "--git-path", "ai-review-ci").strip()))
    store.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lean-", dir=store) as directory:
        tree = Path(directory).resolve() / "tree"
        tree.mkdir()
        index = None
        if version != "index":
            index = tree.with_name("index")
            git(root, "read-tree", version, index=index)
        git(root, "checkout-index", "--all", f"--prefix={tree}/", index=index)
        for configuration in [*tree.glob("**/lakefile.lean"), *tree.glob("**/lakefile.toml")]:
            target = configuration.parent
            source = root / target.relative_to(tree)
            packages = packages_directory(target)[0]
            if (source / packages).is_dir() and not (target / packages).exists():
                (target / packages).parent.mkdir(parents=True, exist_ok=True)
                (target / packages).symlink_to((source / packages).resolve())
            if (source / ".lake/build").is_dir() and not (target / ".lake/build").exists():
                (target / ".lake").mkdir(exist_ok=True)
                link_outputs(source / ".lake/build", target / ".lake/build")
        yield tree


def link_outputs(source: Path, target: Path) -> None:
    def place(origin: str, destination: str) -> str:
        if origin.endswith((".trace", ".json", ".hash")):
            return shutil.copy2(origin, destination)
        try:
            os.link(origin, destination)
        except OSError:
            return shutil.copy2(origin, destination)
        return destination

    shutil.copytree(source, target, symlinks=True, copy_function=place)


def same_sources(root: Path, version: str) -> bool:
    """Whether the Lean inputs of the worktree are those of the candidate."""
    against = [] if version == "index" else [version]
    differs = subprocess.run(["git", "diff", "--quiet", *against, "--", *SOURCES], cwd=root, check=False).returncode
    return not differs and not git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", *SOURCES)


def introduced(findings: list[Finding], known: list[Finding], renamed: dict[str, str]) -> list[Finding]:
    def key(path: str, item: Finding) -> tuple[str, str, str]:
        return path, item.code, UNSTABLE.sub("?", item.message)

    old = Counter(key(item.path, item) for item in known)
    fresh = []
    for item in findings:
        name = key(renamed.get(item.path, item.path), item)
        if old[name]:
            old[name] -= 1
        else:
            fresh.append(item)
    return fresh


def compare(findings: list[Finding], root: Path, base: str | None, changed: dict[str, str | None], deadline: float) -> tuple[list[Finding], str]:
    """The introduced findings, or all of them with the reason why the base gave no comparison."""
    new = {path for path, old in changed.items() if old is None}
    candidates = [item for item in findings if item.path not in new]
    if not candidates:
        return findings, ""
    if base is None:
        return findings, "there is no base commit"
    if any(PurePosixPath(path).name in CONFIGURATION for path in changed):
        return findings, "the change edits the Lake configuration"
    renamed = {path: old for path, old in changed.items() if old}
    known = []
    try:
        with snapshot(root, base) as tree:
            grouped: dict[str, list[str]] = {}
            for path in dict.fromkeys(renamed.get(item.path, item.path) for item in candidates):
                if (tree / path).is_file() and (package := package_of(path, tree)) is not None:
                    grouped.setdefault(package, []).append(path)
            for package, paths in grouped.items():
                build = compile_files(paths, tree, package, deadline)
                if not build.finished:
                    return findings, "the time budget ended before the base was built"
                known.extend(build.findings)
    except Unavailable as failure:
        return findings, f"the base did not build: {failure}"
    return introduced(findings, known, renamed), ""


def examine(
    root: Path, tree: Path, version: str, base: str | None, changed: dict[str, str | None], removed: list[str], deadline: float, *, transitive: bool
) -> tuple[list[Finding], str, int]:
    """Compile the changed Lean files and their importers; return the findings, why they were not compared, and the steps without a result."""
    sources = [path for path in changed if path.endswith(".lean") and PurePosixPath(path).name != "lakefile.lean" and not excluded(path)]
    users = importing([*sources, *(path for path in removed if path.endswith(".lean"))], import_graph(root, version), transitive)
    configured = {package_of(path, tree) for path in [*changed, *removed] if PurePosixPath(path).name in CONFIGURATION}
    grouped: dict[str, list[str]] = {package: [] for package in configured if package is not None}
    for path in [*sources, *users]:
        package = package_of(path, tree)
        if package is None:
            print(f"Not checked (no Lake package): {path}")
        else:
            grouped.setdefault(package, []).append(path)
    findings = []
    unfinished = 0
    for package, paths in grouped.items():
        require_dependencies(tree, package)
        started = time.monotonic()
        build = compile_files(paths, tree, package, deadline, everything=package in configured)
        findings.extend(build.findings)
        edited = sum(path in changed for path in paths)
        targets = " and the default targets" if package in configured else ""
        scope = f"{edited} changed and {len(paths) - edited} importing file(s){targets}"
        if build.finished:
            queued = f", of which {build.queued} s waiting for another heavy gate" if build.queued else ""
            print(f"Lean: Lake compiled {scope} in {time.monotonic() - started:.1f} s{queued}")
        elif build.waited:
            unfinished += 1
            print(f"No result: Lean: another heavy gate held the machine for the whole time budget; {scope} not compiled")
        else:
            unfinished += 1
            kept = "; compiled modules are kept for the next run" if tree == root else ""
            print(f"No result: Lean: the time budget ended before Lake compiled {scope}{kept}")
    if not findings:
        return [], "", unfinished
    return *compare(findings, root, base, changed, deadline), unfinished


def check(ranges: list[tuple[str, str | None]], scope: Literal["staged", "push"], other_paths: list[str], deadline: float) -> int:
    """Print the Lean findings that each candidate introduces; return the number that blocks it."""
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()).resolve()
    defects = unavailable = unfinished = 0
    edited = list(other_paths)
    for version, base in ranges:
        changed, removed = lean_changes(root, version, base)
        if not changed and not removed:
            continue
        edited.extend([*changed, *removed])
        try:
            if same_sources(root, version):
                findings, uncompared, stopped = examine(root, root, version, base, changed, removed, deadline, transitive=scope == "push")
            else:
                print("Lean: the worktree differs from the candidate, so Lake builds a snapshot of the candidate")
                with snapshot(root, version) as tree:
                    findings, uncompared, stopped = examine(root, tree, version, base, changed, removed, deadline, transitive=scope == "push")
        except Unavailable as failure:
            print(f"ERROR: check unavailable: {failure}", file=sys.stderr)
            unavailable += 1
            continue
        unfinished += stopped
        if uncompared:
            print(f"Not compared with the base, because {uncompared}. In the files that the base has, only errors and sorry block.")
        for item in sorted(findings, key=lambda item: (item.path, item.line, item.code)):
            unknown = bool(uncompared) and changed.get(item.path, item.path) is not None
            advice = item.code.startswith(ADVICE) or unknown and item.code not in ("error", "sorry")
            defects += not advice
            print(f"{'advice: ' if advice else ''}{item.path}:{item.line}: {item.code}: {item.message}", file=sys.stderr)
    if defects and all(supports_tests(path) for path in edited):
        print("This change edits only tests, so a Lean failure is a reproduction and does not block it.")
        defects = 0
    if unfinished:
        print(f"{unfinished} Lean step(s) without a result refuse the change")
    return defects + unavailable + unfinished
