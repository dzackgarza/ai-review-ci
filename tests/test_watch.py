"""The watch reports each deviation of fixture checkouts and of fixed ruleset answers from its pins, pins a sound new suite tag and opens one issue for a finding."""

import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPOSITORIES = ("cas-dsl", "lean-categories", "lean-cas-dsl-leaf-contracts", "lean-cas-dsl-leaves")
API = "/api/v3/repos/dzackgarza/"
CI = ".github/workflows/ci.yml"
GUARD = ".github/workflows/suite-guard.yml"
ACCEPT = "scripts/accept.py"
SEALED, EXPECTED, GREEN = "tests/sealed.sha256", "tests/expected.tsv", "tests/green.txt"
ROW_B = "tests/b.cas\tfalse\t-\t-"
RUN = "https://github.com/dzackgarza/ai-review-ci/actions/runs/7"
UNCHANGED = "callers: 4 repositories, 0 findings\nrulesets: 4 repositories, 0 findings\nsuites: 1 tags, 0 findings\nhistory: 4 repositories, 0 findings\n"
INCLUDED = {
    "protect-main": ["refs/heads/main", "refs/heads/probe-ruleset"],
    "protect-suite-and-core-tags": ["refs/tags/suite-*", "refs/tags/core-*", "refs/tags/v*", "refs/tags/probe-ruleset"],
}
RULES = {"protect-main": ["non_fast_forward", "deletion"], "protect-suite-and-core-tags": ["update", "deletion"]}
PINNED_FIELDS = ("name", "target", "enforcement", "conditions", "rules")
LISTED_FIELDS = ("id", "name", "target", "source_type", "source", "enforcement", "node_id", "_links", "created_at", "updated_at")
ROLES = """\
owner = "dzackgarza"

[catalogue]
repository = "lean-categories"
path = "specs/012-category-interfaces/items"

# Role of a commit that completes no task, and of a task without a record.
[default_role]
cas-dsl = "integration"
lean-categories = "formalization"
lean-cas-dsl-leaf-contracts = "contract"
lean-cas-dsl-leaves = "leaf"

[roles.formalization]
key = "lean-categories-formalization"
checkouts = { lean-categories = ["/*"] }
[roles.formalization.write.lean-categories]
allow = ["**"]
deny = []

[roles.contract]
key = "lean-cas-dsl-leaf-contracts-contract"
checkouts = { lean-cas-dsl-leaf-contracts = ["/*"] }
[roles.contract.write.lean-cas-dsl-leaf-contracts]
allow = ["**"]
deny = []

[roles.leaf]
key = "lean-cas-dsl-leaves-leaf"
checkouts = { lean-cas-dsl-leaves = ["/*"], lean-cas-dsl-leaf-contracts = ["/api/", "/docs/claims.md", "/python/", "/tests/scenarios/", "/README.md"] }
[roles.leaf.write.lean-cas-dsl-leaves]
allow = ["**"]
deny = []

[roles.test]
key = "cas-dsl-test"
checkouts = { cas-dsl = ["/*", "!/CasElaborator/", "!/CasElaborator.lean"] }
[roles.test.write.cas-dsl]
allow = ["tests/**", "scripts/suite_generate.py", "scripts/SuiteValues.lean", "scripts/check_corpus.py", "scripts/run_corpus.py", "scripts/compare_audit.py", "justfile"]
deny = []

[roles.core]
key = "cas-dsl-core"
checkouts = { cas-dsl = ["/*", "!/tests/"] }
suite_rows = true
[roles.core.write.cas-dsl]
allow = ["CasElaborator.lean", "CasElaborator/**", "lakefile.lean", "lake-manifest.json", "lean-toolchain", "leaves.pin", "justfile"]
deny = []

[roles.integration]
key = ""
checkouts = { cas-dsl = ["/*"], lean-categories = ["/*"], lean-cas-dsl-leaf-contracts = ["/*"], lean-cas-dsl-leaves = ["/*"], ai = ["/*"], ai-review-ci = ["/*"] }
[roles.integration.write.cas-dsl]
allow = ["**"]
deny = ["CasElaborator.lean", "CasElaborator/**", "tests/**"]
except = ["tests/green.txt"]
[roles.integration.write.lean-categories]
allow = ["**"]
deny = ["LeanCategories/**"]
[roles.integration.write.lean-cas-dsl-leaf-contracts]
allow = ["**"]
deny = ["CasContract/**"]
[roles.integration.write.lean-cas-dsl-leaves]
allow = ["**"]
deny = ["backends/**"]
[roles.integration.write.ai]
allow = ["**"]
deny = []
[roles.integration.write.ai-review-ci]
allow = ["**"]
deny = []
"""
ROLE_CHECK = '''\
#!/usr/bin/env python3
"""Stand-in for check_role_diff.py of the ai repository: the default role of the repository judges every path of every commit of the range."""

import argparse
import subprocess
import sys
import tomllib
from pathlib import Path


def git(directory, *arguments):
    return subprocess.run(["git", "-C", directory, *arguments], check=True, capture_output=True, text=True).stdout


def matches(path, patterns):
    return any(pattern == "**" or path == pattern or (pattern.endswith("/**") and path.startswith(pattern[:-2])) for pattern in patterns)


parser = argparse.ArgumentParser()
parser.add_argument("--range", required=True)
parser.add_argument("--repository", required=True)
parser.add_argument("-C", dest="directory", required=True)
arguments = parser.parse_args()
table = tomllib.loads(Path(__file__).with_name("roles.toml").read_text())
if arguments.repository not in table["default_role"]:
    print(f"role check: {arguments.repository} has no roles")
    sys.exit(0)
role = table["default_role"][arguments.repository]
write = table["roles"][role]["write"][arguments.repository]
commits = git(arguments.directory, "rev-list", "--reverse", "--no-merges", arguments.range).split()
refused = False
for commit in commits:
    for path in git(arguments.directory, "diff-tree", "--no-commit-id", "--name-only", "-r", commit).splitlines():
        if matches(path, write.get("except", [])) or (matches(path, write["allow"]) and not matches(path, write["deny"])):
            continue
        print(f"{commit} role {role} may not change {path}", file=sys.stderr)
        refused = True
if refused:
    sys.exit(1)
print(f"role check: {len(commits)} commits ok")
'''


