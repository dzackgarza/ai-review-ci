from collections.abc import Mapping
import base64
import json
import os
import re
from pathlib import Path
import secrets
import subprocess
import sys

import pytest
from pydantic import ValidationError
import yaml

from ai_review_ci.opencode_itree import (
    AgentTurnResult,
    ArtifactExportContext,
    ReportComplete,
    ReportInProgress,
    ReportMissing,
    EmptyQueue,
    SelectedIssue,
    SessionStepMode,
    TURN_BUDGET_SECONDS,
    TurnAgentFailed,
    TurnCommitted,
    TurnDirtyTree,
    TurnMissingReport,
    TurnNoCommit,
    TurnNonFastForward,
    WorkerBackend,
    WorkerConfig,
    _cli_run_turn,
    _push_env,
    _sanitized_env,
    build_continuation_prompt,
    build_initial_prompt,
    classify_worktree,
    cli_worker_backend,
    execute_worker,
    load_prompt_templates,
    opencode_run_command,
    parse_issue_report,
    parse_next_issue,
    read_issue_report,
    select_staged_model,
)

ROOT = Path(__file__).resolve().parents[1]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=dzackgarza@gmail.com", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        check=True,
    )


def _unexpected_repo_call(_repo: str, _cwd: Path, _export: ArtifactExportContext) -> str:
    raise AssertionError("unexpected repo backend call")


def _unexpected_models_call(_cwd: Path, _export: ArtifactExportContext) -> str:
    raise AssertionError("unexpected models backend call")


def _unexpected_comment(_issue: SelectedIssue, _body: Path, _export: ArtifactExportContext) -> None:
    raise AssertionError("comment_issue should not be called")


def _unexpected_close(_issue: SelectedIssue, _export: ArtifactExportContext) -> None:
    raise AssertionError("close_issue should not be called")


def _write_report(prompt: str, status: str, body: str) -> None:
    report_path = re.findall(r"issue report to `([^`]+)`", prompt)[0]
    Path(report_path).write_text(f"{status}\n{body}\n", encoding="utf-8")


def _unexpected_turn_call(
    _cwd: Path,
    _env: Mapping[str, str],
    _model: str,
    _mode: SessionStepMode,
    _prompt: str,
    _timeout: int,
) -> AgentTurnResult:
    raise AssertionError("run_turn should not be called on empty queue")


@pytest.fixture
def target_checkout(tmp_path: Path) -> tuple[Path, Path]:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=main", str(origin)], check=True)
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q", "-b", "main")
    _git(work, "config", "user.name", "Test")
    _git(work, "config", "user.email", "dzackgarza@gmail.com")
    _git(work, "config", "core.hooksPath", "/dev/null")
    (work / "README.md").write_text("# Target\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-qm", "initial")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "push", "-q", "origin", "main")
    return work, origin


def test_packaged_prompt_templates_load_and_render_full_issue_contract() -> None:
    templates = load_prompt_templates()
    token = secrets.token_hex(6)
    issue = SelectedIssue(
        repo="dzackgarza/example",
        number=245,
        title=f"Deliver {token}",
        html_url="https://github.com/dzackgarza/example/issues/245",
    )
    work_package = f"# Work package: dzackgarza/example#245\nBody {token}\n#### Comment id=91\nNote {token}"
    report_path = Path("/tmp/worker-artifacts/issue-report.md")
    rendered = build_initial_prompt(issue, work_package, templates, report_path)
    assert f"issue report to `{report_path}`" in rendered
    assert work_package in rendered
    assert "dzackgarza/example#245" in rendered
    assert "https://github.com/dzackgarza/example/issues/245" in rendered
    assert "speckit-flow" in rendered and "AGENTS.md" in rendered


def test_parse_next_issue_handles_empty_ready_and_malformed_json() -> None:
    assert parse_next_issue("dzackgarza/example", "  {} \n") == EmptyQueue()
    selected = parse_next_issue(
        "dzackgarza/example",
        '{"number": 42, "title": "Fix gate", "html_url": "https://github.com/dzackgarza/example/issues/42", "extra": 1}',
    )
    assert selected == SelectedIssue(
        repo="dzackgarza/example",
        number=42,
        title="Fix gate",
        html_url="https://github.com/dzackgarza/example/issues/42",
    )
    with pytest.raises(ValidationError):
        parse_next_issue("dzackgarza/example", '{"number": 0, "title": "", "html_url": ""}')


