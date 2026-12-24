import json
import os
import pathlib
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
import yaml

from ai_review_ci.doctor import (
    REUSABLE_WORKFLOWS,
    DoctorReport,
    ProfileAdapter,
    QcJustfileContract,
    _classify,
    _evaluate_label_alignment,
    _has_private_attribute,
    _justfile_recipes,
    _label_alignment_findings,
    doctor_preflight,
    doctor_report,
    justfile_contract_variables_text,
)
from ai_review_ci.install import _write_trigger_workflows
from ai_review_ci.labels import RemoteLabel, load_taxonomy

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCTOR_SCHEMA = ROOT / "schemas" / "doctor-report.schema.json"
DOCTOR_EXAMPLE = ROOT / "schemas" / "examples" / "doctor-report-current-python.json"


def run_git(workdir: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(workdir), *args],
        text=True,
        capture_output=True,
        check=False,
    )


def init_git_repo(project: pathlib.Path) -> None:
    assert run_git(project, "init", "-q", "-b", "main").returncode == 0
    assert run_git(project, "config", "user.email", "doctor-test@example.invalid").returncode == 0
    assert run_git(project, "config", "user.name", "Doctor Test").returncode == 0
    (project / "README.md").write_text("# target\n")
    assert run_git(project, "add", "README.md").returncode == 0
    commit = run_git(project, "-c", "core.hooksPath=/dev/null", "commit", "-m", "baseline")
    assert commit.returncode == 0, commit.stdout + commit.stderr


def create_target(tmp_path: pathlib.Path, profile: str) -> pathlib.Path:
    project = tmp_path / f"{profile}-target"
    project.mkdir()
    init_git_repo(project)
    assert run_git(project, "config", "core.hooksPath", str(ROOT / "repo-hooks")).returncode == 0
    write_profile_shape(project, profile)
    (project / "justfile").write_text((ROOT / "src" / "ai_review_ci" / "scaffolds" / profile / "justfile").read_text())
    _write_trigger_workflows(project, profile)
    return project


def write_profile_shape(project: pathlib.Path, profile: str) -> None:
    if profile == "python":
        (project / "pyproject.toml").write_text('[project]\nname = "target"\nversion = "0.1.0"\n')
    elif profile == "bun":
        (project / "package.json").write_text(json.dumps({"scripts": {}}) + "\n")
        (project / "bun.lock").write_text("")
    elif profile == "bun-playwright":
        (project / "package.json").write_text(json.dumps({"scripts": {}}) + "\n")
        (project / "bun.lock").write_text("")
        (project / "playwright.config.ts").write_text("export default {};\n")
    elif profile == "bun-python":
        (project / "pyproject.toml").write_text('[project]\nname = "target"\nversion = "0.1.0"\n')
        (project / "package.json").write_text(json.dumps({"scripts": {}}) + "\n")
        (project / "bun.lock").write_text("")
    elif profile == "rust":
        (project / "Cargo.toml").write_text('[package]\nname = "target"\nversion = "0.1.0"\nedition = "2024"\n')
    elif profile == "sage":
        (project / "pyproject.toml").write_text('[project]\nname = "target"\nversion = "0.1.0"\n')
        (project / "example.sage").write_text("x = 1\n")
    elif profile != "docs-and-configs":
        raise AssertionError(f"unsupported test profile {profile}")


def status_for(project: pathlib.Path) -> tuple[str, dict[str, Any]]:
    report = doctor_report(project)
    payload = report.model_dump(mode="json")
    return str(payload["global_status"]), payload


def replace_just_variable(project: pathlib.Path, variable: str, value: str) -> None:
    justfile = project / "justfile"
    lines = justfile.read_text().splitlines()
    prefix = f"{variable} :="
    replaced = [f'{variable} := "{value}"' if line.startswith(prefix) else line for line in lines]
    assert replaced != lines, f"{variable} was not present in {justfile}"
    justfile.write_text("\n".join(replaced) + "\n")


@pytest.mark.parametrize("profile", ["python", "bun", "bun-playwright", "bun-python", "rust", "sage"])
def test_doctor_reports_current_for_installed_profile_targets(tmp_path: pathlib.Path, profile: str) -> None:
    project = create_target(tmp_path, profile)

    status, payload = status_for(project)

    assert status == "current"
    assert payload["installation_state"] == "compliant"
    assert payload["declared_profile"] == profile
    assert payload["effective_profile"] == profile
    assert payload["findings"] == []
    assert payload["justfile_delegation"]["test-commit"]["observed"]["caller_root_preserved"] is True
    assert payload["workflow_refs"]["development.yml"]["observed_ref"] == "main"


