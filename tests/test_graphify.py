"""Run local Graphify commands from actual downstream Git worktrees."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_doctor import ROOT, create_target, init_git_repo, run_git


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ai_review_ci.cli", *args],
        capture_output=True,
        text=True,
    )


def graph_symbols(graph: Path) -> set[tuple[str, str]]:
    return {(node["label"], node["source_file"]) for node in json.loads(graph.read_bytes())["nodes"]}


def test_doctor_gives_a_local_repair_for_the_callers_missing_graph(tmp_path: Path) -> None:
    target = create_target(tmp_path, "python").rename(tmp_path / "work in progress")
    source = target / "src"
    source.mkdir()
    local = cli("doctor", "--target", str(source), "--json")
    hosted = cli("doctor-ci", "--target", str(source), "--json")
    report = json.loads(local.stdout)
    ci = json.loads(hosted.stdout)
    repair = shlex.join(["ai-review-ci", "graphify-setup", "--target", str(target)])
    findings = [finding for finding in report["findings"] if finding["surface"] == "graphify"]
    assert [(finding["severity"], finding["remediation_commands"]) for finding in findings] == [("warning", [repair])]
    assert report["findings"] == [*ci["findings"], *findings]
    assert report["global_status"] == ci["global_status"]
    assert repair in cli("doctor", "--target", str(target)).stdout
    assert not (target / "graphify-out").exists()


def test_shared_check_names_the_missing_tool_and_correct_target(tmp_path: Path) -> None:
    target = create_target(tmp_path, "python")
    # The Python entry point and Git are installed, but Graphify is absent.
    git = shutil.which("git")
    just = shutil.which("just")
    assert git and just
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "sh").symlink_to("/bin/sh")
    (tools / "git").symlink_to(git)
    (tools / "ai-review-ci").symlink_to(Path(sys.executable).with_name("ai-review-ci"))
    result = subprocess.run(
        [just, "-f", str(ROOT / "justfiles/shared.just"), "-d", ".", "graphify-check"],
        cwd=target,
        env={**os.environ, "PATH": str(tools)},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "graphify is not on PATH" in result.stderr
    assert shlex.join(["ai-review-ci", "graphify-setup", "--target", str(target)]) in result.stderr


@pytest.mark.host_boundary
def test_caller_setup_and_refresh_index_uncommitted_work(tmp_path: Path) -> None:
    target = create_target(tmp_path, "python").rename(tmp_path / "consumer with spaces")
    source = target / "calculation.py"
    source.write_text("def local_factor(n):\n    return n + 9\n")
    original = run_git(target, "status", "--porcelain").stdout
    output = target / "graphify-out"
    graph = output / "graph.json"
    shared = ["just", "-f", str(ROOT / "justfiles/shared.just"), "-d", "."]
    assert shutil.which("graphify"), "The host boundary needs the Graphify CLI"
    subprocess.run([*shared, "graphify-setup"], cwd=target, check=True)
    assert ("local_factor()", source.name) in graph_symbols(graph)
    assert run_git(target, "check-ignore", "graphify-out/graph.json").returncode == 0
    original_settings = (output / ".graphify_build.json").read_bytes()
    source.write_text(source.read_text() + "\ndef fresh_term(n):\n    return local_factor(n) * 3\n")
    subprocess.run(["just", "graphify-refresh", str(target)], cwd=ROOT, check=True)
    assert ("fresh_term()", source.name) in graph_symbols(graph)
    assert (output / ".graphify_build.json").read_bytes() == original_settings
    assert run_git(target, "status", "--porcelain").stdout == original
    subprocess.run([*shared, "graphify-check"], cwd=target, check=True)
    healthy = json.loads(cli("doctor", "--target", str(target), "--json").stdout)
    assert "graphify" not in {finding["surface"] for finding in healthy["findings"]}
    graph.write_bytes(graph.read_bytes()[:100])
    truncated = graph.read_bytes()
    damaged = cli("graphify-check", "--target", str(target))
    assert damaged.returncode == 1
    report = json.loads(cli("doctor", "--target", str(target), "--json").stdout)
    (finding,) = [item for item in report["findings"] if item["surface"] == "graphify"]
    (repair,) = finding["remediation_commands"]
    assert repair in damaged.stderr
    subprocess.run(shlex.split(repair), cwd=ROOT, check=True)
    (backup,) = output.glob("graph.json.*.bak")
    assert backup.read_bytes() == truncated
    assert ("fresh_term()", source.name) in graph_symbols(graph)


@pytest.mark.host_boundary
def test_check_distinguishes_a_document_graph_from_another_checkouts_index(tmp_path: Path) -> None:
    docs = tmp_path / "handbook"
    docs.mkdir()
    init_git_repo(docs)
    assert shutil.which("graphify"), "The host boundary needs the Graphify CLI"
    setup = cli("graphify-setup", "--target", str(docs))
    assert setup.returncode == 0, setup.stdout + setup.stderr
    original = docs / "graphify-out"
    assert {path for _, path in graph_symbols(original / "graph.json")} == {"README.md"}
    consumer = create_target(tmp_path, "python")
    (consumer / "graphify-out").symlink_to(original, target_is_directory=True)
    check = cli("graphify-check", "--target", str(consumer))
    assert check.returncode == 1
    assert str(consumer / "graphify-out") in check.stderr
    assert cli("graphify-check", "--target", str(docs)).returncode == 0


@pytest.mark.host_boundary
def test_repair_preserves_scan_settings_and_ignores_generated_files(tmp_path: Path) -> None:
    target = create_target(tmp_path, "sage")
    (target / "example.sage").write_text("def sage_term(x):\n    return x + 1\n")
    (target / "omit.py").write_text("def excluded():\n    return 7\n")
    original = run_git(target, "status", "--porcelain").stdout
    output = target / "graphify-out"
    output.mkdir()
    settings = output / ".graphify_build.json"
    settings.write_text(json.dumps({"code_only": False, "excludes": ["omit.py"], "gitignore": True}))
    configured = settings.read_bytes()
    graph = output / "graph.json"
    graph.write_text('{"nodes": [], "links": []}')
    assert shutil.which("graphify"), "The host boundary needs the Graphify CLI"
    report = json.loads(cli("doctor", "--target", str(target), "--json").stdout)
    (finding,) = [item for item in report["findings"] if item["surface"] == "graphify"]
    assert "empty graph" in finding["evidence"]
    (repair,) = finding["remediation_commands"]
    subprocess.run(shlex.split(repair), cwd=ROOT, check=True)
    assert run_git(target, "status", "--porcelain").stdout == original
    assert settings.read_bytes() == configured
    symbols = graph_symbols(graph)
    assert ("sage_term()", "example.sage") in symbols
    assert "omit.py" not in {path for _, path in symbols}
