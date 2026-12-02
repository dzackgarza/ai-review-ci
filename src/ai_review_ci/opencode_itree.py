import base64
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib
from typing import Literal, NoReturn, assert_never

from pydantic import BaseModel, ConfigDict, Field

PublishMode = Literal["push", "local"]
SessionStepMode = Literal["initial", "continue"]
AncestryState = Literal["ancestor", "diverged"]
AttemptOutcome = Literal["committed", "agent_failed", "non_fast_forward", "dirty_tree", "no_commit", "missing_report"]
ISSUE_REPORT_NAME = "issue-report.md"

SECRET_ENV_NAMES = ("GH_TOKEN", "GITHUB_TOKEN", "OPENCODE_API_KEY")
AGENT_EXCLUDED_ENV_NAMES = ("GH_TOKEN", "GITHUB_TOKEN", "VIRTUAL_ENV")
TURN_BUDGET_SECONDS = 5400
REPO_SLUG_PATTERN = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
BRANCH_NAME_PATTERN = re.compile(r"^[A-Za-z0-9._/-]+$")


class InitialPromptSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template: str = Field(min_length=1)


class ContinuationPromptSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template: str = Field(min_length=1)
    reason_agent_failed: str = Field(min_length=1)
    reason_non_fast_forward: str = Field(min_length=1)
    reason_no_commit: str = Field(min_length=1)
    reason_dirty_tree: str = Field(min_length=1)
    reason_missing_report: str = Field(min_length=1)


class SummaryPromptSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    committed: str = Field(min_length=1)
    exhausted: str = Field(min_length=1)
    empty_queue: str = Field(min_length=1)
    issue_comment: str = Field(min_length=1)


class PromptTemplates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    initial: InitialPromptSection
    continuation: ContinuationPromptSection
    summaries: SummaryPromptSection


class NextIssuePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    number: int = Field(ge=1)
    title: str = Field(min_length=1)
    html_url: str = Field(min_length=1)


@dataclass(frozen=True)
class EmptyQueue:
    pass


@dataclass(frozen=True)
class SelectedIssue:
    repo: str
    number: int
    title: str
    html_url: str


QueueSelection = EmptyQueue | SelectedIssue


@dataclass(frozen=True)
class TurnCommitted:
    head: str
    commit_count: int


@dataclass(frozen=True)
class TurnAgentFailed:
    head: str
    exit_code: int
    status_lines: tuple[str, ...]


@dataclass(frozen=True)
class TurnNonFastForward:
    head: str
    start_head: str


@dataclass(frozen=True)
class TurnDirtyTree:
    head: str
    status_lines: tuple[str, ...]


@dataclass(frozen=True)
class TurnNoCommit:
    head: str


@dataclass(frozen=True)
class TurnMissingReport:
    head: str
    reason: str


@dataclass(frozen=True)
class ReportComplete:
    comment: str


@dataclass(frozen=True)
class ReportInProgress:
    comment: str


@dataclass(frozen=True)
class ReportMissing:
    reason: str


IssueReport = ReportComplete | ReportInProgress
ReportReading = IssueReport | ReportMissing


@dataclass(frozen=True)
class TurnReported:
    head: str
    commit_count: int
    report: IssueReport


IncompleteTurn = TurnAgentFailed | TurnNonFastForward | TurnDirtyTree | TurnNoCommit | TurnMissingReport
TurnVerification = TurnCommitted | TurnAgentFailed | TurnNonFastForward | TurnDirtyTree | TurnNoCommit


@dataclass(frozen=True)
class AttemptRecord:
    attempt: int
    mode: SessionStepMode
    exit_code: int
    head: str
    outcome: AttemptOutcome


@dataclass(frozen=True)
class WorkerConfig:
    repo: str
    branch: str
    model: str
    max_attempts: int
    turn_timeout_seconds: int
    publish_mode: PublishMode
    artifact_dir: Path


@dataclass(frozen=True)
class ArtifactExportContext:
    artifact_dir: Path
    env: Mapping[str, str]
    heading: str


