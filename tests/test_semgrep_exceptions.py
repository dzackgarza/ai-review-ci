"""An owner-granted semgrep exception drops exactly its rule, path and repository while its issue
is open (#450). A local server answers `GET /repos/{owner}/{repo}/issues/{issue_number}` with the
example of GitHub's OpenAPI description (https://github.com/github/rest-api-description), so the
request limit of the public API for callers without a token cannot decide a test."""

import json
import subprocess
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "tool-artifacts" / "scripts" / "semgrep_exceptions.py"
RULE = "yaml.github-actions.security.pull-request-target-code-checkout.pull-request-target-code-checkout"
PATH = ".github/workflows/custodian-review.yml"
OPEN_ISSUE = 450
CLOSED_ISSUE = 447
UNKNOWN_ISSUE = 999
ISSUE = json.loads((ROOT / "tests" / "fixtures" / "github-api" / "issue.json").read_text())
ISSUES = {
    f"/repos/dzackgarza/ai-review-ci/issues/{number}": ISSUE | {"number": number, "state": state}
    for number, state in ((OPEN_ISSUE, "open"), (CLOSED_ISSUE, "closed"))
}


class _GitHubApi(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        issue = ISSUES.get(self.path)
        self.send_response(200 if issue else 404)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(issue or {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}).encode())


@pytest.fixture(autouse=True)
def _github_api(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    with ThreadingHTTPServer(("127.0.0.1", 0), _GitHubApi) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setenv("GITHUB_API_URL", f"http://127.0.0.1:{server.server_port}")
        yield
        server.shutdown()


def _gate(tmp_path: Path, origin: str, issue: int, path: str) -> tuple[int, list[dict[str, str]]]:
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "remote", "add", "origin", origin], cwd=project, check=True)
    exceptions = tmp_path / "semgrep-exceptions.toml"
    exceptions.write_text(f'[[exception]]\nrepository = "dzackgarza/lean-cas-dsl"\npath = "{PATH}"\nrule = "{RULE}"\nissue = {issue}\n')
    findings = tmp_path / "semgrep.json"
    findings.write_text(json.dumps({"errors": [], "results": [{"check_id": RULE, "path": path, "start": {"line": 27}, "extra": {"severity": "ERROR"}}]}))
    proc = subprocess.run([str(SCRIPT), str(exceptions), str(findings)], cwd=project, capture_output=True, text=True)
    return proc.returncode, json.loads(findings.read_text())["results"]


def test_open_issue_drops_the_excepted_finding(tmp_path: Path) -> None:
    assert _gate(tmp_path, "git@github.com:dzackgarza/lean-cas-dsl.git", OPEN_ISSUE, PATH) == (0, [])


@pytest.mark.parametrize(
    ("origin", "issue", "path"),
    [
        ("git@github.com:dzackgarza/lean-cas-dsl.git", CLOSED_ISSUE, PATH),
        ("git@github.com:dzackgarza/lean-cas-dsl.git", OPEN_ISSUE, ".github/workflows/other.yml"),
        ("https://github.com/someone/lean-cas-dsl", OPEN_ISSUE, PATH),
    ],
    ids=["closed-issue", "other-path", "other-repository"],
)
def test_the_finding_stays_otherwise(tmp_path: Path, origin: str, issue: int, path: str) -> None:
    rc, results = _gate(tmp_path, origin, issue, path)
    assert rc == 1
    assert [r["path"] for r in results] == [path]


def test_an_unreadable_issue_state_fails_the_gate(tmp_path: Path) -> None:
    rc, results = _gate(tmp_path, "git@github.com:dzackgarza/lean-cas-dsl.git", UNKNOWN_ISSUE, PATH)
    assert rc == 2
    assert [r["path"] for r in results] == [PATH]


@pytest.mark.parametrize("severity", ["WARNING", "INFO"])
def test_open_error_exception_preserves_native_advisory_report(tmp_path: Path, severity: str) -> None:
    import yaml

    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "remote", "add", "origin", "git@github.com:dzackgarza/lean-cas-dsl.git"], cwd=project, check=True)
    (project / "packet.lean").write_text("structure TransportData where\n  bytes : String\n")
    rule = next(r for r in yaml.safe_load((ROOT / "tool-configs/semgrep.yml").read_text())["rules"] if r["id"] == "lean-shim-suffix-decl")
    rule["severity"] = severity
    config = tmp_path / "rules.yml"
    config.write_text(yaml.safe_dump({"rules": [rule]}))
    scanned = subprocess.run(
        ["uvx", "--from", "semgrep", "semgrep", "scan", "--config", str(config), "--json", "packet.lean"], cwd=project, capture_output=True, text=True, check=True
    )
    raw = json.loads(scanned.stdout)
    assert len(raw["results"]) == 1
    finding = raw["results"][0]
    assert finding["extra"]["severity"] == severity
    report = tmp_path / "scan.json"
    report.write_text(scanned.stdout)
    exceptions = tmp_path / "exceptions.toml"
    exceptions.write_text(f'[[exception]]\nrepository = "dzackgarza/lean-cas-dsl"\npath = "packet.lean"\nrule = "{finding["check_id"]}"\nissue = {OPEN_ISSUE}\n')
    result = subprocess.run([str(SCRIPT), str(exceptions), str(report)], cwd=project, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(report.read_text()) == raw
    assert "independent review required" in result.stdout