def test_classify_worktree_and_continuation_prompts_cover_every_incomplete_state() -> None:
    templates = load_prompt_templates()
    report_path = Path("/tmp/worker-artifacts/issue-report.md")
    issue = SelectedIssue("dzackgarza/example", 11, "Fix", "https://github.com/dzackgarza/example/issues/11")
    committed = classify_worktree("aaa", "bbb", 2, "", exit_code=0, ancestry="ancestor")
    assert committed == TurnCommitted(head="bbb", commit_count=2)

    failed = classify_worktree("aaa", "bbb", 1, " M wip.py\n", exit_code=124, ancestry="ancestor")
    assert failed == TurnAgentFailed(head="bbb", exit_code=124, status_lines=(" M wip.py",))
    diverged = classify_worktree("aaa", "ccc", 1, "", exit_code=0, ancestry="diverged")
    assert diverged == TurnNonFastForward(head="ccc", start_head="aaa")
    dirty = classify_worktree("aaa", "bbb", 1, "?? scratch.txt\n", exit_code=0, ancestry="ancestor")
    assert dirty == TurnDirtyTree(head="bbb", status_lines=("?? scratch.txt",))
    no_commit = classify_worktree("aaa", "aaa", 0, "", exit_code=0, ancestry="ancestor")
    assert no_commit == TurnNoCommit(head="aaa")

    assert "status 124" in build_continuation_prompt(issue, failed, templates, start_head="aaa", attempt=2, max_attempts=3, report_path=report_path)
    assert "no longer an ancestor" in build_continuation_prompt(issue, diverged, templates, start_head="aaa", attempt=2, max_attempts=3, report_path=report_path)
    assert "scratch.txt" in build_continuation_prompt(issue, dirty, templates, start_head="aaa", attempt=2, max_attempts=3, report_path=report_path)
    assert "zero commits" in build_continuation_prompt(issue, no_commit, templates, start_head="aaa", attempt=2, max_attempts=3, report_path=report_path)
    missing = TurnMissingReport(head="bbb", reason="no report file was written")
    resumed = build_continuation_prompt(issue, missing, templates, start_head="aaa", attempt=2, max_attempts=3, report_path=report_path)
    assert "no report file was written" in resumed
    assert f"issue report to `{report_path}`" in resumed


def test_parse_issue_report_requires_a_status_line_and_a_comment() -> None:
    assert parse_issue_report("complete\nAll acceptance met.\n") == ReportComplete("All acceptance met.")
    assert parse_issue_report("in-progress\nParser done; CLI remains.") == ReportInProgress("Parser done; CLI remains.")
    assert isinstance(parse_issue_report("complete\n\n"), ReportMissing)
    assert isinstance(parse_issue_report("done\nsomething"), ReportMissing)