def git(repository: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), "-c", "core.hooksPath=/dev/null", "-c", "user.name=watch", "-c", "user.email=watch@localhost", *arguments],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def write(repository: Path, path: str, text: str) -> None:
    (repository / path).parent.mkdir(parents=True, exist_ok=True)
    (repository / path).write_text(text)


def commit(repository: Path, message: str) -> str:
    git(repository, "add", "-A")
    git(repository, "commit", "-qm", message)
    return git(repository, "rev-parse", "HEAD")


def sha256(repository: Path, path: str) -> str:
    return hashlib.sha256((repository / path).read_bytes()).hexdigest()


def seal(repository: Path, *paths: str) -> None:
    write(repository, SEALED, subprocess.run(["sha256sum", *paths], cwd=repository, check=True, capture_output=True, text=True).stdout)


def replace(repository: Path, path: str, old: str, new: str) -> None:
    text = (repository / path).read_text()
    assert old in text
    (repository / path).write_text(text.replace(old, new))


def ruleset(identifier: int, repository: str, name: str) -> dict:
    """A ruleset in the form of the schema `repository-ruleset` of GitHub's REST description, as protect.toml of the ai repository records it."""
    return {
        "id": identifier,
        "name": name,
        "target": "branch" if name == "protect-main" else "tag",
        "source_type": "Repository",
        "source": f"dzackgarza/{repository}",
        "enforcement": "active",
        "bypass_actors": [],
        "current_user_can_bypass": "never",
        "node_id": f"RRS_fixture{identifier}",
        "_links": {
            "self": {"href": f"https://api.github.com/repos/dzackgarza/{repository}/rulesets/{identifier}"},
            "html": {"href": f"https://github.com/dzackgarza/{repository}/rules/{identifier}"},
        },
        "conditions": {"ref_name": {"include": INCLUDED[name], "exclude": []}},
        "rules": [{"type": rule} for rule in RULES[name]],
        "created_at": "2026-12-24T08:00:00.000Z",
        "updated_at": "2026-12-24T08:00:00.000Z",
    }