@dataclass(frozen=True)
class AgentTurnResult:
    exit_code: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class WorkerBackend:
    fetch_next_json: Callable[[str, Path, ArtifactExportContext], str]
    fetch_empty_status: Callable[[str, Path, ArtifactExportContext], str]
    fetch_work_package: Callable[[str, Path, ArtifactExportContext], str]
    list_models: Callable[[Path, ArtifactExportContext], str]
    run_turn: Callable[[Path, Mapping[str, str], str, SessionStepMode, str, int], AgentTurnResult]
    comment_issue: Callable[[SelectedIssue, Path, ArtifactExportContext], None]
    close_issue: Callable[[SelectedIssue, ArtifactExportContext], None]


def load_prompt_templates() -> PromptTemplates:
    raw_toml = (files("ai_review_ci") / "templates" / "opencode_itree_prompts.toml").read_text(encoding="utf-8")
    return PromptTemplates.model_validate(tomllib.loads(raw_toml))


def _fail(message: str) -> NoReturn:
    print(f"FATAL: {message}", file=sys.stderr)
    sys.exit(1)


def _write_summary(export: ArtifactExportContext, summary: str) -> None:
    (export.artifact_dir / "summary.md").write_text(summary, encoding="utf-8")
    if "GITHUB_STEP_SUMMARY" in export.env and export.env["GITHUB_STEP_SUMMARY"].strip():
        step_summary = Path(export.env["GITHUB_STEP_SUMMARY"])
        step_summary.parent.mkdir(parents=True, exist_ok=True)
        with step_summary.open("a", encoding="utf-8") as handle:
            handle.write(summary)


def _fail_staged(message: str, export: ArtifactExportContext) -> NoReturn:
    _write_summary(export, f"## {export.heading}\n\nFATAL: {message}\n")
    _fail(message)


def _without_blank_api_key(base_env: Mapping[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in base_env.items()
        if not (key == "OPENCODE_API_KEY" and value.strip() == "")
    }


def _sanitized_env(base_env: Mapping[str, str]) -> dict[str, str]:
    cleaned = _without_blank_api_key(base_env)
    cleaned["PATH"] = f"{Path(sys.prefix) / 'bin'}:{base_env['PATH']}"
    return cleaned


def agent_env(base_env: Mapping[str, str]) -> dict[str, str]:
    worker_bin = (Path(sys.prefix) / "bin").resolve()
    cleaned = {
        key: value
        for key, value in _without_blank_api_key(base_env).items()
        if key not in AGENT_EXCLUDED_ENV_NAMES
    }
    cleaned["PATH"] = ":".join(
        entry for entry in base_env["PATH"].split(":") if Path(entry).resolve() != worker_bin
    )
    return cleaned


def _push_env(env: Mapping[str, str]) -> dict[str, str]:
    credential = base64.b64encode(f"x-access-token:{env['GH_TOKEN']}".encode()).decode()
    return dict(env) | {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {credential}",
    }


def _run_checked(args: list[str], cwd: Path, env: Mapping[str, str], label: str) -> str:
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr.strip() or result.stdout.strip()).splitlines()
        summary = detail[0] if detail else f"exit {result.returncode}"
        _fail(f"{label} failed (exit {result.returncode}): {summary}")
    return result.stdout


def _run_staged_checked(args: list[str], cwd: Path, export: ArtifactExportContext, label: str) -> str:
    if shutil.which(args[0], path=export.env["PATH"]) is None:
        _fail_staged(f"{label} failed: executable {args[0]!r} not found on PATH", export)
    result = subprocess.run(args, cwd=cwd, env=export.env, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr.strip() or result.stdout.strip()).splitlines()
        summary = detail[0] if detail else f"exit {result.returncode}"
        _fail_staged(f"{label} failed (exit {result.returncode}): {summary}", export)
    return result.stdout


def parse_next_issue(repo: str, raw_json: str) -> QueueSelection:
    stripped = raw_json.strip()
    if stripped == "{}":
        return EmptyQueue()
    payload = NextIssuePayload.model_validate_json(stripped)
    return SelectedIssue(
        repo=repo,
        number=payload.number,
        title=payload.title,
        html_url=payload.html_url,
    )


