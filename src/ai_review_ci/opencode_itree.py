import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp
from typing import Literal, NoReturn

from pydantic import BaseModel, ConfigDict, Field

PublishMode = Literal["push", "local"]
SessionStepMode = Literal["initial", "continue"]
AttemptOutcome = Literal["committed", "no_commit", "dirty_tree"]

PREFERRED_FREE_MODELS = (
    "opencode/big-pickle",
    "opencode/deepseek-v4.1-flash-free",
    "opencode/mimo-v2.6-flash-free",
)
REPO_SLUG_PATTERN = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
BRANCH_NAME_PATTERN = re.compile(r"^[A-Za-z0-9._/-]+$")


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
class TurnNoCommit:
    head: str


@dataclass(frozen=True)
class TurnDirtyTree:
    head: str
    status_lines: tuple[str, ...]


TurnVerification = TurnCommitted | TurnNoCommit | TurnDirtyTree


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
    staging: Path
    artifact_dir: Path
    env: Mapping[str, str]
    heading: str


def _fail(message: str) -> NoReturn:
    print(f"FATAL: {message}", file=sys.stderr)
    sys.exit(1)


def _fail_staged(message: str, export: ArtifactExportContext) -> NoReturn:
    summary = f"## {export.heading}\n\nFATAL: {message}\n"
    (export.staging / "summary.md").write_text(summary, encoding="utf-8")
    _export_artifacts(export.staging, export.artifact_dir, export.env)
    _fail(message)


def _sanitized_env(base_env: Mapping[str, str]) -> dict[str, str]:
    cleaned = dict(base_env)
    if "OPENCODE_API_KEY" in cleaned and cleaned["OPENCODE_API_KEY"].strip() == "":
        del cleaned["OPENCODE_API_KEY"]
    return cleaned


def _run_checked(args: list[str], cwd: Path, env: Mapping[str, str], label: str) -> str:
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr.strip() or result.stdout.strip()).splitlines()
        summary = detail[0] if detail else f"exit {result.returncode}"
        _fail(f"{label} failed (exit {result.returncode}): {summary}")
    return result.stdout


def _run_staged_checked(args: list[str], cwd: Path, export: ArtifactExportContext, label: str) -> str:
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


def _auto_free_candidates(available: list[str]) -> list[str]:
    available_set = set(available)
    ranked = list(filter(available_set.__contains__, PREFERRED_FREE_MODELS))
    all_free = [item for item in available if item.startswith("opencode/")]
    return ranked if ranked else all_free


def _select_staged_model(requested_model: str, catalog_stdout: str, export: ArtifactExportContext) -> str:
    available = _nonempty_lines(catalog_stdout)
    if requested_model != "auto":
        if requested_model not in available:
            _fail_staged(f"requested OpenCode model {requested_model!r} is not in available models", export)
        return requested_model
    candidates = _auto_free_candidates(available)
    if not candidates:
        _fail_staged("no free opencode/* model available in `opencode models --standalone`", export)
    return candidates[0]


def classify_worktree(
    start_head: str,
    current_head: str,
    commit_count: int,
    porcelain_stdout: str,
) -> TurnVerification:
    dirty = tuple(line for line in porcelain_stdout.splitlines() if line.strip())
    if dirty:
        return TurnDirtyTree(head=current_head, status_lines=dirty)
    if current_head == start_head or commit_count < 1:
        return TurnNoCommit(head=current_head)
    return TurnCommitted(head=current_head, commit_count=commit_count)


