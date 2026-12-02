from collections.abc import Mapping
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

import pytest
from pydantic import ValidationError

from ai_review_ci.opencode_itree import (
    AgentTurnResult,
    ArtifactExportContext,
    EmptyQueue,
    SelectedIssue,
    SessionStepMode,
    TurnAgentFailed,
    TurnCommitted,
    TurnDirtyTree,
    TurnNoCommit,
    TurnNonFastForward,
    WorkerBackend,
    WorkerConfig,
    _sanitized_env,
    build_continuation_prompt,
    build_initial_prompt,
    classify_worktree,
    cli_worker_backend,
    execute_worker,
    load_prompt_templates,
    opencode_run_command,
    parse_next_issue,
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
    rendered = build_initial_prompt(issue, work_package, templates)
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


def test_classify_worktree_and_continuation_prompts_cover_all_five_states() -> None:
    templates = load_prompt_templates()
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

    assert "status 124" in build_continuation_prompt(issue, failed, templates, start_head="aaa", attempt=2, max_attempts=3)
    assert "no longer an ancestor" in build_continuation_prompt(issue, diverged, templates, start_head="aaa", attempt=2, max_attempts=3)
    assert "scratch.txt" in build_continuation_prompt(issue, dirty, templates, start_head="aaa", attempt=2, max_attempts=3)
    assert "zero commits" in build_continuation_prompt(issue, no_commit, templates, start_head="aaa", attempt=2, max_attempts=3)


def test_real_opencode_models_standalone_resolves_free_model_without_credentials(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    staging = tmp_path / "staging"
    staging.mkdir()
    artifacts = tmp_path / "artifacts"
    clean_env = _sanitized_env(os.environ | {"HOME": str(home), "OPENCODE_API_KEY": "   "})
    assert "OPENCODE_API_KEY" not in clean_env
    export = ArtifactExportContext(staging=staging, artifact_dir=artifacts, env=clean_env, heading="Model check")

    catalog = cli_worker_backend().list_models(tmp_path, export)
    chosen = select_staged_model("auto", catalog, export)
    assert chosen.startswith("opencode/")
    assert chosen in {line.strip() for line in catalog.splitlines() if line.strip()}

    with pytest.raises(SystemExit) as excinfo:
        select_staged_model("opencode/nonexistent-model-xyzzy", catalog, export)
    assert excinfo.value.code == 1
    assert "not in available models" in capsys.readouterr().err
    assert "not in available models" in (artifacts / "summary.md").read_text(encoding="utf-8")


def test_real_opencode_run_cli_accepts_every_worker_flag() -> None:
    initial_cmd = opencode_run_command("opencode/big-pickle", "initial", 900)
    continue_cmd = opencode_run_command("opencode/big-pickle", "continue", 900)
    assert initial_cmd == (
        "timeout",
        "--kill-after=10",
        "900",
        "opencode",
        "run",
        "--standalone",
        "--auto",
        "--model",
        "opencode/big-pickle",
    )
    assert continue_cmd == (*initial_cmd, "--continue")
    help_proc = subprocess.run(["opencode", "run", "--help"], text=True, capture_output=True, check=True)
    opencode_flags = {arg for arg in continue_cmd[continue_cmd.index("run") + 1 :] if arg.startswith("--")}
    for flag in opencode_flags:
        assert flag in help_proc.stdout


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


@pytest.mark.gh_boundary
def test_real_itree_next_json_parses_live_repository_queue(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    export = ArtifactExportContext(
        staging=staging,
        artifact_dir=tmp_path / "artifacts",
        env=_sanitized_env(os.environ),
        heading="Live check",
    )
    raw = cli_worker_backend().fetch_next_json("dzackgarza/ai-review-ci", ROOT, export)
    parsed = parse_next_issue("dzackgarza/ai-review-ci", raw)
    assert isinstance(parsed, (EmptyQueue, SelectedIssue))


def test_gh_boundary_opencode_itree_tests_are_deselected_by_default_and_marker_selectable() -> None:
    default_collect = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests/test_opencode_itree.py"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    marker_collect = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "gh_boundary", "tests/test_opencode_itree.py"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert "test_real_itree_next_json_parses_live_repository_queue" not in default_collect.stdout
    assert "test_real_itree_next_json_parses_live_repository_queue" in marker_collect.stdout


def test_execute_worker_embeds_work_package_commits_and_pushes_to_origin(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    token = secrets.token_hex(8)
    issue_url = "https://github.com/dzackgarza/example/issues/245"
    work_package = f"# Work package: dzackgarza/example#245\nREQUIRED_TOKEN={token}\n#### Comment id=91\nDeliver {token}."

    def run_turn(
        cwd: Path,
        env: Mapping[str, str],
        _model: str,
        mode: SessionStepMode,
        prompt: str,
        _timeout: int,
    ) -> AgentTurnResult:
        assert "OPENCODE_API_KEY" not in env
        assert mode == "initial"
        marker = [line.split("=", 1)[1] for line in prompt.splitlines() if line.startswith("REQUIRED_TOKEN=")][0]
        (cwd / "delivered.txt").write_text(f"{marker}\n", encoding="utf-8")
        _git(cwd, "add", "delivered.txt")
        _git(cwd, "commit", "-qm", f"feat: deliver {marker}")
        return AgentTurnResult(exit_code=0, stdout="committed", stderr="")

    backend = WorkerBackend(
        fetch_next_json=lambda _repo, _cwd, _exp: json.dumps({"number": 245, "title": f"Deliver {token}", "html_url": issue_url}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _cwd, _exp: work_package,
        list_models=lambda _cwd, _exp: "ollama/qwen3.5:cloud\nopencode/big-pickle\nopencode/deepseek-v4.1-flash-free\n",
        run_turn=run_turn,
    )
    artifacts = tmp_path / "artifacts"
    summary_file = tmp_path / "step-summary.md"
    config = WorkerConfig("dzackgarza/example", "main", "auto", 3, 120, "push", artifacts)
    execute_worker(
        config,
        backend,
        os.environ | {"OPENCODE_API_KEY": "", "GITHUB_STEP_SUMMARY": str(summary_file)},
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
        return AgentTurnResult(exit_code=0, stdout="done", stderr="")

    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 12, "title": "Fix parser", "html_url": "https://github.com/dzackgarza/example/issues/12"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#12\n",
        list_models=lambda _c, _e: "opencode/deepseek-v4.1-flash-free\n",
        run_turn=run_turn,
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
        return AgentTurnResult(exit_code=0, stdout="repaired", stderr="")

    backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 8, "title": "Forward", "html_url": "https://github.com/dzackgarza/example/issues/8"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#8\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=run_turn,
    )
    artifacts = tmp_path / "artifacts"
    execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 2, 60, "push", artifacts), backend, os.environ, target=work)

    records = [json.loads(line) for line in (artifacts / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(item["attempt"], item["outcome"]) for item in records] == [(1, "non_fast_forward"), (2, "committed")]
    _git(origin, "merge-base", "--is-ancestor", start_head, "refs/heads/main")


def test_execute_worker_exhaustion_and_push_failure_fail_loud_with_artifacts(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    start_head = _git(work, "rev-parse", "HEAD").stdout.strip()
    idle_backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 7, "title": "Idle", "html_url": "https://github.com/dzackgarza/example/issues/7"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#7\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=lambda _c, _env, _m, _mode, _p, _t: AgentTurnResult(0, "thinking", ""),
    )
    exhausted_dir = tmp_path / "exhausted-artifacts"
    with pytest.raises(SystemExit) as exc_exhausted:
        execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 2, 60, "push", exhausted_dir), idle_backend, os.environ, target=work)
    assert exc_exhausted.value.code == 1
    assert _git(origin, "rev-parse", "refs/heads/main").stdout.strip() == start_head
    exhausted_records = [json.loads(line) for line in (exhausted_dir / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [item["outcome"] for item in exhausted_records] == ["no_commit", "no_commit"]

    _git(work, "remote", "set-url", "origin", str(tmp_path / "missing-origin.git"))

    def commit_once(cwd: Path, _env: Mapping[str, str], _m: str, _mode: SessionStepMode, _p: str, _t: int) -> AgentTurnResult:
        (cwd / "fixed.py").write_text("ok = 1\n", encoding="utf-8")
        _git(cwd, "add", "fixed.py")
        _git(cwd, "commit", "-qm", "fix: issue 19")
        return AgentTurnResult(0, "committed", "")

    push_fail_backend = WorkerBackend(
        fetch_next_json=lambda _r, _c, _e: json.dumps({"number": 19, "title": "Push fail", "html_url": "https://github.com/dzackgarza/example/issues/19"}),
        fetch_empty_status=_unexpected_repo_call,
        fetch_work_package=lambda _ref, _c, _e: "# Work package: dzackgarza/example#19\n",
        list_models=lambda _c, _e: "opencode/big-pickle\n",
        run_turn=commit_once,
    )
    push_fail_dir = tmp_path / "push-fail-artifacts"
    with pytest.raises(SystemExit) as exc_push:
        execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 2, 60, "push", push_fail_dir), push_fail_backend, os.environ, target=work)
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
    )
    artifacts = tmp_path / "artifacts"
    execute_worker(WorkerConfig("dzackgarza/example", "main", "auto", 3, 60, "push", artifacts), backend, os.environ, target=work)
    assert json.loads((artifacts / "selected-issue.json").read_text(encoding="utf-8")) == {"status": "empty"}
    assert "No ready work units found" in (artifacts / "summary.md").read_text(encoding="utf-8")
