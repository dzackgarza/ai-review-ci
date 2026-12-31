"""Compile and lint the Lean part of a change with Lake, within the time budget of the local gates.

Lake builds the changed files and the files that import them, so a changed declaration that
breaks an importer is found. The commit gate takes the direct importers and the push gate all
importers. Lean's own linters run in that build with the options of the project. When the
candidate has findings, Lake builds the same files at the base, and only the findings that
the base does not have count. After a finished build, the linters of Batteries for finished
declarations run on the changed library modules that compiled, with the same comparison.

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
import tomllib
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

from ai_review_ci.local_feedback import Finding, NoResult, ended, excluded, run, supports_tests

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
PACKAGE = re.compile(r"^\s*package\s+(«[^»]+»|[\w.-]+)", re.MULTILINE)
WAITING = "waiting for the machine-wide QC lock"
ACQUIRED = re.compile(r"^# acquired the machine-wide QC lock after (\d+)s", re.MULTILINE)
DECLARATION_LINTERS = ("simpNF", "simpComm", "checkType", "synTaut", "unusedHavesSuffices", "impossibleInstance", "nonClassInstance")
DECLARATION_CODE = "linter.declaration."
LINTER_REPORT = re.compile(r"^(?:\S.*?: error: )?/- The `(\w+)` linter reports:")
LINTED_MODULE = re.compile(r"^-- (\S+)$")
LINTED_DECLARATION = re.compile(r"^#check (.+?) /- (.*)$")
PLAIN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_'!?]*")
QUOTES = {171: None, 187: None}


class Unavailable(Exception):
    """Lake cannot judge the change in this environment."""


@dataclass
class Build:
    """The messages of one build; an unfinished build has the messages that Lake printed in time."""

    findings: list[Finding] = field(default_factory=list)
    finished: bool = True
    waited: bool = False
    queued: int = 0
    linted: int = 0
    lint_finished: bool = True
    lint_seconds: float = 0.0


def git(root: Path, *arguments: str, index: Path | None = None, stdin: str | None = None) -> str:
    environment = {**os.environ, "GIT_INDEX_FILE": str(index)} if index else None
    given = None if stdin is None else os.fsencode(stdin)
    return os.fsdecode(subprocess.run(["git", *arguments], cwd=root, env=environment, input=given, stdout=subprocess.PIPE, check=True).stdout)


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
            importers.setdefault(module.translate(QUOTES).replace(".", "/") + ".lean", set()).add(path.removeprefix(f"{version}:"))
    return importers


@dataclass
class Importers:
    """The importing files that see the change, and those left out with the reason."""

    checked: list[str] = field(default_factory=list)
    left_out: dict[str, list[str]] = field(default_factory=dict)
    excluded: Counter[str] = field(default_factory=Counter)


def importing(paths: list[str], graph: dict[str, set[str]], transitive: bool, tree: Path) -> Importers:
    """Follow the imports into the files whose Lake package takes the imported module from the candidate."""
    seen = dict.fromkeys(paths)
    pending = list(paths)
    found = Importers()
    while pending:
        module = pending.pop(0)
        parts = PurePosixPath(module).parts
        for start in range(len(parts)):
            for path in sorted(graph.get("/".join(parts[start:]), ())):
                if path in seen:
                    continue
                seen[path] = None
                if excluded(path):
                    found.excluded[excluded_directory(path)] += 1
                    continue
                reason = unseen(package_of(module, tree), package_of(path, tree), tree)
                if reason:
                    found.left_out.setdefault(reason, []).append(path)
                    continue
                found.checked.append(path)
                if transitive:
                    pending.append(path)
    return found


def excluded_directory(path: str) -> str:
    """The first directory of the path that the shared exclusions name."""
    parents = PurePosixPath(path).parents
    return next(directory.as_posix() for directory in reversed(parents) if directory.parts and excluded(f"{directory.as_posix()}/_"))


def unseen(provider: str | None, user: str | None, tree: Path) -> str:
    """Why the package of an importing file cannot see the candidate's module, or an empty string when it can.

    A package compiles against the candidate when it is the module's own package, when its
    manifest takes that package by path, or when it has no manifest and requires packages,
    which leaves it unprepared and refused. Any other package compiles against something else.
    """
    if provider is None or user is None or provider == user:
        return ""
    package = tree / user
    if not (package / "lake-manifest.json").is_file():
        if requires(package):
            return ""
        return f"{user} does not depend on the package of the changed module"
    entries = packages_directory(package)[1]
    if any(entry["type"] == "path" and same_directory(user, entry["dir"], provider) for entry in entries):
        return ""
    name = comparable(package_name(tree / provider))
    for entry in entries:
        if comparable(entry["name"]) == name:
            if entry["type"] == "git":
                return f"{user} takes {entry['name']} from git at {entry['rev'][:12]}"
            return f"{user} takes {entry['name']} from {entry['dir']}"
    return f"{user} does not depend on the package of the changed module"


def same_directory(user: str, relative: str, provider: str) -> bool:
    return os.path.normpath(os.path.join(user, relative)) == os.path.normpath(provider)


def comparable(name: str) -> str:
    return name.strip("«»").replace("-", "_")


def requires(package: Path) -> bool:
    return any(REQUIRE.search((package / name).read_text()) for name in ("lakefile.lean", "lakefile.toml") if (package / name).is_file())


def package_name(package: Path) -> str:
    """The name of a Lake package, from its manifest or else from its Lake file."""
    manifest = package / "lake-manifest.json"
    if manifest.is_file():
        return str(json.loads(manifest.read_text())["name"])
    if (package / "lakefile.toml").is_file():
        return str(tomllib.loads((package / "lakefile.toml").read_text())["name"])
    match = PACKAGE.search((package / "lakefile.lean").read_text())
    if match is None:
        raise Unavailable(f"{package / 'lakefile.lean'} declares no package")
    return match[1]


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


PROBE = 'git -c safe.directory=* -C "$1" rev-parse HEAD && test -d "$1/.lake/build/lib" && echo built'


def checked_out(repository: Path, package: Path) -> tuple[str, bool]:
    """The commit of a dependency checkout, and whether it holds built files.

    The Git variables of the hook name the calling repository, so the question leaves them out.
    A host can provide elan and lake as links to one launcher, for example into a container. A checkout can then be
    a link that only the launcher resolves. When Lake runs through that launcher, Elan asks the question there.
    """
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    if repository.is_dir():
        command = ["git", "-c", "safe.directory=*", "-C", str(repository), "rev-parse", "HEAD"]
        revision = subprocess.run(command, env=environment, capture_output=True, text=True, check=False).stdout.strip()
        return revision, (repository / ".lake/build/lib").is_dir()
    elan = shutil.which("elan")
    if not (repository.is_symlink() and elan and pinned_toolchain(package) == str(Path(elan).parent)):
        return "", False
    command = [elan, "run", toolchain_pin(package), "sh", "-c", PROBE, "probe", repository.name]
    try:
        asked = subprocess.run(command, cwd=repository.parent.resolve(), env=environment, capture_output=True, text=True, check=False, timeout=30)
    except subprocess.TimeoutExpired:
        return "", False
    lines = asked.stdout.split()
    return (lines[0] if lines else ""), "built" in lines[1:]


def require_dependencies(tree: Path, package: str) -> None:
    """Refuse a package whose locked dependencies are not checked out and built.

    Lake would clone them, and it would compile Mathlib from source.
    """
    directory, dependencies = packages_directory(tree / package)
    missing = []
    if not (tree / package / "lake-manifest.json").is_file() and requires(tree / package):
        missing.append("no lake-manifest.json locks them")
    for dependency in dependencies:
        checkout = tree / package / directory / dependency["name"]
        if dependency["type"] != "git":
            continue
        revision, built = checked_out(checkout, tree / package)
        if revision != dependency["rev"]:
            missing.append(f"{dependency['name']} is not checked out at the locked revision")
        elif dependency["name"] == "mathlib" and not built:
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


def toolchain_pin(package: Path) -> str:
    """The release that the nearest lean-toolchain names, or an empty string."""
    pin = next((name for directory in (package, *package.parents) if (name := directory / "lean-toolchain").is_file()), None)
    return pin.read_text().strip() if pin else ""


def pinned_toolchain(package: Path) -> str:
    """The programs of the toolchain that lean-toolchain pins, or an empty string when nothing pins a release.

    Another Lean on PATH would rebuild every dependency with the wrong compiler.
    Running the lake that Elan provides can download a release, so Elan says what it holds. That also finds the
    release on a host where one launcher provides elan and lake, for example into a container. Such a launcher
    comes first when it holds the release: the builds of the host run there, and so do its prepared dependencies.
    """
    toolchain = toolchain_pin(package)
    if not re.search(r":(?:v\d|nightly-\d)", toolchain):
        return ""
    found = shutil.which("lake")
    elan = shutil.which("elan")

    def held() -> bool:
        listed = subprocess.run([str(elan), "toolchain", "list"], capture_output=True, text=True, check=False, cwd=package, timeout=10).stdout
        return toolchain in (line.split()[0] for line in listed.splitlines() if line.strip())

    launcher = bool(found and elan and Path(found).samefile(elan))
    if launcher and held():
        return str(Path(str(found)).parent)
    home = Path(os.environ.get("ELAN_HOME") or Path.home() / ".elan")
    programs = home / "toolchains" / toolchain.replace("/", "--").replace(":", "---") / "bin"
    if (programs / "lake").is_file():
        return str(programs)
    if found and not launcher:
        version = subprocess.run([found, "--version"], capture_output=True, text=True, check=False, cwd=package, timeout=5).stdout
        if f"Lean version {toolchain.rpartition(':')[2].removeprefix('v')})" in version:
            return str(Path(found).parent)
    if elan and not launcher and (Path(elan).parent / "lake").exists() and held():
        return str(Path(elan).parent)
    raise Unavailable(f"the pinned Lean toolchain is not installed; install it with: elan toolchain install {toolchain}")


def focused_command(root: Path, source: Path) -> tuple[Path, list[str]]:
    """Resolve Elan offline and ask Lake to refuse imports that need a build."""
    package = package_of(source.relative_to(root).as_posix(), root)
    directory = root / package if package is not None else source.parent
    pinned = pinned_toolchain(directory)
    programs = Path(pinned)
    elan, lean_path = shutil.which("elan"), shutil.which("lean")
    if not pinned and elan and lean_path and Path(lean_path).samefile(elan):
        state = subprocess.check_output([elan, "dump-state", "--no-net"], cwd=directory, text=True, timeout=5)
        toolchains = json.loads(state)["toolchains"]
        active = (toolchains["resolved_active"] or {}).get("cached")
        installed = {item["resolved_name"]: item["path"] for item in toolchains["installed"]}
        if active not in installed:
            raise Unavailable("Elan has no installed toolchain for this file")
        programs = Path(installed[active]) / "bin"
    if source.name == "lakefile.lean":
        lean = str(programs / "lean")
        libraries = subprocess.check_output([lean, "--print-libdir"], cwd=directory, text=True, timeout=5).strip()
        suffix = "dylib" if sys.platform == "darwin" else "so"
        plugin = Path(libraries) / f"libLake_shared.{suffix}"
        return directory, [lean, f"--plugin={plugin}", str(source)]
    if package is None:
        return directory, [str(programs / "lean"), str(source)]
    require_dependencies(root, package)
    if not (directory / "lake-manifest.json").is_file():
        raise Unavailable(f"{directory} has no prepared Lake manifest")
    return directory, [str(programs / "lake"), "--no-build", "--no-cache", "lean", str(source)]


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


def module_name(file: str) -> str:
    """The module of a source file of a Lake package; a part that is no plain identifier is quoted."""
    parts = PurePosixPath(file).with_suffix("").parts
    return ".".join(part if PLAIN_NAME.fullmatch(part) else f"«{part}»" for part in parts)


def declarations_source(files: list[str]) -> str:
    """A Lean file that imports the modules and runs the declaration linters on each of them."""
    modules = [module_name(file) for file in files]
    imports = [f"import {module}" for module in modules]
    commands = [f"#lint- only {' '.join(DECLARATION_LINTERS)} in {module}" for module in modules]
    return "\n".join(["import Batteries.Linter", *imports, *commands]) + "\n"


def read_declarations(status: int, output: str, modules: dict[str, str]) -> list[Finding]:
    """The findings of `#lint` in the given modules, by the path of each module, each one once.

    A report is a comment that names the linter, then `-- <module>` and one
    `#check <declaration> /- <message> -/` for each finding of that module.
    """
    found: list[Finding] = []
    reports = 0
    linter = module = ""
    heading = False
    entry: tuple[str, list[str]] | None = None
    for line in output.splitlines():
        if entry is None and (report := LINTER_REPORT.match(line)):
            reports += 1
            linter, module, heading = report[1], "", not line.rstrip().endswith("-/")
        elif heading:
            heading = not line.rstrip().endswith("-/")
        elif entry is not None:
            entry[1].append(line)
        elif named := LINTED_MODULE.match(line):
            module = named[1].translate(QUOTES)
        elif linter and (start := LINTED_DECLARATION.match(line)):
            entry = (start[1], [start[2]])
        if entry is not None and entry[1][-1].rstrip().endswith("-/"):
            message = "\n".join(entry[1]).rstrip().removesuffix("-/").strip()
            if module in modules:
                found.append(Finding(modules[module], 0, DECLARATION_CODE + linter, f"{entry[0]}: {message}"))
            entry = None
    if status and not reports:
        raise Unavailable(f"the declaration linters did not run (exit {status}):\n{output.strip()}")
    return list(dict.fromkeys(found))


def lint_declarations(files: list[str], tree: Path, package: str, deadline: float) -> Build:
    """Run the linters of Batteries for finished declarations on changed library modules of a package.

    The build prints only the linters that run during elaboration; these run through `#lint`.
    A package that does not lock Batteries has no such linters.
    """
    directory = tree / package
    if not files or not any(entry["name"] == "batteries" for entry in packages_directory(directory)[1]):
        return Build()
    started = time.monotonic()
    modules = {module_name(file).translate(QUOTES): (PurePosixPath(package) / file).as_posix() for file in files}
    with tempfile.TemporaryDirectory(prefix="declarations-") as scratch:
        source = Path(scratch) / "declarations.lean"
        source.write_text(declarations_source(files))
        try:
            status, output = lake(["env", "lean", str(source)], directory, deadline)
        except NoResult:
            return Build(linted=len(files), lint_finished=False, lint_seconds=time.monotonic() - started)
    findings = read_declarations(status, output, modules)
    return Build(findings, queued=sum(map(int, ACQUIRED.findall(output))), linted=len(files), lint_seconds=time.monotonic() - started)


def compile_files(
    paths: list[str], tree: Path, package: str, deadline: float, *, everything: bool = False, declarations: Iterable[str] = (), graph: dict[str, set[str]] | None = None
) -> Build:
    """Build library modules together and elaborate the other files one by one, then lint the declarations of the given modules.

    A module that has an error, or that imports a file with one, has no compiled form to lint;
    `graph` names the importers of each file.
    """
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
    while status and build.finished and re.search(unknown, output, re.MULTILINE):
        named = outside_library(output, modules)
        if not named:

            def belongs(file: str) -> bool:
                return not re.search(unknown, attempt(["build", "--no-ansi", "--no-build", f"{file}:deps"])[1], re.MULTILINE)

            single += [file for file in modules if not belongs(file)]
            modules = [file for file in modules if file not in single]
            status, output = attempt(["build", "--no-ansi", *modules]) if modules and build.finished else (0, "")
            break
        single += named
        modules = [file for file in modules if file not in named]
        status, output = attempt(["build", "--no-ansi", *modules]) if modules else (0, "")
    judge(status, output)
    if everything and build.finished:
        judge(*attempt(["build", "--no-ansi"]))
    for file in single:
        if build.finished:
            judge(*attempt(["lean", file]))
    if build.finished:
        broken = [item.path for item in build.findings if item.code == "error"]
        uncompiled = {*broken, *importing(broken, graph or {}, True, tree).checked}
        changed = {PurePosixPath(path).relative_to(package).as_posix() for path in declarations if path not in uncompiled}
        lint = lint_declarations([file for file in modules if file in changed], tree, package, deadline)
        build.findings.extend(lint.findings)
        build.queued += lint.queued
        build.linted, build.lint_finished, build.lint_seconds = lint.linted, lint.lint_finished, lint.lint_seconds
    build.findings = list(dict.fromkeys(build.findings))
    return build


def outside_library(output: str, files: list[str]) -> list[str]:
    """The files of a build call that Lake's first message about an unknown argument names.

    Lake stops at the first argument that is no target of the package, so each message
    names one file, or every file of one directory below the package.
    """
    if match := re.search(r"^error: unknown target `([^`]+)`", output, re.MULTILINE):
        return [file for file in files if file == match[1]]
    if match := re.search(r"^error: unknown package `([^`]+)`", output, re.MULTILINE):
        return [file for file in files if len(PurePosixPath(file).parts) == 2 and PurePosixPath(file).parts[0] == match[1]]
    if match := re.search(r"^error: unknown module source path `([^`]+)`", output, re.MULTILINE):
        return [file for file in files if file == match[1]]
    return []


@contextmanager
def snapshot(root: Path, version: str) -> Iterator[Path]:
    """The files of one version with links to the build outputs of the worktree.

    Lake replaces every output that it rebuilds except traces and setup files, which it
    rewrites in place, so the snapshot has its own copies of those. The files that a sparse
    worktree leaves out stay out of the snapshot too, because their place on the disk is
    what the owner of the worktree saved.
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
        skipped = {line[2:] for line in names(git(root, "ls-files", "-t", "-z")) if line.startswith("S ")}
        wanted = [path for path in names(git(root, "ls-files", "-z", index=index)) if path not in skipped]
        git(root, "checkout-index", "-z", "--stdin", f"--prefix={tree}/", index=index, stdin="".join(f"{path}\0" for path in wanted))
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