def _nonempty_lines(text: str) -> list[str]:
    return list(filter(None, map(str.strip, text.splitlines())))


def _catalog_env(requested_model: str, env: Mapping[str, str]) -> dict[str, str]:
    if requested_model != "auto":
        return dict(env)
    return {key: value for key, value in env.items() if key != "OPENCODE_API_KEY"}


def select_staged_model(requested_model: str, catalog_stdout: str, export: ArtifactExportContext) -> str:
    available = _nonempty_lines(catalog_stdout)
    if requested_model != "auto":
        if requested_model not in available:
            _fail_staged(f"requested OpenCode model {requested_model!r} is not in available models", export)
        return requested_model
    candidates = [item for item in available if item.startswith("opencode/")]
    if not candidates:
        _fail_staged("no free opencode/* model available in `opencode models --standalone`", export)
    return candidates[0]


def _classify_ancestor_worktree(
    start_head: str,
    current_head: str,
    commit_count: int,
    dirty: tuple[str, ...],
) -> TurnVerification:
    if dirty:
        return TurnDirtyTree(head=current_head, status_lines=dirty)
    if current_head == start_head or commit_count < 1:
        return TurnNoCommit(head=current_head)
    return TurnCommitted(head=current_head, commit_count=commit_count)


def classify_worktree(
    start_head: str,
    current_head: str,
    commit_count: int,
    porcelain_stdout: str,
    *,
    exit_code: int,
    ancestry: AncestryState,
) -> TurnVerification:
    dirty = tuple(filter(bool, porcelain_stdout.splitlines()))
    if exit_code != 0:
        return TurnAgentFailed(head=current_head, exit_code=exit_code, status_lines=dirty)
    match ancestry:
        case "diverged":
            return TurnNonFastForward(head=current_head, start_head=start_head)
        case "ancestor":
            return _classify_ancestor_worktree(start_head, current_head, commit_count, dirty)
        case _ as unreachable:
            assert_never(unreachable)


def opencode_run_command(model: str, mode: SessionStepMode, turn_timeout_seconds: int) -> tuple[str, ...]:
    base = (
        "timeout",
        "--kill-after=10",
        str(turn_timeout_seconds),
        "opencode",
        "run",
        "--standalone",
        "--auto",
        "--model",
        model,
    )
    match mode:
        case "initial":
            return base
        case "continue":
            return (*base, "--continue")
        case _ as unreachable:
            assert_never(unreachable)


def build_initial_prompt(issue: SelectedIssue, work_package: str, templates: PromptTemplates, report_path: Path) -> str:
    issue_ref = f"{issue.repo}#{issue.number}"
    return templates.initial.template.format(
        issue_ref=issue_ref,
        repo=issue.repo,
        title=issue.title,
        html_url=issue.html_url,
        report_path=report_path,
        work_package=work_package.rstrip(),
    )


def parse_issue_report(text: str) -> ReportReading:
    status, _, comment = text.partition("\n")
    body = comment.strip()
    if not body:
        return ReportMissing("the report has no progress comment after its status line")
    match status.strip():
        case "complete":
            return ReportComplete(body)
        case "in-progress":
            return ReportInProgress(body)
        case other:
            return ReportMissing(f"the first line must be `complete` or `in-progress` (got {other!r})")


def read_issue_report(report_path: Path) -> ReportReading:
    if not report_path.is_file():
        return ReportMissing("no report file was written")
    return parse_issue_report(report_path.read_text(encoding="utf-8", errors="replace"))


def _dirty_suffix(status_lines: tuple[str, ...]) -> str:
    if not status_lines:
        return ""
    joined = "\n".join(f"  {line}" for line in status_lines)
    return f"\nRemaining working-tree entries:\n{joined}"