@pytest.mark.opencode_boundary
def test_real_opencode_models_standalone_resolves_free_model_without_credentials(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    clean_env = _sanitized_env(os.environ | {"HOME": str(home), "OPENCODE_API_KEY": "   "})
    assert "OPENCODE_API_KEY" not in clean_env
    export = ArtifactExportContext(artifact_dir=artifacts, env=clean_env, heading="Model check")

    catalog = cli_worker_backend().list_models(tmp_path, export)
    chosen = select_staged_model("auto", catalog, export)
    assert chosen.startswith("opencode/")
    assert chosen in {line.strip() for line in catalog.splitlines() if line.strip()}

    requested = "opencode/nonexistent-model-xyzzy"
    with pytest.raises(SystemExit) as excinfo:
        select_staged_model(requested, catalog, export)
    assert excinfo.value.code == 1
    assert requested in (artifacts / "summary.md").read_text(encoding="utf-8")


@pytest.mark.opencode_boundary
def test_real_opencode_turn_reads_stdin_prompt_and_continue_resumes_the_session(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q", "-b", "main")
    env = _sanitized_env({"HOME": str(home), "PATH": os.environ["PATH"]})
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    export = ArtifactExportContext(artifact_dir=artifacts, env=env, heading="Turn check")
    model = select_staged_model("auto", cli_worker_backend().list_models(work, export), export)
    token = f"TOKEN{secrets.token_hex(4).upper()}"

    first = _cli_run_turn(work, env, model, "initial", f"Reply with exactly one word: {token}. Do not use any tools.", 120)
    second = _cli_run_turn(
        work,
        env,
        model,
        "continue",
        "What single word did you reply with in your previous message? Reply with that word only. Do not use any tools.",
        120,
    )

    assert first.exit_code == 0
    assert token in first.stdout
    assert second.exit_code == 0
    assert token in second.stdout


@pytest.mark.gh_boundary
def test_runner_just_recipe_fails_loud_and_exports_summary_on_real_itree_error(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    artifacts = tmp_path / "artifacts"
    step_summary = tmp_path / "step-summary.md"
    gh_cfg = tmp_path / "gh-cfg"
    gh_cfg.mkdir()
    env = os.environ | {
        "GITHUB_WORKSPACE": str(work),
        "GITHUB_REPOSITORY": "dzackgarza/nonexistent-itree-boundary-probe",
        "GITHUB_REF_NAME": "main",
        "GITHUB_STEP_SUMMARY": str(step_summary),
        "GH_CONFIG_DIR": str(gh_cfg),
        "GH_TOKEN": "invalid-token",
        "WORKER_ARTIFACT_DIR": str(artifacts),
        "WORKER_MODEL": "auto",
        "WORKER_MAX_ATTEMPTS": "2",
        "WORKER_TURN_TIMEOUT_SECONDS": "60",
        "WORKER_PUBLISH_MODE": "local",
    }
    result = subprocess.run(
        ["just", "-f", str(ROOT / "ci" / "runner.just"), "run-itree-worker"],
        cwd=work,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "itree next --json failed" in (artifacts / "summary.md").read_text(encoding="utf-8")
    assert "itree next --json failed" in step_summary.read_text(encoding="utf-8")


@pytest.mark.opencode_boundary
def test_real_opencode_turn_writes_a_valid_issue_report_outside_the_checkout(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q", "-b", "main")
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    env = _sanitized_env({"HOME": str(home), "PATH": os.environ["PATH"]})
    export = ArtifactExportContext(artifact_dir=artifacts, env=env, heading="Report check")
    model = select_staged_model("auto", cli_worker_backend().list_models(work, export), export)
    report_path = artifacts / "issue-report.md"
    token = f"TOKEN{secrets.token_hex(4).upper()}"
    prompt = (
        f"Write a file at the absolute path {report_path}. Its first line is exactly `complete`. "
        f"Its second line is exactly `Delivered {token}.` Then reply DONE."
    )

    turn = _cli_run_turn(work, env, model, "initial", prompt, 120)

    assert turn.exit_code == 0
    assert read_issue_report(report_path) == ReportComplete(f"Delivered {token}.")
    assert _git(work, "status", "--porcelain", "--untracked-files=all").stdout == ""


@pytest.mark.gh_boundary
@pytest.mark.parametrize("operation", ["comment", "close"])
def test_real_gh_issue_adapters_stage_a_summary_when_github_rejects_them(tmp_path: Path, operation: str) -> None:
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    export = ArtifactExportContext(artifact_dir=artifacts, env=_sanitized_env(os.environ), heading="Issue report check")
    issue = SelectedIssue("dzackgarza/nonexistent-itree-boundary-probe", 1, "Probe", "https://github.com/dzackgarza/nonexistent-itree-boundary-probe/issues/1")
    body = artifacts / "issue-comment.md"
    body.write_text("probe\n", encoding="utf-8")
    backend = cli_worker_backend()

    with pytest.raises(SystemExit) as failure:
        match operation:
            case "comment":
                backend.comment_issue(issue, body, export)
            case "close":
                backend.close_issue(issue, export)

    assert failure.value.code == 1
    summary = (artifacts / "summary.md").read_text(encoding="utf-8")
    assert f"gh issue {operation} failed" in summary
    assert "Could not resolve to a Repository" in summary


def _live_export(tmp_path: Path) -> ArtifactExportContext:
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    return ArtifactExportContext(artifact_dir=artifacts, env=_sanitized_env(os.environ), heading="Live check")


def _gh_issue(number: int) -> dict[str, str]:
    raw = subprocess.run(
        ["gh", "issue", "view", str(number), "--repo", "dzackgarza/ai-review-ci", "--json", "title,body,state,url"],
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    return json.loads(raw)


@pytest.mark.gh_boundary
def test_real_itree_next_selects_an_open_live_issue_or_reports_the_empty_queue(tmp_path: Path) -> None:
    export = _live_export(tmp_path)
    backend = cli_worker_backend()
    parsed = parse_next_issue("dzackgarza/ai-review-ci", backend.fetch_next_json("dzackgarza/ai-review-ci", ROOT, export))
    match parsed:
        case SelectedIssue(number=number, title=title, html_url=html_url):
            issue = _gh_issue(number)
            assert issue["state"] == "OPEN"
            assert issue["title"] == title
            assert issue["url"] == html_url
        case EmptyQueue():
            assert backend.fetch_empty_status("dzackgarza/ai-review-ci", ROOT, export).strip()


@pytest.mark.gh_boundary
def test_real_itree_work_package_carries_the_live_issue_contract(tmp_path: Path) -> None:
    issue = _gh_issue(542)
    package = cli_worker_backend().fetch_work_package("dzackgarza/ai-review-ci#542", ROOT, _live_export(tmp_path))
    assert "dzackgarza/ai-review-ci#542" in package
    assert issue["title"] in package
    assert issue["url"] in package
    body_lines = [line for line in issue["body"].splitlines() if line.strip()]
    assert all(line in package for line in body_lines)


def test_execute_worker_embeds_work_package_commits_and_pushes_to_origin(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    token = secrets.token_hex(8)
    issue_url = "https://github.com/dzackgarza/example/issues/245"
    work_package = f"# Work package: dzackgarza/example#245\nREQUIRED_TOKEN={token}\n#### Comment id=91\nDeliver {token}."

    api_key = f"sk-{secrets.token_hex(12)}"
    gh_token = f"ghs_{secrets.token_hex(12)}"
    calls: list[tuple[str, int, str, str]] = []

    def run_turn(
        cwd: Path,
        env: Mapping[str, str],
        model: str,
        mode: SessionStepMode,
        prompt: str,
        _timeout: int,
    ) -> AgentTurnResult:
        assert env["OPENCODE_API_KEY"] == api_key
        assert "GH_TOKEN" not in env
        assert "VIRTUAL_ENV" not in env
        worker_bin = (Path(sys.prefix) / "bin").resolve()
        assert [entry for entry in env["PATH"].split(":") if Path(entry).resolve() == worker_bin] == []
        assert env["PATH"].split(":")[0] == str(tmp_path / "opencode-bin")
        assert model == "opencode/big-pickle"
        assert mode == "initial"
        marker = [line.split("=", 1)[1] for line in prompt.splitlines() if line.startswith("REQUIRED_TOKEN=")][0]
        (cwd / "delivered.txt").write_text(f"{marker}\n", encoding="utf-8")
        _git(cwd, "add", "delivered.txt")
        _git(cwd, "commit", "-qm", f"feat: deliver {marker}")
        _write_report(prompt, "complete", f"Delivered {marker}.\nKey: {env['OPENCODE_API_KEY']}")
        return AgentTurnResult(exit_code=0, stdout=f"used {env['OPENCODE_API_KEY']}", stderr="")

    def list_models(_cwd: Path, export: ArtifactExportContext) -> str:
        assert "OPENCODE_API_KEY" not in export.env
        return "ollama/qwen3.5:cloud\nopencode/big-pickle\nopencode/deepseek-v4.1-flash-free\n"

    backend = WorkerBackend(
        fetch_next_json=lambda _repo, _cwd, _exp: json.dumps({"number": 245, "title": f"Deliver {token}", "html_url": issue_url}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _cwd, _exp: work_package,
        list_models=list_models,
        run_turn=run_turn,
        comment_issue=lambda issue, body, export: calls.append(("comment", issue.number, body.read_text(encoding="utf-8"), export.env["GH_TOKEN"])),
        close_issue=lambda issue, export: calls.append(("close", issue.number, "", export.env["GH_TOKEN"])),
    )
    artifacts = tmp_path / "artifacts"
    summary_file = tmp_path / "step-summary.md"
    config = WorkerConfig("dzackgarza/example", "main", "auto", 3, 120, "push", artifacts)
    execute_worker(
        config,
        backend,
        os.environ
        | {
            "OPENCODE_API_KEY": api_key,
            "GH_TOKEN": gh_token,
            "VIRTUAL_ENV": str(Path(sys.prefix)),
            "PATH": ":".join(
                [
                    str(Path(sys.prefix) / "bin"),
                    str(tmp_path / "opencode-bin"),
                    str(Path(sys.prefix) / "bin" / ".." / "bin"),
                    os.environ["PATH"],
                ]
            ),
            "GITHUB_STEP_SUMMARY": str(summary_file),
        },
        target=work,
    )

    assert _git(work, "status", "--porcelain", "--untracked-files=all").stdout == ""
    assert _git(origin, "rev-parse", "refs/heads/main").stdout == _git(work, "rev-parse", "HEAD").stdout
    assert _git(origin, "show", "refs/heads/main:delivered.txt").stdout == f"{token}\n"
    assert work_package in (artifacts / "prompt-attempt-1.md").read_text(encoding="utf-8")
    assert json.loads((artifacts / "selected-issue.json").read_text(encoding="utf-8")) == {
        "html_url": issue_url,
        "number": 245,
        "repo": "dzackgarza/example",
        "title": f"Deliver {token}",
    }
    assert f"+{token}" in (artifacts / "changes.patch").read_text(encoding="utf-8")
    assert "dzackgarza/example#245" in summary_file.read_text(encoding="utf-8")
    head = _git(work, "rev-parse", "HEAD").stdout.strip()
    (comment_call, comment_number, comment, comment_token), close_call = calls
    assert (comment_call, comment_number, comment_token) == ("comment", 245, gh_token)
    assert close_call == ("close", 245, "", gh_token)
    assert f"Delivered {token}.\nKey: ***" in comment and head[:7] in comment
    assert api_key not in comment
    retained = "".join(path.read_text(encoding="utf-8") for path in artifacts.iterdir())
    assert api_key not in retained
    assert gh_token not in retained


def test_execute_worker_continues_across_no_commit_agent_crash_and_dirty_tree(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    start_head = _git(work, "rev-parse", "HEAD").stdout.strip()
    calls: list[SessionStepMode] = []

    def run_turn(
        cwd: Path,
        _env: Mapping[str, str],
        _model: str,
        mode: SessionStepMode,
        prompt: str,
        _timeout: int,
    ) -> AgentTurnResult:
        calls.append(mode)
        n = len(calls)
        if n == 1:
            return AgentTurnResult(exit_code=0, stdout="analysis only", stderr="")
        if n == 2:
            (cwd / "part1.py").write_text("a = 1\n", encoding="utf-8")
            _git(cwd, "add", "part1.py")
            _git(cwd, "commit", "-qm", "wip: checkpoint before timeout")
            return AgentTurnResult(exit_code=124, stdout="", stderr="timed out")
        if n == 3:
            assert "status 124" in prompt
            (cwd / "parser.py").write_text("x = 1\n", encoding="utf-8")
            (cwd / "leftover.tmp").write_text("debris\n", encoding="utf-8")
            return AgentTurnResult(exit_code=0, stdout="left dirty", stderr="")
        assert "parser.py" in prompt and "leftover.tmp" in prompt
        (cwd / "leftover.tmp").unlink()
        _git(cwd, "add", "parser.py")
        _git(cwd, "commit", "-qm", "fix: parser")
        _write_report(prompt, "in-progress", "Parser fixed; CLI wiring remains.")
        return AgentTurnResult(exit_code=0, stdout="done", stderr="")

    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 12, "title": "Fix parser", "html_url": "https://github.com/dzackgarza/example/issues/12"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#12\n",
        list_models=lambda _c, _e: "opencode/deepseek-v4.1-flash-free\n",
        run_turn=run_turn,
        comment_issue=_unexpected_comment,
        close_issue=_unexpected_close,
    )
    artifacts = tmp_path / "artifacts"
    config = WorkerConfig("dzackgarza/example", "main", "opencode/deepseek-v4.1-flash-free", 4, 60, "local", artifacts)
    execute_worker(config, backend, os.environ, target=work)

    records = [json.loads(line) for line in (artifacts / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(item["attempt"], item["mode"], item["outcome"]) for item in records] == [
        (1, "initial", "no_commit"),
        (2, "continue", "agent_failed"),
        (3, "continue", "dirty_tree"),
        (4, "continue", "committed"),
    ]
    assert _git(origin, "rev-parse", "refs/heads/main").stdout.strip() == start_head
    assert _git(work, "show", "HEAD:part1.py").stdout == "a = 1\n"
    assert _git(work, "show", "HEAD:parser.py").stdout == "x = 1\n"
    assert "Parser fixed; CLI wiring remains." in (artifacts / "issue-comment.md").read_text(encoding="utf-8")
    assert "`in-progress`" in (artifacts / "summary.md").read_text(encoding="utf-8")


def test_execute_worker_rejects_non_fast_forward_amend_and_recovers_on_continuation(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    start_head = _git(work, "rev-parse", "HEAD").stdout.strip()
    attempt_num = 0

    def run_turn(
        cwd: Path,
        _env: Mapping[str, str],
        _model: str,
        _mode: SessionStepMode,
        prompt: str,
        _timeout: int,
    ) -> AgentTurnResult:
        nonlocal attempt_num
        attempt_num += 1
        if attempt_num == 1:
            (cwd / "README.md").write_text("# Amended\n", encoding="utf-8")
            _git(cwd, "add", "README.md")
            _git(cwd, "commit", "-q", "--amend", "-m", "amended initial")
            return AgentTurnResult(exit_code=0, stdout="amended", stderr="")
        assert start_head in prompt and "no longer an ancestor" in prompt
        _git(cwd, "reset", "-q", "--hard", start_head)
        (cwd / "forward.py").write_text("ok = 2\n", encoding="utf-8")
        _git(cwd, "add", "forward.py")
        _git(cwd, "commit", "-qm", "feat: forward commit")
        _write_report(prompt, "complete", "Forward commit delivered.")
        return AgentTurnResult(exit_code=0, stdout="repaired", stderr="")

    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 8, "title": "Forward", "html_url": "https://github.com/dzackgarza/example/issues/8"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#8\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=run_turn,
        comment_issue=_unexpected_comment,
        close_issue=_unexpected_close,
    )
    artifacts = tmp_path / "artifacts"
    execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 2, 60, "local", artifacts), backend, os.environ, target=work)

    records = [json.loads(line) for line in (artifacts / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(item["attempt"], item["outcome"]) for item in records] == [(1, "non_fast_forward"), (2, "committed")]
    _git(work, "merge-base", "--is-ancestor", start_head, "HEAD")
    assert _git(origin, "rev-parse", "refs/heads/main").stdout.strip() == start_head


def test_execute_worker_exhaustion_and_push_failure_fail_loud_with_artifacts(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    start_head = _git(work, "rev-parse", "HEAD").stdout.strip()
    def partial_work(cwd: Path, _env: Mapping[str, str], _m: str, mode: SessionStepMode, _p: str, _t: int) -> AgentTurnResult:
        if mode == "initial":
            return AgentTurnResult(0, "thinking", "")
        (cwd / "partial.py").write_text("partial = 1\n", encoding="utf-8")
        _git(cwd, "add", "partial.py")
        _git(cwd, "commit", "-qm", "wip: partial")
        (cwd / "README.md").write_text("# Target\nunfinished edit\n", encoding="utf-8")
        return AgentTurnResult(124, "", "timed out")

    idle_backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 7, "title": "Idle", "html_url": "https://github.com/dzackgarza/example/issues/7"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#7\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=partial_work,
        comment_issue=_unexpected_comment,
        close_issue=_unexpected_close,
    )
    exhausted_dir = tmp_path / "exhausted-artifacts"
    with pytest.raises(SystemExit) as exc_exhausted:
        execute_worker(
            WorkerConfig("dzackgarza/example", "main", "auto", 2, 60, "push", exhausted_dir),
            idle_backend,
            os.environ | {"GH_TOKEN": "ghs_placeholder"},
            target=work,
        )
    assert exc_exhausted.value.code == 1
    assert _git(origin, "rev-parse", "refs/heads/main").stdout.strip() == start_head
    exhausted_records = [json.loads(line) for line in (exhausted_dir / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [item["outcome"] for item in exhausted_records] == ["no_commit", "agent_failed"]
    assert "+partial = 1" in (exhausted_dir / "changes.patch").read_text(encoding="utf-8")
    assert "+unfinished edit" in (exhausted_dir / "worktree.diff").read_text(encoding="utf-8")
    assert f"{start_head[:7]}.." in (exhausted_dir / "summary.md").read_text(encoding="utf-8")
    _git(work, "commit", "-qam", "test: settle partial work")

    _git(work, "remote", "set-url", "origin", str(tmp_path / "missing-origin.git"))

    def commit_once(cwd: Path, _env: Mapping[str, str], _m: str, _mode: SessionStepMode, prompt: str, _t: int) -> AgentTurnResult:
        (cwd / "fixed.py").write_text("ok = 1\n", encoding="utf-8")
        _git(cwd, "add", "fixed.py")
        _git(cwd, "commit", "-qm", "fix: issue 19")
        _write_report(prompt, "complete", "Fixed issue 19.")
        return AgentTurnResult(0, "committed", "")

    push_fail_backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 19, "title": "Push fail", "html_url": "https://github.com/dzackgarza/example/issues/19"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#19\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=commit_once,
        comment_issue=_unexpected_comment,
        close_issue=_unexpected_close,
    )
    push_fail_dir = tmp_path / "push-fail-artifacts"
    with pytest.raises(SystemExit) as exc_push:
        execute_worker(
            WorkerConfig("dzackgarza/example", "main", "auto", 2, 60, "push", push_fail_dir),
            push_fail_backend,
            os.environ | {"GH_TOKEN": "ghs_placeholder"},
            target=work,
        )
    assert exc_push.value.code == 1
    assert "+ok = 1" in (push_fail_dir / "changes.patch").read_text(encoding="utf-8")
    assert "git push failed" in (push_fail_dir / "summary.md").read_text(encoding="utf-8")


def test_execute_worker_empty_queue_exits_cleanly_without_running_turns(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: "{}",
        fetch_empty_status=lambda _r, _c, _e: "No ready work units found. Blocked open work units:\n  #9 Blocked item\n",
        fetch_work_package=_unexpected_repo_call,
        list_models=_unexpected_models_call,
        run_turn=_unexpected_turn_call,
        comment_issue=_unexpected_comment,
        close_issue=_unexpected_close,
    )
    artifacts = tmp_path / "artifacts"
    execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 3, 60, "local", artifacts), backend, os.environ, target=work)
    assert json.loads((artifacts / "selected-issue.json").read_text(encoding="utf-8")) == {"status": "empty"}
    assert "No ready work units found" in (artifacts / "summary.md").read_text(encoding="utf-8")


def test_runner_just_recipe_writes_a_crash_summary_when_the_worker_dies_before_one(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    artifacts = tmp_path / "artifacts"
    step_summary = tmp_path / "step-summary.md"
    env = os.environ | {
        "GITHUB_WORKSPACE": str(work),
        "GITHUB_REPOSITORY": "dzackgarza/example",
        "GITHUB_REF_NAME": "main",
        "GITHUB_STEP_SUMMARY": str(step_summary),
        "WORKER_ARTIFACT_DIR": str(artifacts),
        "WORKER_MODEL": "auto",
        "WORKER_MAX_ATTEMPTS": "not-a-number",
        "WORKER_TURN_TIMEOUT_SECONDS": "60",
        "WORKER_PUBLISH_MODE": "local",
    }
    result = subprocess.run(
        ["just", "-f", str(ROOT / "ci" / "runner.just"), "run-itree-worker"],
        cwd=work,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    summary = (artifacts / "summary.md").read_text(encoding="utf-8")
    assert f"status {result.returncode}" in summary
    assert "not-a-number" in summary
    assert step_summary.read_text(encoding="utf-8") == summary


def test_push_requires_gh_token_before_any_turn_and_authenticates_only_the_push(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    backend = WorkerBackend(
        fetch_next_json=_unexpected_repo_call,
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=_unexpected_repo_call,
        list_models=_unexpected_models_call,
        run_turn=_unexpected_turn_call,
        comment_issue=_unexpected_comment,
        close_issue=_unexpected_close,
    )
    artifacts = tmp_path / "artifacts"
    base_env = {key: value for key, value in os.environ.items() if key not in {"GH_TOKEN", "GITHUB_TOKEN"}}
    with pytest.raises(SystemExit) as missing_token:
        execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 3, 60, "push", artifacts), backend, base_env, target=work)
    assert missing_token.value.code == 1
    assert "GH_TOKEN" in (artifacts / "summary.md").read_text(encoding="utf-8")

    token = f"ghs_{secrets.token_hex(8)}"
    header = subprocess.run(
        ["git", "-C", str(work), "config", "--get", "http.https://github.com/.extraheader"],
        env=_push_env(os.environ | {"GH_TOKEN": token}),
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()
    scheme, encoded = header.removeprefix("AUTHORIZATION: ").split(" ")
    assert scheme == "basic"
    assert base64.b64decode(encoded).decode() == f"x-access-token:{token}"


@pytest.mark.parametrize(
    ("max_attempts", "turn_timeout_seconds", "accepted"),
    [(3, 900, True), (6, 900, True), (7, 900, False), (1, 7200, False)],
)
def test_reusable_workflow_rejects_turn_budgets_beyond_the_job_timeout(
    max_attempts: int,
    turn_timeout_seconds: int,
    accepted: bool,
) -> None:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "_opencode.yml").read_text(encoding="utf-8"))
    step = next(item for item in workflow["jobs"]["work"]["steps"] if item.get("name") == "Validate inputs")
    env = os.environ | {
        "WORKER_PROFILE": "python",
        "WORKER_INFRA_REF": "main",
        "WORKER_SETUP_RECIPE": "",
        "WORKER_PUBLISH_MODE": "push",
        "WORKER_MAX_ATTEMPTS": str(max_attempts),
        "WORKER_TURN_TIMEOUT_SECONDS": str(turn_timeout_seconds),
        "WORKER_MODEL": "auto",
    }
    result = subprocess.run(["bash", "-e", "-c", step["run"]], env=env, text=True, capture_output=True, check=False)
    assert (result.returncode == 0) is accepted
    assert TURN_BUDGET_SECONDS < workflow["jobs"]["work"]["timeout-minutes"] * 60


def test_execute_worker_rejects_turn_budget_and_artifact_dir_inside_the_checkout(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    backend = WorkerBackend(
        fetch_next_json=_unexpected_repo_call,
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=_unexpected_repo_call,
        list_models=_unexpected_models_call,
        run_turn=_unexpected_turn_call,
        comment_issue=_unexpected_comment,
        close_issue=_unexpected_close,
    )
    with pytest.raises(SystemExit) as over_budget:
        execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 10, 900, "push", tmp_path / "a"), backend, os.environ, target=work)
    assert over_budget.value.code == 1
    with pytest.raises(SystemExit) as inside:
        execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 3, 60, "push", work / "artifacts"), backend, os.environ, target=work)
    assert inside.value.code == 1
    assert _git(work, "status", "--porcelain", "--untracked-files=all").stdout == ""


def test_execute_worker_pushes_and_keeps_the_patch_of_a_non_utf8_commit(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    latin1 = "café résumé\n".encode("latin-1")

    def commit_latin1(cwd: Path, _env: Mapping[str, str], _m: str, _mode: SessionStepMode, prompt: str, _t: int) -> AgentTurnResult:
        (cwd / "refs.bib").write_bytes(latin1)
        _git(cwd, "add", "refs.bib")
        _git(cwd, "commit", "-qm", "feat: add latin-1 bibliography")
        _write_report(prompt, "complete", "Bibliography added.")
        return AgentTurnResult(0, "committed", "")

    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 30, "title": "Bib", "html_url": "https://github.com/dzackgarza/example/issues/30"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#30\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=commit_latin1,
        comment_issue=lambda _i, _b, _e: None,
        close_issue=lambda _i, _e: None,
    )
    artifacts = tmp_path / "artifacts"
    execute_worker(
        WorkerConfig("dzackgarza/example", "main", "auto", 1, 60, "push", artifacts),
        backend,
        os.environ | {"GH_TOKEN": "ghs_placeholder"},
        target=work,
    )

    assert _git(origin, "rev-parse", "refs/heads/main").stdout == _git(work, "rev-parse", "HEAD").stdout
    assert b"+" + latin1 in (artifacts / "changes.patch").read_bytes()


def test_committed_turn_without_issue_report_is_continued_until_reported(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    prompts: list[str] = []

    def run_turn(cwd: Path, _env: Mapping[str, str], _m: str, _mode: SessionStepMode, prompt: str, _t: int) -> AgentTurnResult:
        prompts.append(prompt)
        if len(prompts) == 1:
            (cwd / "feature.py").write_text("feature = 1\n", encoding="utf-8")
            _git(cwd, "add", "feature.py")
            _git(cwd, "commit", "-qm", "feat: feature")
            return AgentTurnResult(0, "committed without report", "")
        _write_report(prompt, "complete", "Feature delivered and verified.")
        return AgentTurnResult(0, "reported", "")

    calls: list[tuple[str, int]] = []
    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 41, "title": "Feature", "html_url": "https://github.com/dzackgarza/example/issues/41"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#41\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=run_turn,
        comment_issue=lambda issue, _body, _export: calls.append(("comment", issue.number)),
        close_issue=lambda issue, _export: calls.append(("close", issue.number)),
    )
    artifacts = tmp_path / "artifacts"
    execute_worker(
        WorkerConfig("dzackgarza/example", "main", "auto", 2, 60, "push", artifacts),
        backend,
        os.environ | {"GH_TOKEN": "ghs_placeholder"},
        target=work,
    )

    records = [json.loads(line) for line in (artifacts / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(item["attempt"], item["outcome"]) for item in records] == [(1, "missing_report"), (2, "committed")]
    assert "no report file was written" in prompts[1]
    assert calls == [("comment", 41), ("close", 41)]


def test_in_progress_report_is_commented_on_the_issue_but_does_not_close_it(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout

    def run_turn(cwd: Path, _env: Mapping[str, str], _m: str, _mode: SessionStepMode, prompt: str, _t: int) -> AgentTurnResult:
        (cwd / "step.py").write_text("step = 1\n", encoding="utf-8")
        _git(cwd, "add", "step.py")
        _git(cwd, "commit", "-qm", "feat: first step")
        _write_report(prompt, "in-progress", "First step pushed; second step remains.")
        return AgentTurnResult(0, "reported", "")

    calls: list[tuple[str, int, str]] = []
    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 52, "title": "Steps", "html_url": "https://github.com/dzackgarza/example/issues/52"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#52\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=run_turn,
        comment_issue=lambda issue, body, _export: calls.append(("comment", issue.number, body.read_text(encoding="utf-8"))),
        close_issue=lambda issue, _export: calls.append(("close", issue.number, "")),
    )
    artifacts = tmp_path / "artifacts"
    execute_worker(
        WorkerConfig("dzackgarza/example", "main", "auto", 1, 60, "push", artifacts),
        backend,
        os.environ | {"GH_TOKEN": "ghs_placeholder"},
        target=work,
    )

    (call, number, body), = calls
    assert (call, number) == ("comment", 52)
    assert "First step pushed; second step remains." in body
    assert _git(origin, "rev-parse", "refs/heads/main").stdout == _git(work, "rev-parse", "HEAD").stdout


def test_exhausted_run_keeps_no_secret_in_the_issue_report(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    api_key = f"sk-{secrets.token_hex(12)}"

    def timed_out(_cwd: Path, env: Mapping[str, str], _m: str, _mode: SessionStepMode, prompt: str, _t: int) -> AgentTurnResult:
        _write_report(prompt, "in-progress", f"Work in progress with key {env['OPENCODE_API_KEY']}.")
        return AgentTurnResult(124, "", "timed out")

    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 60, "title": "Timeout", "html_url": "https://github.com/dzackgarza/example/issues/60"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#60\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=timed_out,
        comment_issue=_unexpected_comment,
        close_issue=_unexpected_close,
    )
    artifacts = tmp_path / "artifacts"
    with pytest.raises(SystemExit):
        execute_worker(
            WorkerConfig("dzackgarza/example", "main", "auto", 1, 60, "local", artifacts),
            backend,
            os.environ | {"OPENCODE_API_KEY": api_key},
            target=work,
        )

    assert "Work in progress with key ***." in (artifacts / "issue-report.md").read_text(encoding="utf-8")
    assert all(api_key not in path.read_text(encoding="utf-8", errors="replace") for path in artifacts.iterdir())