def compare(findings: list[Finding], root: Path, version: str, base: str | None, changed: dict[str, str | None], deadline: float) -> tuple[list[Finding], str]:
    """The introduced findings, or all of them with the reason why the base gave no comparison."""
    new = {path for path, old in changed.items() if old is None}
    candidates = [item for item in findings if item.path not in new]
    if not candidates:
        return findings, ""
    if base is None:
        return findings, "there is no base commit"
    if any(PurePosixPath(path).name in CONFIGURATION and not excluded(path) for path in changed):
        return findings, "the change edits the Lake configuration"
    renamed = {path: old for path, old in changed.items() if old}
    known = []
    stale: dict[str, set[str]] = {}
    graph = import_graph(root, base)
    try:
        with snapshot(root, base) as tree:
            grouped: dict[str, list[str]] = {}
            for path in dict.fromkeys(renamed.get(item.path, item.path) for item in candidates):
                if (tree / path).is_file() and (package := package_of(path, tree)) is not None:
                    grouped.setdefault(package, []).append(path)
            linted = {renamed.get(item.path, item.path) for item in candidates if item.code.startswith(DECLARATION_CODE)}
            for package, paths in grouped.items():
                build = compile_files(paths, tree, package, deadline, declarations=linted.intersection(paths), graph=graph)
                if not (build.finished and build.lint_finished):
                    return findings, "the time budget ended before the base was built"
                known.extend(build.findings)
            broken = sorted({item.path for item in known if item.code == "error"})
            if broken:
                users = importing(broken, import_graph(root, base), True, tree).checked
                stale = {path: set((tree / path).read_text(errors="replace").splitlines()) for path in [*broken, *users] if (tree / path).is_file()}
    except Unavailable as failure:
        return findings, f"the base did not build: {failure}"
    fresh = introduced(findings, known, renamed)
    older = [item for item in fresh if repeats_base(item, root, version, stale.get(renamed.get(item.path, item.path)))]
    hidden = [item for item in fresh if item.code == "error" and item.path in stale and item.path not in changed]
    for items, what in ((older, "warning(s) on unchanged lines of"), (hidden, "error(s) in unchanged")):
        if items:
            print(f"Not counted: {len(items)} {what} files that did not compile at the base: {' '.join(sorted({item.path for item in items}))}")
    return [item for item in fresh if item not in older and item not in hidden], ""