def _continuation_reason(
    incomplete: IncompleteTurn,
    templates: PromptTemplates,
    previous_attempt: int,
    max_attempts: int,
) -> str:
    section = templates.continuation
    match incomplete:
        case TurnAgentFailed(head=head, exit_code=code, status_lines=lines):
            return section.reason_agent_failed.format(
                previous_attempt=previous_attempt,
                max_attempts=max_attempts,
                exit_code=code,
                head=head,
                dirty_suffix=_dirty_suffix(lines),
            )
        case TurnNonFastForward(head=head, start_head=start_head):
            return section.reason_non_fast_forward.format(
                previous_attempt=previous_attempt,
                max_attempts=max_attempts,
                start_head=start_head,
                head=head,
            )
        case TurnNoCommit(head=head):
            return section.reason_no_commit.format(
                previous_attempt=previous_attempt,
                max_attempts=max_attempts,
                head=head,
            )
        case TurnDirtyTree(status_lines=lines):
            entries = "\n".join(f"  {line}" for line in lines)
            return section.reason_dirty_tree.format(
                previous_attempt=previous_attempt,
                max_attempts=max_attempts,
                entries=entries,
            )
        case TurnMissingReport(reason=reason):
            return section.reason_missing_report.format(
                previous_attempt=previous_attempt,
                max_attempts=max_attempts,
                reason=reason,
            )
        case _ as unreachable:
            assert_never(unreachable)


def build_continuation_prompt(
    issue: SelectedIssue,
    incomplete: IncompleteTurn,
    templates: PromptTemplates,
    *,
    start_head: str,
    attempt: int,
    max_attempts: int,
    report_path: Path,
) -> str:
    issue_ref = f"{issue.repo}#{issue.number}"
    reason = _continuation_reason(incomplete, templates, attempt - 1, max_attempts)
    return templates.continuation.template.format(
        issue_ref=issue_ref,
        attempt=attempt,
        max_attempts=max_attempts,
        reason=reason,
        title=issue.title,
        start_head=start_head,
        report_path=report_path,
    )


def _attempt_outcome(incomplete: IncompleteTurn) -> AttemptOutcome:
    match incomplete:
        case TurnAgentFailed():
            return "agent_failed"
        case TurnNonFastForward():
            return "non_fast_forward"
        case TurnDirtyTree():
            return "dirty_tree"
        case TurnNoCommit():
            return "no_commit"
        case TurnMissingReport():
            return "missing_report"
        case _ as unreachable:
            assert_never(unreachable)