def issue(number: int, title: str, body: str, labels: list[str]) -> dict:
    """An open issue in the form of the schema `issue` of GitHub's REST description."""
    address = f"https://api.github.com/repos/dzackgarza/ai-review-ci/issues/{number}"
    return {
        "id": 4000 + number,
        "node_id": f"I_fixture{number}",
        "url": address,
        "repository_url": "https://api.github.com/repos/dzackgarza/ai-review-ci",
        "labels_url": f"{address}/labels{{/name}}",
        "comments_url": f"{address}/comments",
        "events_url": f"{address}/events",
        "html_url": f"https://github.com/dzackgarza/ai-review-ci/issues/{number}",
        "number": number,
        "state": "open",
        "title": title,
        "body": body,
        "user": None,
        "labels": [
            {
                "id": 5000 + position,
                "node_id": f"LA_fixture{position}",
                "url": f"https://api.github.com/repos/dzackgarza/ai-review-ci/labels/{label}",
                "name": label,
                "description": None,
                "color": "b60205",
                "default": False,
            }
            for position, label in enumerate(labels)
        ],
        "assignee": None,
        "milestone": None,
        "locked": False,
        "comments": 0,
        "closed_at": None,
        "created_at": "2026-12-24T08:17:00Z",
        "updated_at": "2026-12-24T08:17:00Z",
        "author_association": "NONE",
    }


@dataclass
class Hub:
    """The fixed data of the local GitHub host: the rulesets of each repository and the open issues of ai-review-ci."""

    rulesets: dict[str, list[dict]] = field(default_factory=dict)
    issues: list[dict] = field(default_factory=list)
    environment: dict[str, str] = field(default_factory=dict)

    def reset(self) -> None:
        names = [(repository, name) for repository in REPOSITORIES for name in RULES]
        self.rulesets = {repository: [] for repository in REPOSITORIES}
        for identifier, (repository, name) in enumerate(names, start=101):
            self.rulesets[repository].append(ruleset(identifier, repository, name))
        self.issues = []


class GitHub(BaseHTTPRequestHandler):
    """GitHub's REST operations repos/get-repo-rulesets, repos/get-repo-ruleset, issues/list-for-repo and issues/create, answered from the hub."""

    hub: Hub

    def log_message(self, format: str, *args: object) -> None:
        return

    def answer(self, status: int, payload: object) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def not_found(self) -> None:
        self.answer(404, {"message": "Not Found", "documentation_url": "https://docs.github.com/rest", "status": "404"})

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        match url.path.removeprefix(API).split("/"):
            case [repository, "rulesets"] if repository in self.hub.rulesets:
                self.answer(200, [{key: listed[key] for key in LISTED_FIELDS} for listed in self.hub.rulesets[repository]])
            case [repository, "rulesets", identifier] if identifier in [str(found["id"]) for found in self.hub.rulesets.get(repository, [])]:
                self.answer(200, next(found for found in self.hub.rulesets[repository] if str(found["id"]) == identifier))
            case ["ai-review-ci", "issues"] if query.get("state", ["open"]) == ["open"]:
                wanted = set(",".join(query.get("labels", [])).split(",")) - {""}
                self.answer(200, [found for found in self.hub.issues if wanted <= {label["name"] for label in found["labels"]}])
            case _:
                self.not_found()

    def do_POST(self) -> None:
        if urlsplit(self.path).path != API + "ai-review-ci/issues":
            self.not_found()
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        created = issue(len(self.hub.issues) + 1, request["title"], request["body"], request["labels"])
        self.hub.issues.append(created)
        self.answer(201, created)


@pytest.fixture(scope="module")
def host(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Hub]:
    """A local GitHub host with fixed data, over TLS as gh requires, and the environment that points gh and the watch at it."""
    directory = tmp_path_factory.mktemp("host")
    key, certificate = directory / "key.pem", directory / "cert.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
         "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", str(key), "-out", str(certificate)],
        check=True, capture_output=True,
    )
    hub = Hub()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server = ThreadingHTTPServer(("127.0.0.1", 0), type("FixedGitHub", (GitHub,), {"hub": hub}))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    hub.environment = {
        **os.environ,
        "GH_HOST": f"localhost:{server.server_port}",
        "GH_ENTERPRISE_TOKEN": "fixture",
        "SSL_CERT_FILE": str(certificate),
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "dzackgarza/ai-review-ci",
        "GITHUB_RUN_ID": "7",
    }
    yield hub
    server.shutdown()
    server.server_close()
    thread.join()