def build_initial_prompt(issue: SelectedIssue, work_package: str) -> str:
    issue_ref = f"{issue.repo}#{issue.number}"
    return (
        f"# Autonomous Issue Assignment: {issue_ref}\n\n"
        f"- Repository: `{issue.repo}`\n"
        f"- Issue: `{issue_ref}` — {issue.title}\n"
        f"- URL: {issue.html_url}\n\n"
        "You are running inside an automated CI worker checked out at the repository root.\n"
        f"You MUST work on `{issue_ref}` now and deliver verified, committed repository changes before exiting.\n\n"
        "Mandatory execution rules:\n"
        "1. Read `AGENTS.md`, `README.md`, `CONTRIBUTING.md`, and `justfile` before editing.\n"
        "2. Do not ask the user questions, do not stop after analysis or planning prose, and do not list 'next steps' instead of executing them.\n"
        "3. Implement the required changes for this issue, run focused verification "
        "(`just test-file ...` or the repository's focused check), and stage and commit "
        "all intended work with `git commit`.\n"
        "4. Before exiting, ensure `HEAD` has advanced with at least one commit and `git status --porcelain --untracked-files=all` is completely empty.\n\n"
        "## Verbatim `itree work` Package\n\n"
        f"{work_package.rstrip()}\n"
    )


def build_continuation_prompt(
    issue: SelectedIssue,
    verification: TurnNoCommit | TurnDirtyTree,
    attempt: int,
    max_attempts: int,
    agent_exit_code: int,
) -> str:
    issue_ref = f"{issue.repo}#{issue.number}"
    if isinstance(verification, TurnNoCommit):
        reason = (
            f"Attempt {attempt - 1}/{max_attempts} exited (status {agent_exit_code}) with `HEAD` unchanged at `{verification.head}` and zero commits created.\n"
            "Stopping at investigation, planning, or summary output is rejected."
        )
    else:
        entries = "\n".join(f"  {line}" for line in verification.status_lines)
        reason = (
            f"Attempt {attempt - 1}/{max_attempts} exited (status {agent_exit_code}) leaving uncommitted or untracked working-tree entries:\n"
            f"{entries}\n"
            "Leaving a dirty working tree is rejected."
        )
    return (
        f"# Continuation Required for {issue_ref} (Attempt {attempt}/{max_attempts})\n\n"
        f"{reason}\n\n"
        f"Continue working on `{issue_ref}` ({issue.title}) right now:\n"
        "- Complete any unfinished implementation and focused verification.\n"
        "- Stage and commit intended repository changes with `git commit`, and remove any temporary scratch files.\n"
        "- Verify `git log` shows your new commit(s) and `git status --porcelain --untracked-files=all` is empty before finishing.\n"
    )


def _inspect_worktree(target: Path, start_head: str, env: Mapping[str, str]) -> TurnVerification:
    current_head = _run_checked(["git", "rev-parse", "HEAD"], target, env, "git rev-parse HEAD").strip()
    count_raw = _run_checked(
        ["git", "rev-list", "--count", f"{start_head}..HEAD"],
        target,
        env,
        "git rev-list",
    ).strip()
    porcelain = _run_checked(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        target,
        env,
        "git status",
    )
    return classify_worktree(start_head, current_head, int(count_raw), porcelain)


def _export_artifacts(staging: Path, artifact_dir: Path, env: Mapping[str, str]) -> None:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    for item in staging.iterdir():
        if item.is_file():
            shutil.copy2(item, artifact_dir / item.name)
    summary_path = staging / "summary.md"
    if summary_path.is_file() and "GITHUB_STEP_SUMMARY" in env and env["GITHUB_STEP_SUMMARY"].strip():
        step_summary = Path(env["GITHUB_STEP_SUMMARY"])
        step_summary.parent.mkdir(parents=True, exist_ok=True)
        with step_summary.open("a", encoding="utf-8") as handle:
            handle.write(summary_path.read_text(encoding="utf-8"))