def test_doctor_preflight_rejects_declared_profile_missing_required_path(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project = create_target(tmp_path, "python")
    (project / "pyproject.toml").unlink()

    with pytest.raises(SystemExit):
        doctor_preflight(project)

    assert "QC doctor preflight failed" in capsys.readouterr().err


def test_doctor_preflight_rejects_undeclared_python_subgate(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project = create_target(tmp_path, "bun")
    (project / "justfile").write_text((ROOT / "src" / "ai_review_ci" / "scaffolds" / "bun-python" / "justfile").read_text())

    with pytest.raises(SystemExit):
        doctor_preflight(project)

    assert "declared 'bun-python' profile; missing: pyproject.toml" in capsys.readouterr().err


def test_doctor_preflight_accepts_central_composite_profile(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project = create_target(tmp_path, "bun-python")

    doctor_preflight(project)

    assert "QC doctor preflight passed" in capsys.readouterr().out


def test_justfile_contract_variables_render_all_manifest_replacement_fields() -> None:
    text = justfile_contract_variables_text(
        profile="python",
        installed_ref="main",
        release_channel="main",
        workflow_template_version=1,
        local_delegation="global-justfile",
        default_branch="main",
    )

    assert text == "\n".join(
        [
            'ai_review_ci_schema_version := "1"',
            'ai_review_ci_profile := "python"',
            'ai_review_ci_ref := "main"',
            'ai_review_ci_release_channel := "main"',
            'ai_review_ci_workflow_template_version := "1"',
            'ai_review_ci_local_delegation := "global-justfile"',
            'ai_review_ci_default_branch := "main"',
            "",
        ]
    )


def test_doctor_cli_exits_zero_only_for_current_target(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ai_review_ci.cli",
            "doctor",
            "--target",
            str(project),
            "--json",
        ],
        text=True,
        capture_output=True,
        check=False,
    )

    payload = json.loads(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    assert payload["global_status"] == "current"


def test_doctor_schema_cli_exports_producer_owned_contract() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.cli", "doctor-schema"],
        text=True,
        capture_output=True,
        check=False,
    )

    schema = json.loads(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    assert schema["title"] == "DoctorReport"
    assert schema["properties"]["global_status"]["enum"] == [
        "current",
        "stale",
        "misconfigured",
        "unverifiable",
    ]
    assert schema["additionalProperties"] is False


def test_doctor_schema_artifact_matches_exported_contract() -> None:
    schema = json.loads(DOCTOR_SCHEMA.read_text(encoding="utf-8"))

    assert schema == DoctorReport.model_json_schema()


def render_doctor_example(tmp_path: pathlib.Path) -> bytes:
    report = doctor_report(create_target(tmp_path, "python"))
    actual_head = report.target.head
    example_head = "0" * 40
    report.target.head = example_head
    report.invalidation_inputs = tuple(
        f"target_head:{example_head}" if entry == f"target_head:{actual_head}" else entry
        for entry in report.invalidation_inputs
    )
    root = json.dumps(report.target.root, ensure_ascii=False)[1:-1]
    return (report.model_dump_json(indent=2).replace(root, "/example/python-target") + "\n").encode("utf-8")


def test_doctor_golden_example_matches_fresh_scaffold(tmp_path: pathlib.Path) -> None:
    assert DOCTOR_EXAMPLE.read_bytes() == render_doctor_example(tmp_path), (
        "Regenerate the example with: uv run python -m tests.test_doctor"
    )


def test_doctor_classifies_outdated_workflow_refs_as_stale(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    replace_just_variable(project, "ai_review_ci_ref", "release/v1")
    replace_just_variable(project, "ai_review_ci_release_channel", "stable")

    status, payload = status_for(project)

    assert status == "stale"
    assert payload["installation_state"] == "outdated"
    assert payload["findings"][0]["surface"] == "workflow_ref"
    assert payload["workflow_refs"]["development.yml"]["required_ref"] == "release/v1"
    assert payload["workflow_refs"]["development.yml"]["observed_ref"] == "main"


def test_doctor_classifies_missing_justfile_contract_as_misconfigured(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    lines = [line for line in (project / "justfile").read_text().splitlines() if not line.startswith("ai_review_ci_")]
    (project / "justfile").write_text("\n".join(lines) + "\n")

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert payload["installation_state"] == "uninstalled"
    assert payload["findings"][0]["surface"] == "justfile_contract"


def test_doctor_classifies_wrong_profile_shape_as_misconfigured(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    replace_just_variable(project, "ai_review_ci_profile", "rust")

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert payload["installation_state"] == "noncompliant"
    assert payload["effective_profile"] == "python"
    assert payload["findings"][0]["surface"] == "profile"


def test_doctor_classifies_missing_workflow_as_misconfigured(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    (project / ".github" / "workflows" / "development.yml").unlink()

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert payload["installation_state"] == "noncompliant"
    assert payload["findings"][0]["surface"] == "workflow"


def test_doctor_requires_the_scheduled_ambient_workflow(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    (project / ".github" / "workflows" / "ambient.yml").unlink()

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert [finding["surface"] for finding in payload["findings"]] == ["workflow"]
    assert "ambient.yml is missing" in payload["findings"][0]["evidence"]


@pytest.mark.parametrize(
    ("job_name", "changes", "expected"),
    [
        ("qc-ci", {"profile": None}, ("missing required input(s): profile",)),
        ("qc-ci", {"fail_below": 90}, ("undeclared input(s): fail_below",)),
        ("qc-ci", {"profile": None, "fail_below": 90},
         ("missing required input(s): profile", "undeclared input(s): fail_below")),
    ],
)
def test_doctor_rejects_reusable_workflow_inputs(
    tmp_path: pathlib.Path, job_name: str, changes: dict[str, int | None], expected: tuple[str, ...],
) -> None:
    project = create_target(tmp_path, "python")
    workflow = project / ".github" / "workflows" / "development.yml"
    data = yaml.safe_load(workflow.read_text())
    data["on"] = data.pop(True)
    inputs = data["jobs"][job_name]["with"]
    for name, value in changes.items():
        if value is None:
            del inputs[name]
        else:
            inputs[name] = value
    workflow.write_text(yaml.safe_dump(data))

    status, payload = status_for(project)

    assert status == "misconfigured"
    findings = [finding for finding in payload["findings"] if finding["surface"] == "workflow"]
    assert len(findings) == 1
    finding = findings[0]
    assert finding["severity"] == "error"
    assert f"{workflow} job {job_name} calls " in finding["evidence"]
    assert all(fragment in finding["evidence"] for fragment in expected)
    assert finding["remediation_commands"]


def test_doctor_checks_every_reusable_workflow_job(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    workflow = project / ".github" / "workflows" / "other.yaml"
    workflow.write_text(
        "name: Other\non: {push: {}}\njobs:\n"
        "  missing-with:\n"
        "    uses: dzackgarza/ai-review-ci/.github/workflows/_qc.yml@main\n"
        "  acceptance:\n"
        "    uses: dzackgarza/ai-review-ci/.github/workflows/_acceptance.yml@main\n"
        "    with: {infra_ref: main, setup_recipe: provision, shards: '{}', unexpected: true}\n"
        "  opencode-invalid:\n"
        "    uses: dzackgarza/ai-review-ci/.github/workflows/_opencode.yml@main\n"
        "    with: {model: auto, bogus: 1}\n"
        "  opencode-valid:\n"
        "    uses: dzackgarza/ai-review-ci/.github/workflows/_opencode.yml@main\n"
        "    with: {profile: python, model: auto}\n"
        "  valid-optional:\n"
        "    uses: dzackgarza/ai-review-ci/.github/workflows/_qc.yml@main\n"
        "    with: {tier: ambient, profile: python, run_gh_boundary: false}\n"
        "  external:\n"
        "    uses: other/repo/.github/workflows/_qc.yml@main\n"
        "    with: {different: true}\n"
    )

    status, payload = status_for(project)
    assert status == "misconfigured"
    evidence = [finding["evidence"] for finding in payload["findings"]]
    assert len(evidence) == 3
    assert any("job missing-with" in item and "missing required input(s): profile, tier" in item for item in evidence)
    assert any(
        "job acceptance" in item and "missing required input(s): image" in item
        and "undeclared input(s): unexpected" in item for item in evidence
    )
    assert any(
        "job opencode-invalid" in item and "missing required input(s): profile" in item
        and "undeclared input(s): bogus" in item for item in evidence
    )


def test_doctor_ci_fails_on_workflow_input_errors(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    workflow = project / ".github" / "workflows" / "development.yml"
    workflow.write_text(workflow.read_text().replace("      profile: 'python'\n", "", 1))
    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.cli", "doctor-ci", "--target", str(project), "--json"],
        cwd=ROOT, text=True, capture_output=True, check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["global_status"] == "misconfigured"
    assert any(
        finding["surface"] == "workflow" and "missing required input(s): profile" in finding["evidence"]
        for finding in payload["findings"]
    )


@pytest.mark.gh_boundary
def test_doctor_resolves_historical_workflow_at_pinned_ref(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    workflow = project / ".github" / "workflows" / "pinned.yml"
    old_ref = "22f5887c43ad1d026aeee4d3790adf2a0f76f33f"
    caller = (
        "name: Pinned\non: {push: {}}\njobs:\n  qc:\n"
        "    uses: dzackgarza/ai-review-ci/.github/workflows/_qc.yml@"
        + old_ref + "\n    with: {tier: ambient, profile: python, setup_cache_period: weekly}\n"
    )
    workflow.write_text(caller)
    status, payload = status_for(project)
    assert status == "misconfigured"
    assert len(payload["findings"]) == 1
    assert "undeclared input(s): setup_cache_period" in payload["findings"][0]["evidence"]

    workflow.write_text(caller.replace(old_ref, "main"))
    assert status_for(project)[0] == "current"

    workflow.write_text(caller.replace(old_ref, "0000000000000000000000000000000000000000"))
    status, payload = status_for(project)
    assert status == "misconfigured"
    assert "cannot verify reusable workflow inputs" in payload["findings"][0]["evidence"]


PINNED_COMMIT = "5c1f0e9a7b3d4c2e8f6a1b0d9c8e7f6a5b4c3d2e"
CONTENTS = "/api/v3/repos/dzackgarza/ai-review-ci/contents/"


class RepositoryContent(BaseHTTPRequestHandler):
    """GitHub's REST operation repos/get-content with the raw media type: this checkout's workflow files at PINNED_COMMIT, 404 for all else."""

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        workflow = ROOT / unquote(url.path.removeprefix(CONTENTS))
        served = (
            url.path.startswith(CONTENTS + ".github/workflows/")
            and parse_qs(url.query).get("ref") == [PINNED_COMMIT]
            and self.headers["Accept"] == "application/vnd.github.raw+json"
            and workflow.is_file()
        )
        not_found = {"message": "Not Found", "documentation_url": "https://docs.github.com/rest/repos/contents#get-repository-content", "status": "404"}
        body = workflow.read_bytes() if served else json.dumps(not_found).encode()
        self.send_response(200 if served else 404)
        self.send_header("Content-Type", "application/vnd.github.raw+json; charset=utf-8" if served else "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def github_contents(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point gh at a local GitHub host that answers repos/get-content from fixed data, over TLS as gh requires."""
    key, certificate = tmp_path / "key.pem", tmp_path / "cert.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
         "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", str(key), "-out", str(certificate)],
        check=True, capture_output=True,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server = ThreadingHTTPServer(("127.0.0.1", 0), RepositoryContent)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("GH_HOST", f"localhost:{server.server_port}")
    monkeypatch.setenv("GH_ENTERPRISE_TOKEN", "fixture")
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    yield
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.usefixtures("github_contents")
def test_doctor_accepts_a_suite_guard_caller_pinned_to_a_commit(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    caller = project / ".github" / "workflows" / "suite-guard.yml"
    uses = f"dzackgarza/ai-review-ci/.github/workflows/suite-guard.yml@{PINNED_COMMIT}"
    caller.write_text(
        "name: Suite guard\non: {push: {}}\npermissions: {contents: read}\njobs:\n  suite-guard:\n"
        f"    uses: {uses}\n"
        f"    with: {{sealed: tests/sealed.sha256, expected: tests/expected.tsv, green: tests/green.txt, infra_ref: {PINNED_COMMIT}}}\n"
    )

    pinned_status, pinned = status_for(project)
    caller.write_text(caller.read_text().replace("green: tests/green.txt, ", ""))
    incomplete_status, incomplete = status_for(project)

    assert pinned_status == "current", pinned["findings"]
    assert incomplete_status == "misconfigured"
    assert [finding["evidence"] for finding in incomplete["findings"]] == [
        f"{caller} job suite-guard calls {uses}; missing required input(s): green"
    ]


def test_doctor_requires_the_acceptance_workflow_for_an_acceptance_suite(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "sage")
    suite = project / "tests" / "acceptance" / "test_family.sage"
    suite.parent.mkdir(parents=True)
    suite.write_text("assert 2 + 2 == 4\n")
    workflow = project / ".github" / "workflows" / "acceptance.yml"

    missing_status, missing = status_for(project)
    workflow.write_text("name: Acceptance\non: {push: {}}\njobs:\n  acceptance:\n    runs-on: ubuntu-latest\n    steps: []\n")
    uncalled_status, uncalled = status_for(project)
    workflow.write_text(
        "name: Acceptance\non: {push: {}}\njobs:\n  acceptance:\n"
        "    uses: dzackgarza/ai-review-ci/.github/workflows/_acceptance.yml@main\n"
        "    with: {infra_ref: main, image: ghcr.io/example/repo-sage:py314, setup_recipe: ci-provision-sage, shards: '{\"test_family.sage\": 1}'}\n"
    )
    called_status, called = status_for(project)

    assert missing_status == "misconfigured"
    assert [(finding["surface"], finding["evidence"]) for finding in missing["findings"]] == [("workflow", f"{workflow} is missing")]
    assert uncalled_status != "current"
    assert ("error", "workflow", f"{workflow} missing gate(s): acceptance") in [
        (finding["severity"], finding["surface"], finding["evidence"]) for finding in uncalled["findings"]
    ]
    assert called_status == "current", called["findings"]


def test_doctor_reports_a_trigger_calling_a_reusable_workflow_ai_review_ci_does_not_provide(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    stale = project / ".github" / "workflows" / "review-slop.yml"
    stale.write_text(
        "name: Slop Review\non: {push: {}}\njobs:\n  slop:\n"
        "    uses: dzackgarza/ai-review-ci/.github/workflows/_review.yml@main\n"
    )

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert [(finding["severity"], finding["surface"], finding["evidence"]) for finding in payload["findings"]] == [
        (
            "error",
            "workflow",
            f"{stale} job slop calls dzackgarza/ai-review-ci/.github/workflows/_review.yml@main; "
            "ai-review-ci provides no reusable workflow _review.yml",
        )
    ]


def test_doctor_knows_every_reusable_workflow_ai_review_ci_provides() -> None:
    workflows = {path.name: yaml.safe_load(path.read_text()) for path in (ROOT / ".github" / "workflows").glob("*.yml")}
    provided = {name for name, data in workflows.items() if isinstance(data[True], dict) and "workflow_call" in data[True]}

    assert set(REUSABLE_WORKFLOWS) == provided

def test_doctor_reports_an_installed_checkout_that_lacks_its_fetched_origin_main(tmp_path: pathlib.Path) -> None:
    installed = tmp_path / "ai-review-ci"
    installed.mkdir()
    init_git_repo(installed)
    shutil.copytree(ROOT / "src", installed / "src")
    shutil.copytree(ROOT / ".github" / "workflows", installed / ".github" / "workflows")
    assert run_git(installed, "add", "src", ".github").returncode == 0
    assert run_git(installed, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "installed").returncode == 0
    origin = tmp_path / "origin.git"
    assert run_git(tmp_path, "clone", "-q", "--bare", str(installed), str(origin)).returncode == 0
    assert run_git(installed, "remote", "add", "origin", str(origin)).returncode == 0
    publisher = tmp_path / "publisher"
    assert run_git(tmp_path, "clone", "-q", str(origin), str(publisher)).returncode == 0
    for message in ("first upstream change", "second upstream change"):
        published = run_git(publisher, "-c", "user.name=Upstream", "-c", "user.email=upstream@example.invalid", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", message)
        assert published.returncode == 0, published.stdout + published.stderr
    assert run_git(publisher, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "HEAD").returncode == 0
    assert run_git(installed, "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", "local change").returncode == 0
    assert run_git(installed, "fetch", "-q", "origin").returncode == 0
    project = create_target(tmp_path, "python")

    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.cli", "doctor", "--json", str(project)],
        text=True,
        capture_output=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(installed / "src")},
    )

    payload = json.loads(result.stdout)
    assert payload["global_status"] == "misconfigured"
    assert result.returncode == 1
    installation, graphify = payload["findings"]
    assert (installation["severity"], installation["surface"], installation["evidence"]) == (
        "error",
        "installation",
        f"installed ai-review-ci checkout {installed} does not contain its fetched origin/main: 1 ahead, 2 behind",
    )
    assert (graphify["severity"], graphify["surface"]) == ("warning", "graphify")


def stale_installed_checkout(tmp_path: pathlib.Path) -> pathlib.Path:
    installed = tmp_path / "ai-review-ci"
    installed.mkdir()
    init_git_repo(installed)
    shutil.copytree(ROOT / "src", installed / "src")
    shutil.copytree(ROOT / ".github" / "workflows", installed / ".github" / "workflows")
    assert run_git(installed, "add", "src", ".github").returncode == 0
    assert run_git(installed, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "installed").returncode == 0
    origin = tmp_path / "origin.git"
    assert run_git(tmp_path, "clone", "-q", "--bare", str(installed), str(origin)).returncode == 0
    assert run_git(installed, "remote", "add", "origin", str(origin)).returncode == 0
    publisher = tmp_path / "publisher"
    assert run_git(tmp_path, "clone", "-q", str(origin), str(publisher)).returncode == 0
    published = run_git(publisher, "-c", "user.name=Upstream", "-c", "user.email=upstream@example.invalid", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", "upstream change")
    assert published.returncode == 0, published.stdout + published.stderr
    assert run_git(publisher, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "HEAD").returncode == 0
    assert run_git(installed, "fetch", "-q", "origin").returncode == 0
    return installed


def test_doctor_reports_a_stale_installed_checkout_for_an_exempt_target(tmp_path: pathlib.Path) -> None:
    installed = stale_installed_checkout(tmp_path)
    project = exempt_target(tmp_path, "target", "git@github.com:aseprite/aseprite.git")
    evidence = f"installed ai-review-ci checkout {installed} does not contain its fetched origin/main: 0 ahead, 1 behind"
    env = {**os.environ, "PYTHONPATH": str(installed / "src")}

    report = subprocess.run([sys.executable, "-m", "ai_review_ci.cli", "doctor", "--json", str(project)], text=True, capture_output=True, check=False, env=env)
    printed = subprocess.run([sys.executable, "-m", "ai_review_ci.cli", "doctor", str(project)], text=True, capture_output=True, check=False, env=env)

    payload = json.loads(report.stdout)
    assert (payload["installation_state"], payload["exemption"], payload["global_status"]) == ("exempt", "origin is not under the dzackgarza account", "misconfigured")
    assert [(finding["severity"], finding["surface"], finding["evidence"]) for finding in payload["findings"]] == [("error", "installation", evidence)]
    assert printed.returncode == 1
    assert printed.stdout.splitlines() == [f"exempt: {project.resolve()} (origin is not under the dzackgarza account)", f"- installation: {evidence}"]


def test_doctor_requires_ambient_recipe_delegation(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "sage")
    scaffold = (ROOT / "src" / "ai_review_ci" / "scaffolds" / "sage" / "justfile").read_text()
    without_ambient, separator, _ = scaffold.partition('\n[doc("Run the scheduled whole-tree audit')
    assert separator
    (project / "justfile").write_text(without_ambient + "\n")

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert [finding["surface"] for finding in payload["findings"]] == ["justfile_delegation"]
    assert payload["justfile_delegation"]["ambient"]["observed"]["present"] is False


def test_doctor_classifies_missing_bun_playwright_app_boot_as_misconfigured(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "bun-playwright")
    (project / "justfile").write_text((ROOT / "src" / "ai_review_ci" / "scaffolds" / "bun" / "justfile").read_text())

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert payload["installation_state"] == "noncompliant"
    assert payload["findings"][0]["surface"] == "justfile_delegation"
    assert payload["justfile_delegation"]["app-boot"]["observed"]["present"] is False


def test_doctor_classifies_wrong_caller_root_delegation_as_misconfigured(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    (project / "justfile").write_text((ROOT / "src" / "ai_review_ci" / "scaffolds" / "python" / "justfile").read_text().replace(" -d . test-commit", " test-commit"))

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert payload["installation_state"] == "noncompliant"
    assert payload["justfile_delegation"]["test-commit"]["observed"]["caller_root_preserved"] is False
    assert payload["findings"][0]["remediation_commands"] == ["just install-qc-scaffold python <target-repo>"]


def test_doctor_reports_justfile_baseline_violations(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    (project / "justfile").write_text(
        "\n".join(
            [
                'ai_review_ci_schema_version := "1"',
                'ai_review_ci_profile := "python"',
                'ai_review_ci_ref := "main"',
                'ai_review_ci_release_channel := "main"',
                'ai_review_ci_workflow_template_version := "1"',
                'ai_review_ci_local_delegation := "global-justfile"',
                'ai_review_ci_default_branch := "main"',
                "test-commit:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-commit",
                "",
                '[doc("Run push-tier Python QC through the central implementation.")]',
                "[private]",
                "test-push:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-push",
                "",
                '[doc("Run CI-tier Python QC through the central implementation.")]',
                "[private]",
                "test-ci:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci",
                "",
            ]
        )
    )

    status, payload = status_for(project)

    assert status == "misconfigured"
    justfile_findings = [finding for finding in payload["findings"] if finding["surface"] == "justfile_conformance"]
    assert [finding["evidence"].split(" ", 1)[1] for finding in justfile_findings] == [
        "default-recipe: no default recipe; bare just must list recipes",
        "public-recipe-doc: recipe `test-commit` has no [doc(\"...\")] attribute",
        "public-recipe-selector: public recipe `test-commit` declares no parameter",
    ]


def test_check_justfile_cli_reports_baseline_violations(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    (project / "justfile").write_text(
        "\n".join(
            [
                'ai_review_ci_schema_version := "1"',
                'ai_review_ci_profile := "python"',
                'ai_review_ci_ref := "main"',
                'ai_review_ci_release_channel := "main"',
                'ai_review_ci_workflow_template_version := "1"',
                'ai_review_ci_local_delegation := "global-justfile"',
                'ai_review_ci_default_branch := "main"',
                "",
                '[doc("Run commit-tier Python QC through the central implementation.")]',
                "[private]",
                "test-commit:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-commit",
                "",
                '[doc("Run push-tier Python QC through the central implementation.")]',
                "[private]",
                "test-push:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-push",
                "",
                '[doc("Run CI-tier Python QC through the central implementation.")]',
                "[private]",
                "test-ci:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci",
                "",
            ]
        )
    )

    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.cli", "check-justfile", "--target", str(project)],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "justfile_conformance" in result.stderr
    assert "default-recipe" in result.stderr


def test_doctor_justfile_parser_accepts_parameter_defaults_and_recipe_attributes(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    (project / "justfile").write_text(
        "\n".join(
            [
                'ai_review_ci_schema_version := "1"',
                'ai_review_ci_profile := "python"',
                'ai_review_ci_ref := "main"',
                'ai_review_ci_release_channel := "main"',
                'ai_review_ci_workflow_template_version := "1"',
                'ai_review_ci_local_delegation := "global-justfile"',
                'ai_review_ci_default_branch := "main"',
                'api_url := "https://example.invalid:443"',
                "",
                '[doc("List available recipes.")]',
                "[no-cd]",
                "[private]",
                "default:",
                "    @just --list",
                "",
                '[doc("Run commit-tier Python QC through the central implementation.")]',
                "[no-cd]",
                'test-commit mode="fast":',
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-commit",
                "",
                '[doc("Run push-tier Python QC through the central implementation.")]',
                "[private]",
                "test-push:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-push",
                "",
                '[doc("Run CI-tier Python QC through the central implementation.")]',
                "[private]",
                "test-ci:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci",
                "",
                '[doc("Run the scheduled whole-tree audit through the central implementation.")]',
                "[private]",
                "ambient:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . ambient",
                "",
            ]
        )
    )

    status, payload = status_for(project)

    assert status == "current"
    assert payload["findings"] == []


def test_justfile_parser_accepts_trailing_dash_recipe_names_and_indented_private_attributes() -> None:
    lines = [
        "test-recipe-:",
        "    @true",
        "",
        "  [private]",
        "helper:",
        "    @true",
    ]

    assert _justfile_recipes(lines)["test-recipe-"] == 1
    assert _has_private_attribute(lines, 5)


def _compliant_contract() -> QcJustfileContract:
    return QcJustfileContract.model_validate(
        {
            "schema_version": 1,
            "profile": "python",
            "installed_ref": "main",
            "release_channel": "main",
            "workflow_template_version": 1,
            "local_delegation": "global-justfile",
            "default_branch": "main",
        }
    )


def test_label_alignment_flags_missing_drifted_variant_and_ignores_extras() -> None:
    canonical = load_taxonomy()
    by_name = {label.name: label for label in canonical}
    bug = by_name["bug"]
    enhancement = by_name["enhancement"]
    remote = {label.name: RemoteLabel(name=label.name, color=label.color, description=label.description) for label in canonical}
    remote["enhancement"] = RemoteLabel(name="enhancement", color="000000", description=enhancement.description)
    del remote["bug"]
    remote["Bug"] = RemoteLabel(name="Bug", color=bug.color, description=bug.description)
    remote["kilo-triaged"] = RemoteLabel(name="kilo-triaged", color="faf74f", description="repo-specific extra")

    observation = _evaluate_label_alignment(remote, canonical, evidence="test")

    assert observation.observed_state == "misaligned"
    assert observation.drifted == ("enhancement",)
    assert any(v.canonical == "bug" and "Bug" in v.remote_variants for v in observation.variants)
    assert "bug" not in observation.missing
    assert "kilo-triaged" not in observation.missing
    assert "kilo-triaged" not in observation.drifted


def test_label_alignment_compliant_when_repo_carries_canonical_set_exactly() -> None:
    canonical = load_taxonomy()
    remote = {label.name: RemoteLabel(name=label.name, color=label.color, description=label.description) for label in canonical}
    remote["kilo-triaged"] = RemoteLabel(name="kilo-triaged", color="faf74f", description="extra allowed")

    observation = _evaluate_label_alignment(remote, canonical, evidence="test")

    assert observation.observed_state == "compliant"
    assert observation.missing == ()
    assert observation.drifted == ()
    assert observation.variants == ()


def test_label_alignment_misalignment_is_a_required_error_feeding_global_status() -> None:
    canonical = load_taxonomy()
    by_name = {label.name: label for label in canonical}
    remote = {label.name: RemoteLabel(name=label.name, color=label.color, description=label.description) for label in canonical}
    del remote["bug"]
    remote["Bug"] = RemoteLabel(name="Bug", color=by_name["bug"].color, description=by_name["bug"].description)
    del remote["enhancement"]
    remote["chore"] = RemoteLabel(name="chore", color="000000", description=by_name["chore"].description)

    observation = _evaluate_label_alignment(remote, canonical, evidence="test")
    findings = _label_alignment_findings(observation)

    assert len(findings) == 1
    assert findings[0].surface == "label_alignment"
    assert findings[0].severity == "error"
    assert "missing" in findings[0].evidence
    assert "drifted" in findings[0].evidence
    assert "Bug" in findings[0].evidence
    _, global_status = _classify(_compliant_contract(), findings)
    assert global_status == "misconfigured"


def test_justfile_declaring_exceptions_is_ignored_not_honored(tmp_path: pathlib.Path) -> None:
    """A justfile variable that declares an exception is not a suppression path."""
    project = create_target(tmp_path, "bun-playwright")
    text = (ROOT / "src" / "ai_review_ci" / "scaffolds" / "bun" / "justfile").read_text().replace('ai_review_ci_profile := "bun"', 'ai_review_ci_profile := "bun-playwright"')
    (project / "justfile").write_text(text + 'ai_review_ci_exceptions := "app-boot-bootstrap"\n')

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert payload["installation_state"] == "noncompliant"
    assert payload["findings"][0]["surface"] == "justfile_delegation"
    assert "exceptions" not in payload


def test_active_findings_are_noncompliant_with_no_exception_path(tmp_path: pathlib.Path) -> None:
    """A repo with active findings is noncompliant; nothing maps findings to a passing status."""
    project = create_target(tmp_path, "bun-playwright")
    (project / "justfile").write_text((ROOT / "src" / "ai_review_ci" / "scaffolds" / "bun" / "justfile").read_text())

    status, payload = status_for(project)

    assert status == "misconfigured"
    assert payload["installation_state"] == "noncompliant"
    assert payload["findings"]
    assert "exceptions" not in payload


def test_docs_and_configs_profile_is_doctor_compatible() -> None:
    assert ProfileAdapter.validate_python("docs-and-configs") == "docs-and-configs"


def test_doctor_reports_tracked_qc_suppression_files(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    (project / ".semgrepignore").write_text("src/\n")
    (project / "tools").mkdir()
    (project / "tools" / "vulture_whitelist.py").write_text("unused_name\n")
    (project / "untracked_whitelist.py").write_text("x\n")
    (project / "whitelist.py").write_text("y\n")
    assert run_git(project, "add", ".semgrepignore", "tools/vulture_whitelist.py").returncode == 0

    status, payload = status_for(project)

    suppression = [finding["evidence"] for finding in payload["findings"] if finding["surface"] == "qc_suppression"]
    assert status == "misconfigured"
    assert [evidence.split(" ")[0] for evidence in suppression] == [".semgrepignore", "tools/vulture_whitelist.py"]


def test_doctor_distinguishes_frozen_provenance_from_live_suppressions(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "sage")
    archived = (
        "archives/provenance/lattice-research/deleted-history/plans/vulture_whitelist.py",
        "archives/provenance/lattice-research/source-main/.semgrepignore",
    )
    live = (
        ".semgrepignore",
        "tools/vulture_whitelist.py",
        "scripts/vulture_whitelist.py",
        "archives/whitelist.py",
        "archives-old/.semgrepignore",
        "archives/provenance-old/.semgrepignore",
        "src/archives/provenance/.semgrepignore",
    )
    for path in (*archived, *live):
        file = project / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("# original content\n")
    assert run_git(project, "add", *archived).returncode == 0

    status, payload = status_for(project)
    assert status == "current", payload["findings"]
    assert payload["findings"] == []

    assert run_git(project, "add", *live).returncode == 0
    status, payload = status_for(project)
    assert status == "misconfigured"
    suppression = [finding for finding in payload["findings"] if finding["surface"] == "qc_suppression"]
    assert [finding["evidence"].split(" ")[0] for finding in suppression] == sorted(live)
    assert all(finding["severity"] == "error" for finding in suppression)
    for path in archived:
        assert (project / path).read_text() == "# original content\n"
        assert run_git(project, "ls-files", "--error-unmatch", path).returncode == 0


def test_doctor_accepts_doc_attributes_in_a_justfile_the_comment_hook_accepts(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    (project / "justfile").write_text(
        "\n".join(
            [
                'ai_review_ci_schema_version := "1"',
                'ai_review_ci_profile := "python"',
                'ai_review_ci_ref := "main"',
                'ai_review_ci_release_channel := "main"',
                'ai_review_ci_workflow_template_version := "1"',
                'ai_review_ci_local_delegation := "global-justfile"',
                'ai_review_ci_default_branch := "main"',
                "",
                '[doc("List available recipes.")]',
                "[private]",
                "default:",
                "    @just --list",
                "",
                '[doc("Run commit-tier Python QC through the central implementation.")]',
                "[private]",
                "test-commit:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-commit",
                "",
                "[no-cd]",
                "[doc('Run push-tier Python QC; a # inside the string is text.')]",
                "test-push:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-push",
                "",
                '[doc("Run CI-tier Python QC through the central implementation.")]',
                "[private]",
                "test-ci:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci",
                "",
                '[doc("Run the scheduled whole-tree audit through the central implementation.")]',
                "[private]",
                "ambient:",
                "    @just -f ~/ai-review-ci/justfiles/python.just -d . ambient",
                "",
            ]
        )
    )
    assert run_git(project, "add", "justfile").returncode == 0
    hook = subprocess.run(
        [sys.executable, ROOT / "scripts" / "check_staged_comments.py"], cwd=project, text=True, capture_output=True, check=False
    )
    assert hook.returncode == 0, hook.stderr

    status, payload = status_for(project)

    assert [finding["evidence"].split(" ", 1)[1] for finding in payload["findings"]] == [
        "public-recipe-selector: public recipe `test-push` declares no parameter"
    ]
    assert status == "misconfigured"


@pytest.mark.parametrize(
    ("name", "recipe", "flagged"),
    [
        ("build", "build:\n    @true", True),
        ("build", "[private]\nbuild:\n    @true", False),
        ("test-node", '[doc("Run one node test.")]\ntest-node node:\n    @echo {{node}}', False),
        ("_helper", '[doc("Shared helper.")]\n_helper:\n    @true', False),
    ],
)
def test_doctor_reports_a_public_recipe_without_a_parameter(tmp_path: pathlib.Path, name: str, recipe: str, flagged: bool) -> None:
    project = create_target(tmp_path, "python")
    justfile = project / "justfile"
    justfile.write_text(justfile.read_text() + "\n" + recipe + "\n")

    _, payload = status_for(project)

    conformance = [finding["evidence"] for finding in payload["findings"] if finding["surface"] == "justfile_conformance"]
    selector = [evidence for evidence in conformance if "public-recipe-selector" in evidence]
    if flagged:
        assert len(selector) == 1
        assert f"`{name}`" in selector[0]
    else:
        assert [evidence for evidence in conformance if f"`{name}`" in evidence] == []


def test_doctor_reports_just_parse_error_for_public_recipe_rule(tmp_path: pathlib.Path) -> None:
    project = create_target(tmp_path, "python")
    justfile = project / "justfile"
    justfile.write_text(justfile.read_text() + "\nbuild: (\n")

    _, payload = status_for(project)

    selector = [
        finding["evidence"]
        for finding in payload["findings"]
        if finding["surface"] == "justfile_conformance" and "public-recipe-selector" in finding["evidence"]
    ]
    assert len(selector) == 1


def hook_target(tmp_path: pathlib.Path, hooks: dict[str, pathlib.Path | str]) -> pathlib.Path:
    project = create_target(tmp_path, "python")
    hooks_dir = tmp_path / "hooks"
    hooks_dir.mkdir()
    for name, source in hooks.items():
        if isinstance(source, pathlib.Path):
            (hooks_dir / name).symlink_to(source)
        else:
            (hooks_dir / name).write_text(source)
            (hooks_dir / name).chmod(0o755)
    assert run_git(project, "config", "core.hooksPath", str(hooks_dir)).returncode == 0
    return project


def test_doctor_reports_each_missing_hook(tmp_path: pathlib.Path) -> None:
    project = hook_target(tmp_path, {})

    status, payload = status_for(project)

    evidence = [finding["evidence"] for finding in payload["findings"] if finding["surface"] == "hooks"]
    assert status == "misconfigured"
    assert payload["installation_state"] == "noncompliant"
    assert len(evidence) == 2
    assert "pre-commit" in evidence[0] and "does not exist" in evidence[0]
    assert "pre-push" in evidence[1] and "does not exist" in evidence[1]


def test_doctor_reports_a_hand_written_hook_beside_a_shared_one(tmp_path: pathlib.Path) -> None:
    project = hook_target(tmp_path, {"pre-commit": "#!/bin/sh\nexit 0\n", "pre-push": ROOT / "repo-hooks" / "pre-push"})

    _, payload = status_for(project)

    evidence = [finding["evidence"] for finding in payload["findings"] if finding["surface"] == "hooks"]
    assert len(evidence) == 1
    assert "pre-commit" in evidence[0]
    assert str((tmp_path / "hooks" / "pre-commit").resolve()) in evidence[0]


def test_doctor_accepts_links_to_the_shared_hooks(tmp_path: pathlib.Path) -> None:
    project = hook_target(tmp_path, {name: ROOT / "repo-hooks" / name for name in ("pre-commit", "pre-push")})

    status, payload = status_for(project)

    assert [finding["evidence"] for finding in payload["findings"] if finding["surface"] == "hooks"] == []
    assert status == "current"


def exempt_target(tmp_path: pathlib.Path, name: str, origin: str) -> pathlib.Path:
    project = create_target(tmp_path, "python")
    target = project.rename(tmp_path / name)
    if origin:
        assert run_git(target, "remote", "add", "origin", origin).returncode == 0
    return target


@pytest.mark.parametrize(
    ("name", "origin", "reason"),
    [
        ("target", "git@github.com:aseprite/aseprite.git", "origin is not under the dzackgarza account"),
        ("notes.wiki", "", "wiki repository"),
        ("target", "https://github.com/dzackgarza/notes.wiki.git", "wiki repository"),
    ],
)
def test_doctor_reports_a_repository_outside_global_qc_as_exempt(tmp_path: pathlib.Path, name: str, origin: str, reason: str) -> None:
    project = exempt_target(tmp_path, name, origin)
    (project / "justfile").write_text("build:\n    @true\n")

    status, payload = status_for(project)

    assert status == "current"
    assert payload["installation_state"] == "exempt"
    assert payload["exemption"] == reason
    assert payload["findings"] == []


@pytest.mark.parametrize("origin", ["", "git@github.com:dzackgarza/target.git"])
def test_doctor_does_not_exempt_a_repository_under_global_qc(tmp_path: pathlib.Path, origin: str) -> None:
    project = exempt_target(tmp_path, "target", origin)

    status, payload = status_for(project)

    assert payload["exemption"] is None
    assert payload["installation_state"] == "compliant"
    assert status == "current"


def test_doctor_cli_prints_the_exemption_and_exits_zero(tmp_path: pathlib.Path) -> None:
    project = exempt_target(tmp_path, "target", "git@github.com:aseprite/aseprite.git")

    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.cli", "doctor", "--target", str(project)],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [f"exempt: {project.resolve()} (origin is not under the dzackgarza account)"]


def test_doctor_reports_a_hook_linked_to_another_shared_hook(tmp_path: pathlib.Path) -> None:
    project = hook_target(tmp_path, {name: ROOT / "repo-hooks" / "pre-push" for name in ("pre-commit", "pre-push")})

    _, payload = status_for(project)

    evidence = [finding["evidence"] for finding in payload["findings"] if finding["surface"] == "hooks"]
    assert len(evidence) == 1
    assert evidence[0].startswith("pre-commit hook")


@pytest.mark.parametrize("recipe", ["test-commit", "test-push"])
def test_doctor_reports_a_tier_that_delegates_to_the_ci_tier(tmp_path: pathlib.Path, recipe: str) -> None:
    project = create_target(tmp_path, "python")
    justfile = project / "justfile"
    delegation = f"@just -f ~/ai-review-ci/justfiles/python.just -d . {recipe}"
    assert delegation in justfile.read_text()
    justfile.write_text(justfile.read_text().replace(delegation, "@just -f ~/ai-review-ci/justfiles/python.just -d . test-ci"))

    status, payload = status_for(project)

    assert status == "misconfigured"
    delegation_findings = [finding["evidence"] for finding in payload["findings"] if finding["surface"] == "justfile_delegation"]
    assert len(delegation_findings) == 1
    assert recipe in delegation_findings[0]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        DOCTOR_EXAMPLE.write_bytes(render_doctor_example(pathlib.Path(directory)))