def role_check(checkout: Path) -> None:
    """The role check of the ai repository as origin/main of ~/ai has it; while it has none, a stand-in that follows the recorded interface."""
    source = Path.home() / "ai"
    programs = [":(glob)spec-kit/workflows/*.py", ":(glob)spec-kit/workflows/*.toml"]
    if subprocess.run(["git", "-C", str(source), "cat-file", "-e", "origin/main:spec-kit/workflows/check_role_diff.py"], capture_output=True).returncode == 0:
        archive = subprocess.run(["git", "-C", str(source), "archive", "origin/main", *programs], check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", str(checkout)], input=archive, check=True)
    else:
        write(checkout, "spec-kit/workflows/check_role_diff.py", ROLE_CHECK)
        write(checkout, "spec-kit/workflows/roles.toml", ROLES)


@dataclass
class World:
    """A copy of the watch with pins of four fixture checkouts as they are, the role check, and the local GitHub host."""

    infra: Path
    checkouts: dict[str, Path]
    hub: Hub

    def watch(self, *arguments: str) -> tuple[int, str, str]:
        given = [argument for name, directory in self.checkouts.items() for argument in ("--checkout", f"{name}={directory}")]
        result = subprocess.run([sys.executable, str(self.infra / "scripts" / "watch.py"), *arguments, *given], capture_output=True, text=True, env=self.hub.environment)
        return result.returncode, result.stdout, result.stderr

    def pins(self) -> tuple[str, str, str]:
        return git(self.infra, "rev-parse", "HEAD"), git(self.infra, "status", "--porcelain"), (self.infra / "pins" / "suites.tsv").read_text()


@pytest.fixture(scope="module")
def unchanged(tmp_path_factory: pytest.TempPathFactory, host: Hub) -> Path:
    """A directory with the four fixture checkouts, the role check, and a repository that holds the watch and pins of all of it."""
    directory = tmp_path_factory.mktemp("unchanged")
    host.reset()
    checkouts = {name: directory / name for name in (*REPOSITORIES, "ai")}
    for name, checkout in checkouts.items():
        git(directory, "init", "-q", "-b", "main", name)
        write(checkout, "README.md", f"# {name}\n")
    for name in REPOSITORIES:
        write(checkouts[name], CI, "name: CI\non: push\njobs: {}\n")
    suite = checkouts["cas-dsl"]
    write(suite, GUARD, "name: Suite guard\non: push\njobs: {}\n")
    write(suite, ACCEPT, "print('accepted')\n")
    write(suite, "tests/a.cas", "1 + 1 = 2\n")
    write(suite, "tests/b.cas", "2 + 2 = 5\n")
    seal(suite, "tests/a.cas", "tests/b.cas")
    write(suite, EXPECTED, f"# FILE\tOUTCOME\tLEAVES\tAFTER\ntests/a.cas\tpass\t-\t-\n{ROW_B}\n")
    write(suite, GREEN, "# FILE\tLEAVES\tAFTER\ntests/a.cas\t-\t-\n")
    role_check(checkouts["ai"])
    starts = {name: commit(checkout, "start") for name, checkout in checkouts.items()}
    git(suite, "tag", "suite-1")

    infra = directory / "ai-review-ci"
    git(directory, "init", "-q", "-b", "main", infra.name)
    for setting in ("core.hooksPath=/dev/null", "user.name=watch", "user.email=watch@localhost"):
        git(infra, "config", *setting.split("="))
    (infra / "scripts").mkdir()
    for program in ("watch.py", "append_only.py"):
        shutil.copy(ROOT / "scripts" / program, infra / "scripts" / program)
    pinned = [(name, path) for name in REPOSITORIES for path in ((CI, GUARD, ACCEPT) if name == "cas-dsl" else (CI,))]
    exported = [{"repository": name, **{key: live[key] for key in PINNED_FIELDS}} for name in REPOSITORIES for live in host.rulesets[name]]
    write(infra, "pins/workflows.tsv", "".join(f"{name}\t{path}\t{sha256(checkouts[name], path)}\n" for name, path in pinned))
    write(infra, "pins/rulesets.json", json.dumps(sorted(exported, key=lambda pin: (pin["repository"], pin["name"])), indent=2, sort_keys=True) + "\n")
    write(infra, "pins/suites.tsv", f"tag\tcommit\ttree\nsuite-1\t{starts['cas-dsl']}\t{git(suite, 'rev-parse', 'suite-1:tests')}\n")
    write(infra, "pins/history.tsv", "".join(f"{name}\t{starts[name]}\n" for name in REPOSITORIES))
    commit(infra, "the watch and its pins")
    return directory


@pytest.fixture
def world(tmp_path: Path, unchanged: Path, host: Hub) -> World:
    host.reset()
    shutil.copytree(unchanged, tmp_path / "world")
    return World(tmp_path / "world" / "ai-review-ci", {name: tmp_path / "world" / name for name in (*REPOSITORIES, "ai")}, host)


def grow(suite: Path) -> None:
    """Seal one more test and expect its result, as a commit of the suite repository."""
    write(suite, "tests/c.cas", "3 + 3 = 6\n")
    seal(suite, "tests/a.cas", "tests/b.cas", "tests/c.cas")
    replace(suite, EXPECTED, ROW_B, f"{ROW_B}\ntests/c.cas\tpass\t-\t-")
    commit(suite, "one more sealed test")


def test_unchanged_repositories_have_no_finding(world: World) -> None:
    before = world.pins()

    assert world.watch("all") == (0, UNCHANGED, "")
    assert world.pins() == before
    assert world.hub.issues == []


def change_one_byte_of_a_workflow(checkout: Path) -> None:
    replace(checkout, CI, "name: CI", "name: CJ")


def delete_a_workflow(checkout: Path) -> None:
    (checkout / GUARD).unlink()


def add_a_workflow(checkout: Path) -> None:
    write(checkout, ".github/workflows/extra.yml", "name: Extra\non: push\njobs: {}\n")


def change_a_pinned_program(checkout: Path) -> None:
    replace(checkout, ACCEPT, "accepted", "accepted anyway")


@pytest.mark.parametrize(
    ("repository", "change", "finding"),
    [
        ("cas-dsl", change_one_byte_of_a_workflow, f"workflow changed: cas-dsl/{CI}"),
        ("cas-dsl", delete_a_workflow, f"workflow missing: cas-dsl/{GUARD}"),
        ("lean-cas-dsl-leaves", add_a_workflow, "workflow not pinned: lean-cas-dsl-leaves/.github/workflows/extra.yml"),
        ("cas-dsl", change_a_pinned_program, f"pinned file changed: cas-dsl/{ACCEPT}"),
    ],
)
def test_a_changed_guard_file_is_reported(world: World, repository: str, change: Callable[[Path], None], finding: str) -> None:
    change(world.checkouts[repository])
    commit(world.checkouts[repository], "change a guard file")

    assert world.watch("callers", "--dry-run") == (1, f"{finding}\ncallers: 4 repositories, 1 findings\n", "")


def remove_a_ruleset(hub: Hub) -> None:
    hub.rulesets["lean-categories"] = [live for live in hub.rulesets["lean-categories"] if live["name"] != "protect-main"]


def disable_a_ruleset(hub: Hub) -> None:
    next(live for live in hub.rulesets["cas-dsl"] if live["name"] == "protect-suite-and-core-tags")["enforcement"] = "disabled"


@pytest.mark.parametrize(
    ("change", "finding"),
    [(remove_a_ruleset, "ruleset missing: lean-categories protect-main"), (disable_a_ruleset, "ruleset changed: cas-dsl protect-suite-and-core-tags")],
)
def test_a_weakened_ruleset_is_reported(world: World, change: Callable[[Hub], None], finding: str) -> None:
    change(world.hub)

    assert world.watch("rulesets", "--dry-run") == (1, f"{finding}\nrulesets: 4 repositories, 1 findings\n", "")


def move_the_pinned_tag(suite: Path) -> None:
    grow(suite)
    git(suite, "tag", "--force", "suite-1")


def tag_a_commit_that_lacks_an_expected_row(suite: Path) -> None:
    replace(suite, EXPECTED, f"{ROW_B}\n", "")
    commit(suite, "drop an expected result")
    git(suite, "tag", "suite-2")


def tag_a_commit_outside_main(suite: Path) -> None:
    git(suite, "checkout", "-q", "-b", "side")
    grow(suite)
    git(suite, "tag", "suite-2")
    git(suite, "checkout", "-q", "main")


@pytest.mark.parametrize(
    ("change", "tags", "lines"),
    [
        (move_the_pinned_tag, 1, ["suite tag moved: suite-1"]),
        (tag_a_commit_that_lacks_an_expected_row, 2, ["suite tag smaller than suite-1: suite-2", f"expected row removed: {ROW_B}"]),
        (tag_a_commit_outside_main, 2, ["suite tag not on main: suite-2"]),
    ],
)
def test_a_suite_tag_that_fails_its_checks_is_reported_and_gets_no_pin(world: World, change: Callable[[Path], None], tags: int, lines: list[str]) -> None:
    change(world.checkouts["cas-dsl"])
    before = world.pins()

    assert world.watch("suites") == (1, "".join(f"{line}\n" for line in lines) + f"suites: {tags} tags, 1 findings\n", "")
    assert world.pins() == before
    assert [(found["title"], found["body"]) for found in world.hub.issues] == [(lines[0], "\n".join([*lines, "", RUN]))]


def test_a_new_suite_tag_that_only_grew_is_pinned_once(world: World) -> None:
    suite = world.checkouts["cas-dsl"]
    grow(suite)
    git(suite, "tag", "suite-2")
    start, _, pinned = world.pins()

    assert world.watch("suites", "--dry-run") == (0, "new suite tag: suite-2\nsuites: 2 tags, 0 findings\n", "")
    assert world.pins() == (start, "", pinned)
    assert world.watch("suites") == (0, "suites: 2 tags, 0 findings\n", "")
    first = world.pins()
    assert world.watch("suites") == (0, "suites: 2 tags, 0 findings\n", "")
    assert world.pins() == first
    assert first[1:] == ("", f"{pinned}suite-2\t{git(suite, 'rev-parse', 'HEAD')}\t{git(suite, 'rev-parse', 'HEAD:tests')}\n")
    assert git(world.infra, "log", "--format=%s", f"{start}..HEAD") == "Pin suite-2 [skip ci]"
    assert world.hub.issues == []


def test_a_commit_outside_its_role_is_reported(world: World) -> None:
    suite = world.checkouts["cas-dsl"]
    write(suite, "CasElaborator/Basic.lean", "theorem kernel : True := trivial\n")
    kernel = commit(suite, "a commit without a task changes the kernel")

    assert world.watch("history", "--dry-run") == (1, f"{kernel} role integration may not change CasElaborator/Basic.lean\nhistory: 4 repositories, 1 findings\n", "")


def test_a_sealed_line_changed_since_a_suite_tag_is_reported(world: World) -> None:
    suite = world.checkouts["cas-dsl"]
    write(suite, "tests/b.cas", "2 + 2 = 4\n")
    seal(suite, "tests/a.cas", "tests/b.cas")
    resealed = commit(suite, "make a sealed test pass by changing it")
    lines = [f"{resealed} role integration may not change tests/b.cas", f"{resealed} role integration may not change {SEALED}", "sealed line changed: tests/b.cas"]

    assert world.watch("history", "--dry-run") == (1, "".join(f"{line}\n" for line in lines) + "history: 4 repositories, 3 findings\n", "")


def test_a_second_run_with_the_same_finding_opens_no_second_issue(world: World) -> None:
    change_one_byte_of_a_workflow(world.checkouts["cas-dsl"])
    commit(world.checkouts["cas-dsl"], "change a workflow")
    finding = f"workflow changed: cas-dsl/{CI}"
    reported = (1, f"{finding}\n" + UNCHANGED.replace("callers: 4 repositories, 0", "callers: 4 repositories, 1"), "")

    assert world.watch("all") == reported
    assert world.watch("all") == reported
    assert [(found["title"], found["body"], [label["name"] for label in found["labels"]]) for found in world.hub.issues] == [(finding, f"{finding}\n\n{RUN}", ["suite-guard"])]