def _check_ancestry(target: Path, start_head: str, current_head: str, export: ArtifactExportContext) -> AncestryState:
    proc = subprocess.run(
        ["git", "merge-base", "--is-ancestor", start_head, current_head],
        cwd=target,
        env=export.env,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode == 0:
        return "ancestor"
    if proc.returncode == 1:
        return "diverged"
    _fail_staged(f"git merge-base failed (exit {proc.returncode}): {proc.stderr.strip()}", export)


def _inspect_worktree(
    target: Path,
    start_head: str,
    exit_code: int,
    export: ArtifactExportContext,
) -> TurnVerification:
    current_head = _run_staged_checked(["git", "rev-parse", "HEAD"], target, export, "git rev-parse HEAD").strip()
    ancestry = _check_ancestry(target, start_head, current_head, export)
    count_raw = _run_staged_checked(
        ["git", "rev-list", "--count", f"{start_head}..HEAD"],
        target,
        export,
        "git rev-list",
    ).strip()
    porcelain = _run_staged_checked(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        target,
        export,
        "git status",
    )
    return classify_worktree(
        start_head,
        current_head,
        int(count_raw),
        porcelain,
        exit_code=exit_code,
        ancestry=ancestry,
    )


def redact_secrets(text: str, env: Mapping[str, str]) -> str:
    secret_values = [env[name] for name in SECRET_ENV_NAMES if name in env and env[name].strip()]
    for value in secret_values:
        text = text.replace(value, "***")
    return text


def _cli_run_turn(
    target: Path,
    env: Mapping[str, str],
    model: str,
    mode: SessionStepMode,
    prompt: str,
    turn_timeout_seconds: int,
) -> AgentTurnResult:
    cmd = list(opencode_run_command(model, mode, turn_timeout_seconds))
    proc = subprocess.run(
        cmd,
        cwd=target,
        env=env,
        input=prompt,
        text=True,
        errors="replace",
        capture_output=True,
        check=False,
    )
    return AgentTurnResult(exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)


def _cli_comment_issue(issue: SelectedIssue, body_path: Path, export: ArtifactExportContext) -> None:
    _run_staged_checked(
        ["gh", "issue", "comment", str(issue.number), "--repo", issue.repo, "--body-file", str(body_path)],
        export.artifact_dir,
        export,
        "gh issue comment",
    )


def _cli_close_issue(issue: SelectedIssue, export: ArtifactExportContext) -> None:
    _run_staged_checked(
        ["gh", "issue", "close", str(issue.number), "--repo", issue.repo, "--reason", "completed"],
        export.artifact_dir,
        export,
        "gh issue close",
    )


def cli_worker_backend() -> WorkerBackend:
    return WorkerBackend(
        fetch_next_json=lambda repo, cwd, export: _run_staged_checked(
            ["itree", "next", "--json", repo], cwd, export, "itree next --json"
        ),
        fetch_empty_status=lambda repo, cwd, export: _run_staged_checked(
            ["itree", "next", repo], cwd, export, "itree next"
        ),
        fetch_work_package=lambda issue_ref, cwd, export: _run_staged_checked(
            ["itree", "work", issue_ref], cwd, export, "itree work"
        ),
        list_models=lambda cwd, export: _run_staged_checked(
            ["opencode", "models", "--standalone"], cwd, export, "opencode models"
        ),
        run_turn=_cli_run_turn,
        comment_issue=_cli_comment_issue,
        close_issue=_cli_close_issue,
    )


def _run_attempt(
    *,
    backend: WorkerBackend,
    target: Path,
    artifact_dir: Path,
    env: Mapping[str, str],
    secrets_env: Mapping[str, str],
    model: str,
    mode: SessionStepMode,
    attempt: int,
    prompt: str,
    turn_timeout_seconds: int,
) -> int:
    (artifact_dir / ISSUE_REPORT_NAME).unlink(missing_ok=True)
    (artifact_dir / f"prompt-attempt-{attempt}.md").write_text(prompt, encoding="utf-8")
    turn = backend.run_turn(target, env, model, mode, prompt, turn_timeout_seconds)
    log_text = (
        f"attempt={attempt} mode={mode} model={model} exit_code={turn.exit_code}\n"
        f"--- stdout ---\n{turn.stdout}\n--- stderr ---\n{turn.stderr}\n"
    )
    (artifact_dir / f"attempt-{attempt}.log").write_text(redact_secrets(log_text, secrets_env), encoding="utf-8")
    report_path = artifact_dir / ISSUE_REPORT_NAME
    if report_path.is_file():
        report_text = report_path.read_text(encoding="utf-8", errors="replace")
        report_path.write_text(redact_secrets(report_text, secrets_env), encoding="utf-8")
    return turn.exit_code


def _write_attempts_jsonl(artifact_dir: Path, records: list[AttemptRecord]) -> None:
    lines = [
        json.dumps(
            {
                "attempt": item.attempt,
                "exit_code": item.exit_code,
                "head": item.head,
                "mode": item.mode,
                "outcome": item.outcome,
            },
            sort_keys=True,
        )
        for item in records
    ]
    (artifact_dir / "attempts.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _validate_inputs(config: WorkerConfig) -> None:
    if REPO_SLUG_PATTERN.fullmatch(config.repo) is None:
        _fail(f"--repo must match OWNER/REPO (got {config.repo!r})")
    if BRANCH_NAME_PATTERN.fullmatch(config.branch) is None:
        _fail(f"--branch contains invalid characters: {config.branch!r}")
    if not (1 <= config.max_attempts <= 10):
        _fail(f"--max-attempts must be between 1 and 10 (got {config.max_attempts})")
    if not (60 <= config.turn_timeout_seconds <= TURN_BUDGET_SECONDS):
        _fail(f"--turn-timeout-seconds must be between 60 and {TURN_BUDGET_SECONDS} (got {config.turn_timeout_seconds})")
    if config.max_attempts * config.turn_timeout_seconds > TURN_BUDGET_SECONDS:
        _fail(
            f"--max-attempts × --turn-timeout-seconds must not exceed {TURN_BUDGET_SECONDS} "
            f"(got {config.max_attempts * config.turn_timeout_seconds})"
        )


def _prepare_artifact_dir(target: Path, artifact_dir: Path, env: Mapping[str, str]) -> Path:
    repo_root = Path(_run_checked(["git", "rev-parse", "--show-toplevel"], target.resolve(), env, "git rev-parse").strip())
    if artifact_dir.is_relative_to(repo_root):
        _fail(f"--artifact-dir must be outside the target checkout {repo_root} (got {artifact_dir})")
    artifact_dir.mkdir(parents=True, exist_ok=True)
    return repo_root


def _publish_commits(publish_mode: PublishMode, branch: str, repo_root: Path, export: ArtifactExportContext) -> None:
    match publish_mode:
        case "push":
            _run_staged_checked(
                ["git", "push", "origin", f"HEAD:refs/heads/{branch}"],
                repo_root,
                replace(export, env=_push_env(export.env)),
                "git push",
            )
        case "local":
            return
        case _ as unreachable:
            assert_never(unreachable)


def _write_git_output(args: list[str], repo_root: Path, export: ArtifactExportContext, name: str) -> None:
    with (export.artifact_dir / name).open("wb") as handle:
        result = subprocess.run(args, cwd=repo_root, env=export.env, stdout=handle, stderr=subprocess.PIPE, check=False)
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip().splitlines()
        summary = detail[0] if detail else f"exit {result.returncode}"
        _fail_staged(f"{' '.join(args[:2])} failed (exit {result.returncode}): {summary}", export)


def _write_change_evidence(repo_root: Path, export: ArtifactExportContext, start_head: str) -> None:
    _write_git_output(["git", "format-patch", "--stdout", f"{start_head}..HEAD"], repo_root, export, "changes.patch")
    _write_git_output(["git", "diff", "--binary", "HEAD"], repo_root, export, "worktree.diff")
    _write_git_output(["git", "status", "--porcelain", "--untracked-files=all"], repo_root, export, "worktree-status.txt")


def _finish_committed_turn(
    *,
    repo_root: Path,
    export: ArtifactExportContext,
    config: WorkerConfig,
    templates: PromptTemplates,
    selection: SelectedIssue,
    chosen_model: str,
    start_head: str,
    attempt: int,
    verification: TurnReported,
    backend: WorkerBackend,
) -> None:
    issue_ref = f"{selection.repo}#{selection.number}"
    _write_change_evidence(repo_root, export, start_head)
    _publish_commits(config.publish_mode, config.branch, repo_root, export)
    comment = templates.summaries.issue_comment.format(
        comment=verification.report.comment,
        start_short=start_head[:7],
        head_short=verification.head[:7],
        branch=config.branch,
    )
    comment_path = export.artifact_dir / "issue-comment.md"
    comment_path.write_text(comment, encoding="utf-8")
    match config.publish_mode:
        case "push":
            _record_issue_report(backend, selection, verification.report, comment_path, export)
        case "local":
            pass
        case _ as unreachable:
            assert_never(unreachable)
    summary = templates.summaries.committed.format(
        issue_ref=issue_ref,
        title=selection.title,
        html_url=selection.html_url,
        model=chosen_model,
        attempt=attempt,
        max_attempts=config.max_attempts,
        commit_count=verification.commit_count,
        start_short=start_head[:7],
        head_short=verification.head[:7],
        publish_mode=config.publish_mode,
        branch=config.branch,
        report_status=_report_status(verification.report),
    )
    _write_summary(export, summary)
    print(f"Completed {issue_ref} in {attempt} attempt(s) at {verification.head}.")


def _record_issue_report(
    backend: WorkerBackend,
    selection: SelectedIssue,
    report: IssueReport,
    comment_path: Path,
    export: ArtifactExportContext,
) -> None:
    backend.comment_issue(selection, comment_path, export)
    match report:
        case ReportComplete():
            backend.close_issue(selection, export)
        case ReportInProgress():
            return
        case _ as unreachable:
            assert_never(unreachable)


def _report_status(report: IssueReport) -> str:
    match report:
        case ReportComplete():
            return "complete"
        case ReportInProgress():
            return "in-progress"
        case _ as unreachable:
            assert_never(unreachable)


def _verify_turn(
    repo_root: Path,
    start_head: str,
    exit_code: int,
    export: ArtifactExportContext,
) -> TurnReported | IncompleteTurn:
    verification = _inspect_worktree(repo_root, start_head, exit_code, export)
    match verification:
        case TurnCommitted(head=head, commit_count=count):
            reading = read_issue_report(export.artifact_dir / ISSUE_REPORT_NAME)
            match reading:
                case ReportComplete() | ReportInProgress():
                    return TurnReported(head=head, commit_count=count, report=reading)
                case ReportMissing(reason=reason):
                    return TurnMissingReport(head=head, reason=reason)
                case _ as unreachable_reading:
                    assert_never(unreachable_reading)
        case TurnAgentFailed() | TurnNonFastForward() | TurnDirtyTree() | TurnNoCommit():
            return verification
        case _ as unreachable:
            assert_never(unreachable)


def _execute_issue_attempts(
    repo_root: Path,
    base_env: Mapping[str, str],
    env: Mapping[str, str],
    config: WorkerConfig,
    backend: WorkerBackend,
    templates: PromptTemplates,
    selection: SelectedIssue,
) -> None:
    issue_ref = f"{selection.repo}#{selection.number}"
    export = ArtifactExportContext(
        artifact_dir=config.artifact_dir,
        env=env,
        heading=f"OpenCode itree worker failed (`{issue_ref}`)",
    )
    (config.artifact_dir / "selected-issue.json").write_text(
        json.dumps(
            {
                "html_url": selection.html_url,
                "number": selection.number,
                "repo": selection.repo,
                "title": selection.title,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    work_package = backend.fetch_work_package(issue_ref, repo_root, export)
    catalog = backend.list_models(repo_root, replace(export, env=_catalog_env(config.model, env)))
    chosen_model = select_staged_model(config.model, catalog, export)
    start_head = _run_staged_checked(["git", "rev-parse", "HEAD"], repo_root, export, "git rev-parse HEAD").strip()

    records: list[AttemptRecord] = []
    turn_env = agent_env(base_env)
    report_path = config.artifact_dir / ISSUE_REPORT_NAME
    prompt = build_initial_prompt(selection, work_package, templates, report_path)
    for attempt in range(1, config.max_attempts + 1):
        step_mode: SessionStepMode = "initial" if attempt == 1 else "continue"
        exit_code = _run_attempt(
            backend=backend,
            target=repo_root,
            artifact_dir=config.artifact_dir,
            env=turn_env,
            secrets_env=env,
            model=chosen_model,
            mode=step_mode,
            attempt=attempt,
            prompt=prompt,
            turn_timeout_seconds=config.turn_timeout_seconds,
        )
        verification = _verify_turn(repo_root, start_head, exit_code, export)
        match verification:
            case TurnReported():
                records.append(AttemptRecord(attempt, step_mode, exit_code, verification.head, "committed"))
                _write_attempts_jsonl(config.artifact_dir, records)
                _finish_committed_turn(
                    repo_root=repo_root,
                    export=export,
                    config=config,
                    templates=templates,
                    selection=selection,
                    chosen_model=chosen_model,
                    start_head=start_head,
                    attempt=attempt,
                    verification=verification,
                    backend=backend,
                )
                return
            case (
                TurnAgentFailed() | TurnNonFastForward() | TurnDirtyTree() | TurnNoCommit() | TurnMissingReport()
            ) as incomplete:
                outcome = _attempt_outcome(incomplete)
                records.append(AttemptRecord(attempt, step_mode, exit_code, incomplete.head, outcome))
                _write_attempts_jsonl(config.artifact_dir, records)
                if attempt < config.max_attempts:
                    prompt = build_continuation_prompt(
                        selection,
                        incomplete,
                        templates,
                        start_head=start_head,
                        attempt=attempt + 1,
                        max_attempts=config.max_attempts,
                        report_path=report_path,
                    )
            case _ as unreachable:
                assert_never(unreachable)

    _write_change_evidence(repo_root, export, start_head)
    final_outcome = records[-1].outcome
    failure_summary = templates.summaries.exhausted.format(
        issue_ref=issue_ref,
        title=selection.title,
        html_url=selection.html_url,
        model=chosen_model,
        max_attempts=config.max_attempts,
        final_outcome=final_outcome,
        start_short=start_head[:7],
        head_short=records[-1].head[:7],
    )
    _write_summary(export, failure_summary)
    _fail(f"OpenCode exhausted {config.max_attempts} attempt(s) on {issue_ref} without clean committed work ({final_outcome})")


def execute_worker(
    config: WorkerConfig,
    backend: WorkerBackend,
    base_env: Mapping[str, str],
    *,
    target: Path,
) -> None:
    _validate_inputs(config)
    templates = load_prompt_templates()
    env = _sanitized_env(base_env)
    repo_root = _prepare_artifact_dir(target, config.artifact_dir, env)
    queue_export = ArtifactExportContext(
        artifact_dir=config.artifact_dir,
        env=env,
        heading=f"OpenCode itree worker failed (`{config.repo}`)",
    )
    _require_publish_credentials(config.publish_mode, queue_export)
    _select_and_execute(config, backend, templates, base_env, env, repo_root, queue_export)


def _require_publish_credentials(publish_mode: PublishMode, export: ArtifactExportContext) -> None:
    match publish_mode:
        case "push":
            if "GH_TOKEN" not in export.env or not export.env["GH_TOKEN"].strip():
                _fail_staged("publish_mode push requires GH_TOKEN for the worker's git push", export)
        case "local":
            return
        case _ as unreachable:
            assert_never(unreachable)


def _select_and_execute(
    config: WorkerConfig,
    backend: WorkerBackend,
    templates: PromptTemplates,
    base_env: Mapping[str, str],
    env: Mapping[str, str],
    repo_root: Path,
    queue_export: ArtifactExportContext,
) -> None:
    raw_next = backend.fetch_next_json(config.repo, repo_root, queue_export)
    selection = parse_next_issue(config.repo, raw_next)
    match selection:
        case EmptyQueue():
            human_status = backend.fetch_empty_status(config.repo, repo_root, queue_export).strip()
            (config.artifact_dir / "selected-issue.json").write_text(
                json.dumps({"status": "empty"}, indent=2) + "\n", encoding="utf-8"
            )
            summary = templates.summaries.empty_queue.format(repo=config.repo, human_status=human_status)
            _write_summary(queue_export, summary)
            print(human_status)
        case SelectedIssue():
            _execute_issue_attempts(repo_root, base_env, env, config, backend, templates, selection)
        case _ as unreachable:
            assert_never(unreachable)


def run_itree_worker(
    *,
    repo: str,
    target: Path = Path("."),
    artifact_dir: Path,
    model: str = "auto",
    max_attempts: int = 3,
    turn_timeout_seconds: int = 900,
    publish_mode: PublishMode = "push",
    branch: str = "main",
) -> None:
    """Select the next ready itree issue and force OpenCode to produce committed work on it."""
    config = WorkerConfig(
        repo=repo,
        branch=branch,
        model=model,
        max_attempts=max_attempts,
        turn_timeout_seconds=turn_timeout_seconds,
        publish_mode=publish_mode,
        artifact_dir=artifact_dir.resolve(),
    )
    execute_worker(config, cli_worker_backend(), os.environ, target=target)
