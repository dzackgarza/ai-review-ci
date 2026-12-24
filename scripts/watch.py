#!/usr/bin/env python3
"""Compare the guarded repositories with the pins of this repository.

`callers` compares the workflow files and the other pinned files at `main`, `rulesets` the rulesets that
GitHub reports, and `suites` the `suite-*` tags of cas-dsl; `history` runs the role check of the `ai`
repository and the append-only check on the commits since the pins; `all` runs the four in this order.
A finding is a line on standard output and makes the exit status 1. Without `--dry-run`, a new suite tag
that passes its checks is pinned by a commit here, and each finding that no open issue with the label
`suite-guard` has as its title opens one. A command that fails, a pin that cannot be read and a missing
program are errors of the watch itself: one line on standard error and exit status 2, never zero findings.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple, NoReturn

DESCRIPTION = "Compare the workflow files, rulesets, suite tags and commit roles of the guarded repositories with the pins in pins/."
OWNER = "dzackgarza"
REPOSITORIES = ("cas-dsl", "lean-categories", "lean-cas-dsl-leaf-contracts", "lean-cas-dsl-leaves")
SUITE_REPOSITORY = "cas-dsl"
SUITE_FILES = ("--sealed", "tests/sealed.sha256", "--expected", "tests/expected.tsv", "--green", "tests/green.txt")
ROLE_REPOSITORY = "ai"
ROLE_CHECK = "spec-kit/workflows/check_role_diff.py"
ROLE_FINDING = re.compile(r"[0-9a-f]{7,64} (role \S+ may not change .+|completes tasks of two roles: .+|changes the role of .+)")
ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / "pins"
APPEND_ONLY = ROOT / "scripts" / "append_only.py"
WORKFLOWS = ".github/workflows/"
SUITES_HEADER = ["tag", "commit", "tree"]
ISSUE_LABEL = "suite-guard"
TITLE_LENGTH = 256


class Finding(NamedTuple):
    """One deviation from the pins; the details are the lines of the program that found it."""

    title: str
    details: tuple[str, ...] = ()


def stop(message: str) -> NoReturn:
    """End the watch without a result."""
    print(f"watch: {message}", file=sys.stderr)
    sys.exit(2)


def run(command: list[str], accepted: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[bytes]:
    """Run a command; a status that the caller does not accept ends the watch."""
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode not in accepted:
        stop(f"`{' '.join(command)}` ended with status {result.returncode}: {result.stderr.decode().strip()}")
    return result


def git(directory: Path, *arguments: str) -> str:
    return run(["git", "-C", str(directory), *arguments]).stdout.decode()


def gh(*arguments: str) -> str:
    return run(["gh", "api", *arguments]).stdout.decode()


def table(name: str, columns: int) -> list[list[str]]:
    """The rows of a tab-separated pin file."""
    rows = [line.split("\t") for line in (PINS / name).read_text().splitlines()]
    for row in rows:
        if len(row) != columns:
            stop(f"pins/{name} has a row that does not have {columns} columns: {row}")
    return rows


def watched(name: str, repository: str) -> str:
    if repository not in REPOSITORIES:
        stop(f"pins/{name} names {repository}, which is not one of {', '.join(REPOSITORIES)}")
    return repository


def unique(findings: list[Finding]) -> list[Finding]:
    """The findings in their order, each title once."""
    first: dict[str, Finding] = {}
    for finding in findings:
        first.setdefault(finding.title, finding)
    return list(first.values())


class Checkouts:
    """The checkouts given on the command line, and a clone with all tags of each other repository that a check reads."""

    def __init__(self, given: dict[str, Path], clones: Path) -> None:
        self.directories = dict(given)
        self.clones = clones

    def directory(self, name: str) -> Path:
        if name not in self.directories:
            run(["git", "clone", "--quiet", f"https://github.com/{OWNER}/{name}.git", str(self.clones / name)])
            self.directories[name] = self.clones / name
        return self.directories[name]


def commit(directory: Path, reference: str) -> str:
    return git(directory, "rev-parse", "--verify", f"{reference}^{{commit}}").strip()


def main_commit(directory: Path) -> str:
    return commit(directory, "refs/heads/main")


def digest(directory: Path, revision: str, path: str) -> str | None:
    """The SHA-256 of a file at a revision; a revision without the file has none."""
    if not git(directory, "ls-tree", revision, "--", path):
        return None
    return hashlib.sha256(run(["git", "-C", str(directory), "cat-file", "blob", f"{revision}:{path}"]).stdout).hexdigest()


def callers(checkouts: Checkouts) -> tuple[str, list[Finding]]:
    """Every workflow file and every other pinned file at `main` against pins/workflows.tsv."""
    pinned = {(watched("workflows.tsv", repository), path): pin for repository, path, pin in table("workflows.tsv", 3)}
    findings = []
    for repository in REPOSITORIES:
        directory = checkouts.directory(repository)
        revision = main_commit(directory)
        present = {path for path in git(directory, "ls-tree", "-r", "-z", "--name-only", revision, "--", WORKFLOWS).split("\0") if path}
        for path in sorted(present | {path for name, path in pinned if name == repository}):
            kind = "workflow" if path.startswith(WORKFLOWS) else "pinned file"
            live = digest(directory, revision, path)
            if (repository, path) not in pinned:
                findings.append(Finding(f"workflow not pinned: {repository}/{path}"))
            elif live is None:
                findings.append(Finding(f"{kind} missing: {repository}/{path}"))
            elif live != pinned[(repository, path)]:
                findings.append(Finding(f"{kind} changed: {repository}/{path}"))
    return f"{len(REPOSITORIES)} repositories", findings


def compared(ruleset: dict) -> list:
    """What the watch compares of a ruleset; GitHub promises no order of the rules."""
    rules = sorted(json.dumps(rule, sort_keys=True) for rule in ruleset.get("rules") or [])
    return [ruleset.get("target"), ruleset.get("enforcement"), ruleset.get("conditions"), rules]


def rulesets() -> tuple[str, list[Finding]]:
    """The rulesets that GitHub reports for each repository against pins/rulesets.json."""
    pinned = json.loads((PINS / "rulesets.json").read_text())
    live = {}
    for repository in REPOSITORIES:
        listing = f"repos/{OWNER}/{repository}/rulesets"
        for identifier in gh("--paginate", listing, "--jq", ".[].id").split():
            ruleset = json.loads(gh(f"{listing}/{identifier}"))
            live[(repository, ruleset["name"])] = compared(ruleset)
    findings = []
    for pin in pinned:
        key = (watched("rulesets.json", pin["repository"]), pin["name"])
        if key not in live:
            findings.append(Finding(f"ruleset missing: {key[0]} {key[1]}"))
        elif live[key] != compared(pin):
            findings.append(Finding(f"ruleset changed: {key[0]} {key[1]}"))
    return f"{len(REPOSITORIES)} repositories", findings


def suite_tags(directory: Path) -> dict[str, str]:
    """The commit of each `suite-*` tag, in version order."""
    tags = git(directory, "tag", "--list", "suite-*", "--sort=version:refname").split()
    return {tag: commit(directory, f"refs/tags/{tag}") for tag in tags}


def append_only(directory: Path, base: str, head: str) -> tuple[str, ...]:
    """The findings of the append-only check between two commits of the suite repository."""
    result = run([sys.executable, str(APPEND_ONLY), base, head, "-C", str(directory), *SUITE_FILES], accepted=(0, 1))
    messages = tuple(result.stdout.decode().splitlines()) if result.returncode == 1 else ()
    if result.returncode == 1 and not messages:
        stop(f"the append-only check from {base} to {head} ended with status 1 and no finding: {result.stderr.decode().strip()}")
    return messages


def pin_suite(tag: str, revision: str, tree: str) -> None:
    """Record a new suite tag in pins/suites.tsv by a commit of this repository."""
    with (PINS / "suites.tsv").open("a") as pins:
        pins.write(f"{tag}\t{revision}\t{tree}\n")
    git(ROOT, "commit", "--quiet", "-m", f"Pin {tag} [skip ci]", "--", "pins/suites.tsv")


def announce_suite(tag: str, revision: str, tree: str) -> None:
    """Name a new suite tag that a run without `--dry-run` would pin at this commit and tree."""
    print(f"new suite tag: {tag}")


def suites(checkouts: Checkouts, record: Callable[[str, str, str], None]) -> tuple[str, list[Finding]]:
    """Each `suite-*` tag against pins/suites.tsv; a tag without a pin is recorded when it is on `main` and no smaller than its neighbours."""
    rows = table("suites.tsv", 3)
    if rows[:1] != [SUITES_HEADER]:
        stop(f"pins/suites.tsv does not begin with the header {SUITES_HEADER}")
    pinned = {tag: (revision, tree) for tag, revision, tree in rows[1:]}
    directory = checkouts.directory(SUITE_REPOSITORY)
    tags = suite_tags(directory)
    neighbours = list(zip(tags, list(tags)[1:], strict=False))
    state = {tag: (revision, git(directory, "ls-tree", "-d", "--object-only", revision, "--", "tests").strip()) for tag, revision in tags.items()}
    findings = []
    for tag, pin in pinned.items():
        if tag not in state:
            findings.append(Finding(f"suite tag missing: {tag}"))
        elif state[tag] != pin:
            findings.append(Finding(f"suite tag moved: {tag}"))
    for tag in tags:
        if tag in pinned:
            continue
        failures = []
        if run(["git", "-C", str(directory), "merge-base", "--is-ancestor", tags[tag], main_commit(directory)], accepted=(0, 1)).returncode == 1:
            failures.append(Finding(f"suite tag not on main: {tag}"))
        for base, head in (pair for pair in neighbours if tag in pair):
            messages = append_only(directory, tags[base], tags[head])
            if messages:
                failures.append(Finding(f"suite tag smaller than {base}: {head}", messages))
        if failures:
            findings.extend(failures)
        else:
            record(tag, *state[tag])
    return f"{len(state.keys() | pinned.keys())} tags", unique(findings)


def history(checkouts: Checkouts) -> tuple[str, list[Finding]]:
    """The role check on the commits since each pin of pins/history.tsv, and the append-only check from each suite tag to `main`."""
    rows = table("history.tsv", 2)
    program = checkouts.directory(ROLE_REPOSITORY) / ROLE_CHECK
    if not program.is_file():
        stop(f"no role check: {program} does not exist")
    findings = []
    for repository, start in rows:
        directory = checkouts.directory(watched("history.tsv", repository))
        commits = f"{start}..{main_commit(directory)}"
        result = run([sys.executable, str(program), "--range", commits, "--repository", repository, "-C", str(directory)], accepted=(0, 1))
        messages = result.stderr.decode().splitlines() if result.returncode == 1 else []
        if result.returncode == 1 and not (messages and all(ROLE_FINDING.fullmatch(message) for message in messages)):
            stop(f"the role check of {repository} on {commits} ended with status 1 and a line that is not one of its findings: {messages}")
        findings.extend(Finding(message) for message in messages)
    directory = checkouts.directory(SUITE_REPOSITORY)
    for revision in suite_tags(directory).values():
        findings.extend(Finding(message) for message in append_only(directory, revision, main_commit(directory)))
    return f"{len(rows)} repositories", unique(findings)


def environment(name: str) -> str:
    if not os.environ.get(name):
        stop(f"a finding is reported from a workflow run, which sets {name}; run the watch with --dry-run elsewhere")
    return os.environ[name]


def report(findings: list[Finding]) -> None:
    """Open one issue for each finding that no open issue with the label has as its title."""
    repository = environment("GITHUB_REPOSITORY")
    address = f"{environment('GITHUB_SERVER_URL')}/{repository}/actions/runs/{environment('GITHUB_RUN_ID')}"
    listing = f"repos/{repository}/issues?state=open&labels={ISSUE_LABEL}&per_page=100"
    titles = {" ".join(title.split()) for title in gh("--paginate", listing, "--jq", '.[] | select(has("pull_request") | not) | .title').splitlines()}
    for finding in findings:
        title = " ".join(finding.title.split())[:TITLE_LENGTH]
        if title not in titles:
            body = "\n".join([finding.title, *finding.details, "", address])
            gh("--method", "POST", f"repos/{repository}/issues", "--silent", "-f", f"title={title}", "-f", f"body={body}", "-f", f"labels[]={ISSUE_LABEL}")
            titles.add(title)


def main() -> int:
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("subcommand", choices=("callers", "rulesets", "suites", "history", "all"), help="the check to run; `all` runs the four in this order")
    parser.add_argument("--dry-run", action="store_true", help="print the findings and new suite tags only: no pin, no commit, no issue")
    parser.add_argument("--checkout", action="append", default=[], metavar="NAME=DIR", help="read the repository NAME from the checkout DIR instead of a clone from GitHub")
    arguments = parser.parse_args()
    given = {}
    for item in arguments.checkout:
        name, separator, directory = item.partition("=")
        if not (name and separator and directory):
            parser.error(f"--checkout takes NAME=DIR, not {item}")
        given[name] = Path(directory)
    found = []
    with tempfile.TemporaryDirectory() as clones:
        checkouts = Checkouts(given, Path(clones))
        checks: dict[str, Callable[[], tuple[str, list[Finding]]]] = {
            "callers": lambda: callers(checkouts),
            "rulesets": rulesets,
            "suites": lambda: suites(checkouts, announce_suite if arguments.dry_run else pin_suite),
            "history": lambda: history(checkouts),
        }
        for name in checks if arguments.subcommand == "all" else [arguments.subcommand]:
            checked, findings = checks[name]()
            for finding in findings:
                print("\n".join([finding.title, *finding.details]))
            print(f"{name}: {checked}, {len(findings)} findings")
            found.extend(findings)
    if found and not arguments.dry_run:
        report(found)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