def repeats_base(item: Finding, root: Path, version: str, old: set[str] | None) -> bool:
    """Whether a warning stands on a line that the base has too, in a file that did not compile there.

    Lean gives no warnings for a file behind an error, so the comparison alone would charge
    the change that repairs the error with every older warning of the files behind it.
    """
    if old is None or item.code in ("error", "sorry") or not item.line:
        return False
    lines = git(root, "show", f"{'' if version == 'index' else version}:{item.path}").splitlines()
    return lines[item.line - 1] in old


def examine(
    root: Path, tree: Path, version: str, base: str | None, changed: dict[str, str | None], removed: list[str], deadline: float, *, transitive: bool
) -> tuple[list[Finding], str, int]:
    """Compile the changed Lean files and their importers; return the findings, why they were not compared, and the steps without a result."""
    sources = [path for path in changed if path.endswith(".lean") and PurePosixPath(path).name != "lakefile.lean" and not excluded(path)]
    graph = import_graph(root, version)
    users = importing([*sources, *(path for path in removed if path.endswith(".lean"))], graph, transitive, tree)
    for reason, paths in sorted(users.left_out.items()):
        print(f"Not checked ({reason}): {' '.join(sorted(paths))}")
    for directory, count in sorted(users.excluded.items()):
        print(f"Not checked (excluded directory {directory}): {count} importing file(s)")
    settings = [path for path in changed if PurePosixPath(path).name in CONFIGURATION and not excluded(path)]
    settings += [path for path in removed if PurePosixPath(path).name in CONFIGURATION and not excluded(path) and has_lean(root, version, path)]
    configured = {package_of(path, tree) for path in settings}
    grouped: dict[str, list[str]] = {package: [] for package in configured if package is not None}
    for path in [*sources, *users.checked]:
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
        edits = [path for path in paths if path in changed]
        build = compile_files(paths, tree, package, deadline, everything=package in configured, declarations=edits, graph=graph)
        findings.extend(build.findings)
        targets = " and the default targets" if package in configured else ""
        scope = f"{len(edits)} changed and {len(paths) - len(edits)} importing file(s){targets}"
        if build.finished:
            queued = f", of which {build.queued} s waiting for another heavy gate" if build.queued else ""
            print(f"Lean: Lake compiled {scope} in {time.monotonic() - started - build.lint_seconds:.1f} s{queued}")
            if not build.lint_finished:
                unfinished += 1
                print(f"No result: Lean: the time budget ended before the declaration linters finished on {build.linted} changed module(s) {ended(started)}")
            elif build.linted:
                print(f"Lean: declaration linters on {build.linted} changed module(s) in {build.lint_seconds:.1f} s")
        elif build.waited:
            unfinished += 1
            print(f"No result: Lean: another heavy gate held the machine for the whole time budget; {scope} not compiled {ended(started)}")
        else:
            unfinished += 1
            kept = "; compiled modules are kept for the next run" if tree == root else ""
            print(f"No result: Lean: the time budget ended before Lake compiled {scope}{kept} {ended(started)}")
    if not findings:
        return [], "", unfinished
    return *compare(findings, root, version, base, changed, deadline), unfinished


def has_lean(root: Path, version: str, removed: str) -> bool:
    """Whether the candidate still has a Lean file below the directory of a removed configuration file."""
    directory = PurePosixPath(removed).parent.as_posix()
    listed = ["ls-files", "-z"] if version == "index" else ["ls-tree", "-r", "-z", "--name-only", version]
    return any(path.endswith(".lean") for path in names(git(root, *listed, "--", "." if directory == "." else directory)))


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
