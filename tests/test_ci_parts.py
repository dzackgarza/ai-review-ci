"""A CI run split into parallel parts runs the same checks as one job."""

import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml

from tests.test_justfiles import ROOT, commit_without_hooks, init_git_repo, run_git, run_just

TRIAGE = ROOT / "scripts" / "ci-triage.py"
PYTHON = ROOT / "justfiles" / "python.just"
BUN = ROOT / "justfiles" / "bun.just"
SPLITS = (["tests", "checks"], ["checks", "tests-1-of-2", "tests-2-of-2", "coverage"])


def checks_run(tmp_path: Path, profile: str, part: str | None) -> list[str]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    executable = fake_bin / "just"
    executable.write_text('#!/bin/sh\necho "shard=${QC_TEST_SHARD:-none}"\n')
    executable.chmod(0o755)
    env = {key: value for key, value in os.environ.items() if not key.startswith("QC_")}
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
    if part is not None:
        env["QC_PART"] = part
    report = tmp_path / f"report-{part}"
    command = [sys.executable, str(TRIAGE), profile, "--report-dir", str(report), "--caller-check", "caller-rule", "caller-rule"]
    result = subprocess.run(command, env=env, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    records = json.loads((report / "results.json").read_text())["checks"]
    for record in records:
        shard = part.removeprefix("tests-").replace("-of-", "/") if part and "-of-" in part else "none"
        assert (report / record["log"]).read_text() == f"shard={shard}\n"
    return [record["id"] for record in records]


@pytest.mark.parametrize("profile", ["python", "bun", "bun-python", "sage"])
def test_the_parts_of_a_split_run_hold_every_check(tmp_path: Path, profile: str) -> None:
    whole = checks_run(tmp_path, profile, None)
    assert checks_run(tmp_path, profile, "all") == whole
    for split in SPLITS:
        ran = Counter(check for part in split for check in checks_run(tmp_path, profile, part))
        assert set(ran) == set(whole)
        repeated = {check for check, count in ran.items() if count > 1}
        suites = set(checks_run(tmp_path, profile, "tests-1-of-2"))
        assert repeated == (suites if len(split) > 2 else set())


def test_the_checks_of_a_sage_run_split_by_their_need_of_sage(tmp_path: Path) -> None:
    whole = checks_run(tmp_path, "sage", "checks")
    static = checks_run(tmp_path, "sage", "checks-static")
    with_sage = checks_run(tmp_path, "sage", "checks-sage")
    assert sorted(static + with_sage) == sorted(whole)

    def needs_sage(part: str) -> list[bool]:
        records = json.loads((tmp_path / f"report-{part}" / "results.json").read_text())["checks"]
        commands = [record["command"] for record in records if record["command"][1] == "-f"]
        shown = [subprocess.run([*command[:3], "--show", command[5]], capture_output=True, text=True, check=True) for command in commands]
        return ["_sage-python" in recipe.stdout for recipe in shown]

    joined = checks_run(tmp_path, "sage", "with-sage")
    assert sorted(joined) == sorted(with_sage + checks_run(tmp_path, "sage", "tests"))
    assert sorted(static + joined) == sorted(checks_run(tmp_path, "sage", "all"))

    assert not any(needs_sage("checks-static"))
    assert all(needs_sage("checks-sage"))


def test_a_profile_without_sage_holds_every_check_in_its_static_part(tmp_path: Path) -> None:
    assert checks_run(tmp_path, "python", "checks-static") == checks_run(tmp_path, "python", "checks")


@pytest.mark.parametrize(
    ("profile", "part"),
    [("python", "tests-3-of-2"), ("python", "test"), ("docs-and-configs", "tests"), ("python", "checks-sage"), ("python", "with-sage")],
)
def test_a_part_that_would_run_nothing_is_refused(tmp_path: Path, profile: str, part: str) -> None:
    result = subprocess.run(
        [sys.executable, str(TRIAGE), profile, "--report-dir", str(tmp_path / "report"), "--part", part],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert part in result.stderr


def shard_env(tmp_path: Path, shard: str) -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key != "DIFF_COVER_BASE"} | {
        "XDG_CACHE_HOME": str(tmp_path / f"cache-{shard.replace('/', '-')}"),
        "QC_COVERAGE_DIR": str(tmp_path / "shards"),
        "QC_TEST_SHARD": shard,
    }


def test_python_shards_run_each_test_once_and_their_coverage_is_read_together(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "tests").mkdir(parents=True)
    init_git_repo(project)
    assert run_git(project, "branch", "-M", "main").returncode == 0
    (project / "pyproject.toml").write_text(
        '[project]\nname = "sharded"\nversion = "0.1.0"\nrequires-python = ">=3.14"\n\n'
        '[build-system]\nrequires = ["setuptools"]\nbuild-backend = "setuptools.build_meta"\n\n'
        '[tool.setuptools]\npy-modules = ["sharded"]\n'
    )
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "baseline")
    assert run_git(project, "switch", "-c", "feature").returncode == 0
    (project / "sharded.py").write_text(
        "def first() -> int:\n    return 1\n\n\ndef second() -> int:\n    return 2\n"
    )
    (project / "tests" / "test_sharded.py").write_text(
        "from sharded import first, second\n\n\n"
        "def test_first() -> None:\n    assert first() == 1\n\n\n"
        "def test_second() -> None:\n    assert second() == 2\n"
    )
    assert run_git(project, "add", ".").returncode == 0
    commit_without_hooks(project, "two functions")

    one = run_just(PYTHON, project, "_pytest_with_coverage", env=shard_env(tmp_path, "1/2"))
    assert one.returncode == 0, one.stdout + one.stderr
    assert "1 passed" in one.stdout

    reader = {key: value for key, value in shard_env(tmp_path, "1/2").items() if key != "QC_TEST_SHARD"}
    partial = run_just(PYTHON, project, "_diff-cover", env=reader)
    assert partial.returncode != 0
    assert "1 of 2" in partial.stderr

    two = run_just(PYTHON, project, "_pytest_with_coverage", env=shard_env(tmp_path, "2/2"))
    assert two.returncode == 0, two.stdout + two.stderr
    assert "1 passed" in two.stdout
    together = run_just(PYTHON, project, "_diff-cover", env=reader)
    assert together.returncode == 0, together.stdout + together.stderr
    assert "sharded.py (100%)" in together.stdout