def _run_attempt(
    *,
    target: Path,
    staging: Path,
    env: Mapping[str, str],
    model: str,
    mode: SessionStepMode,
    attempt: int,
    prompt: str,
    turn_timeout_seconds: int,
) -> int:
    (staging / f"prompt-attempt-{attempt}.md").write_text(prompt, encoding="utf-8")
    cmd = [
        "timeout",
        "--kill-after=10",
        str(turn_timeout_seconds),
        "opencode",
        "run",
        "--standalone",
        "--auto",
        "--model",
        model,
    ]
    if mode == "continue":
        cmd.append("--continue")
    proc = subprocess.run(cmd, cwd=target, env=env, input=prompt, text=True, capture_output=True, check=False)
    log_text = f"attempt={attempt} mode={mode} model={model} exit_code={proc.returncode}\n--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}\n"
    (staging / f"attempt-{attempt}.log").write_text(log_text, encoding="utf-8")
    return proc.returncode


def _write_attempts_jsonl(staging: Path, records: list[AttemptRecord]) -> None:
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
    (staging / "attempts.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _validate_inputs(config: WorkerConfig) -> None:
    if REPO_SLUG_PATTERN.fullmatch(config.repo) is None:
        _fail(f"--repo must match OWNER/REPO (got {config.repo!r})")
    if BRANCH_NAME_PATTERN.fullmatch(config.branch) is None:
        _fail(f"--branch contains invalid characters: {config.branch!r}")
    if not (1 <= config.max_attempts <= 10):
        _fail(f"--max-attempts must be between 1 and 10 (got {config.max_attempts})")
    if not (60 <= config.turn_timeout_seconds <= 7200):
        _fail(f"--turn-timeout-seconds must be between 60 and 7200 (got {config.turn_timeout_seconds})")


def _prepare_staging(target: Path, env: Mapping[str, str]) -> tuple[Path, Path]:
    repo_root = Path(_run_checked(["git", "rev-parse", "--show-toplevel"], target.resolve(), env, "git rev-parse").strip())
    common_dir = Path(
        _run_checked(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            repo_root,
            env,
            "git common-dir",
        ).strip()
    )
    scratch_parent = common_dir / "ai-review-ci" / "itree-worker"
    scratch_parent.mkdir(parents=True, exist_ok=True)
    return repo_root, Path(mkdtemp(prefix="run-", dir=scratch_parent))


def _finish_committed_turn(
    *,
    repo_root: Path,
    export: ArtifactExportContext,
    config: WorkerConfig,
    selection: SelectedIssue,
    chosen_model: str,
    start_head: str,
    attempt: int,
    verification: TurnCommitted,
    records: list[AttemptRecord],
) -> None:
    issue_ref = f"{selection.repo}#{selection.number}"
    _write_attempts_jsonl(export.staging, records)
    patch = _run_staged_checked(
        ["git", "format-patch", "--stdout", f"{start_head}..HEAD"],
        repo_root,
        export,
        "git format-patch",
    )
    (export.staging / "changes.patch").write_text(patch, encoding="utf-8")
    if config.publish_mode == "push":
        _run_staged_checked(
            ["git", "push", "origin", f"HEAD:refs/heads/{config.branch}"],
            repo_root,
            export,
            "git push",
        )
    summary = (
        f"## OpenCode itree worker (`{issue_ref}`)\n\n"
        f"- Issue: [{issue_ref} — {selection.title}]({selection.html_url})\n"
        f"- Model: `{chosen_model}`\n"
        f"- Attempts used: {attempt}/{config.max_attempts}\n"
        f"- Commits produced: {verification.commit_count} (`{start_head[:7]}..{verification.head[:7]}`)\n"
        f"- Publish mode: `{config.publish_mode}` (`{config.branch}`)\n"
    )
    (export.staging / "summary.md").write_text(summary, encoding="utf-8")
    _export_artifacts(export.staging, config.artifact_dir, export.env)
    print(f"Completed {issue_ref} in {attempt} attempt(s) at {verification.head}.")


def _execute_issue_attempts(
    repo_root: Path,
    staging: Path,
    env: Mapping[str, str],
    config: WorkerConfig,
    selection: SelectedIssue,
) -> None:
    issue_ref = f"{selection.repo}#{selection.number}"
    export = ArtifactExportContext(
        staging=staging,
        artifact_dir=config.artifact_dir,
        env=env,
        heading=f"OpenCode itree worker failed (`{issue_ref}`)",
    )
    (staging / "selected-issue.json").write_text(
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
    work_package = _run_staged_checked(["itree", "work", issue_ref], repo_root, export, "itree work")
    catalog = _run_staged_checked(["opencode", "models", "--standalone"], repo_root, export, "opencode models")
    chosen_model = _select_staged_model(config.model, catalog, export)
    start_head = _run_staged_checked(["git", "rev-parse", "HEAD"], repo_root, export, "git rev-parse HEAD").strip()

    records: list[AttemptRecord] = []
    prompt = build_initial_prompt(selection, work_package)
    for attempt in range(1, config.max_attempts + 1):
        step_mode: SessionStepMode = "initial" if attempt == 1 else "continue"
        exit_code = _run_attempt(
            target=repo_root,
            staging=staging,
            env=env,
            model=chosen_model,
            mode=step_mode,
            attempt=attempt,
            prompt=prompt,
            turn_timeout_seconds=config.turn_timeout_seconds,
        )
        verification = _inspect_worktree(repo_root, start_head, env)
        if isinstance(verification, TurnCommitted):
            records.append(AttemptRecord(attempt, step_mode, exit_code, verification.head, "committed"))
            _finish_committed_turn(
                repo_root=repo_root,
                export=export,
                config=config,
                selection=selection,
                chosen_model=chosen_model,
                start_head=start_head,
                attempt=attempt,
                verification=verification,
                records=records,
            )
            return
        outcome: AttemptOutcome = "no_commit" if isinstance(verification, TurnNoCommit) else "dirty_tree"
        records.append(AttemptRecord(attempt, step_mode, exit_code, verification.head, outcome))
        if attempt < config.max_attempts:
            prompt = build_continuation_prompt(selection, verification, attempt + 1, config.max_attempts, exit_code)

    _write_attempts_jsonl(staging, records)
    final_outcome = records[-1].outcome
    failure_summary = (
        f"## OpenCode itree worker failed (`{issue_ref}`)\n\n"
        f"- Issue: [{issue_ref} — {selection.title}]({selection.html_url})\n"
        f"- Model: `{chosen_model}`\n"
        f"- Attempts exhausted: {config.max_attempts}/{config.max_attempts} (last outcome: `{final_outcome}`)\n"
    )
    (staging / "summary.md").write_text(failure_summary, encoding="utf-8")
    _export_artifacts(staging, config.artifact_dir, env)
    _fail(f"OpenCode exhausted {config.max_attempts} attempt(s) on {issue_ref} without clean committed work ({final_outcome})")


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
    _validate_inputs(config)
    env = _sanitized_env(os.environ)
    repo_root, staging = _prepare_staging(target, env)
    queue_export = ArtifactExportContext(
        staging=staging,
        artifact_dir=config.artifact_dir,
        env=env,
        heading=f"OpenCode itree worker failed (`{repo}`)",
    )
    raw_next = _run_staged_checked(["itree", "next", "--json", repo], repo_root, queue_export, "itree next --json")
    selection = parse_next_issue(repo, raw_next)
    if isinstance(selection, EmptyQueue):
        human_status = _run_staged_checked(["itree", "next", repo], repo_root, queue_export, "itree next").strip()
        (staging / "selected-issue.json").write_text(json.dumps({"status": "empty"}, indent=2) + "\n", encoding="utf-8")
        summary = f"## OpenCode itree worker (`{repo}`)\n\nNo ready work unit selected.\n\n```text\n{human_status}\n```\n"
        (staging / "summary.md").write_text(summary, encoding="utf-8")
        _export_artifacts(staging, config.artifact_dir, env)
        print(human_status)
        return
    _execute_issue_attempts(repo_root, staging, env, config, selection)