def test_bun_shards_run_each_test_file_once_and_keep_their_lcov(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "tests").mkdir(parents=True)
    (project / "package.json").write_text('{"name": "sharded"}\n')
    for name in ("first", "second"):
        (project / f"{name}.ts").write_text(f"export const {name} = () => 1;\n")
        (project / "tests" / f"{name}.test.ts").write_text(
            f'import {{ expect, test }} from "bun:test";\nimport {{ {name} }} from "../{name}";\n'
            f'test("{name}", () => expect({name}()).toBe(1));\n'
        )
    for shard in ("1/2", "2/2"):
        result = run_just(BUN, project, "_coverage", env=shard_env(tmp_path, shard))
        assert result.returncode == 0, result.stdout + result.stderr
        assert "1 pass" in result.stderr
    reports = sorted((tmp_path / "shards").iterdir())
    assert [report.name for report in reports] == ["bun-1-of-2.info", "bun-2-of-2.info"]
    text = "".join(report.read_text() for report in reports)
    assert "SF:first.ts" in text
    assert "SF:second.ts" in text


def test_the_workflow_runs_one_job_unless_the_caller_asks_for_parts() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/_qc.yml").read_text())
    inputs = workflow[True]["workflow_call"]["inputs"]
    assert json.loads(inputs["parts"]["default"]) == ["all"]
    qc = workflow["jobs"]["qc"]
    assert qc["strategy"] == {"fail-fast": False, "matrix": {"part": "${{ fromJSON(inputs.parts) }}"}}
    for name in ("Provision project CI environment", "Run QC tier"):
        step = next(step for step in qc["steps"] if step.get("name") == name)
        assert step["env"]["QC_PART"] == "${{ matrix.part }}"
    checkouts = [
        step["with"] for job in workflow["jobs"].values() for step in job["steps"]
        if step.get("uses", "").startswith("actions/checkout@")
    ]
    assert [(checkout["fetch-depth"], checkout["filter"]) for checkout in checkouts] == [(0, "tree:0")] * 2
    coverage = workflow["jobs"]["coverage"]
    assert coverage["needs"] == "qc"
    assert any("--part coverage" in step.get("run", "") for step in coverage["steps"])
    uploads = [step["with"]["name"] for step in qc["steps"] if step.get("uses", "").startswith("actions/upload-artifact@")]
    assert all("env.QC_PART_SUFFIX" in name for name in uploads if not name.startswith("semgrep-review-"))
