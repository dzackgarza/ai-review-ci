#!/usr/bin/env python3
"""Warn when linked Git worktrees point to missing, gone, merged, or detached branches."""

from __future__ import annotations

import pathlib
import subprocess
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class WorktreeRecord:
    path: str
    head: str | None = None
    branch: str | None = None
    detached: bool = False
    bare: bool = False
    prunable: str | None = None


def _run_git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        text=True,
        capture_output=True,
        check=False,
    )


def _parse_worktree_porcelain(output: str) -> list[WorktreeRecord]:
    records: list[WorktreeRecord] = []
    current: dict[str, object] = {}
    for line in output.splitlines():
        if not line.strip():
            if "path" in current:
                records.append(_build_record(current))
                current = {}
            continue
        if line.startswith("worktree "):
            if "path" in current:
                records.append(_build_record(current))
                current = {}
            current["path"] = line.removeprefix("worktree ")
        elif line.startswith("HEAD "):
            current["head"] = line.removeprefix("HEAD ")
        elif line.startswith("branch "):
            current["branch"] = line.removeprefix("branch ")
        elif line == "detached":
            current["detached"] = True
        elif line == "bare":
            current["bare"] = True
        elif line == "prunable" or line.startswith("prunable "):
            current["prunable"] = line.removeprefix("prunable").strip() or "missing directory"
    if "path" in current:
        records.append(_build_record(current))
    return records


def _build_record(data: dict[str, object]) -> WorktreeRecord:
    return WorktreeRecord(
        path=str(data["path"]),
        head=str(data["head"]) if "head" in data else None,
        branch=str(data["branch"]) if "branch" in data else None,
        detached=bool(data.get("detached", False)),
        bare=bool(data.get("bare", False)),
        prunable=str(data["prunable"]) if "prunable" in data else None,
    )


def _default_ref(repo: pathlib.Path) -> str | None:
    sym = _run_git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if sym.returncode == 0 and sym.stdout.strip():
        return sym.stdout.strip()
    for candidate in ("refs/heads/main", "refs/heads/master", "refs/remotes/origin/main", "refs/remotes/origin/master"):
        if _run_git(repo, "show-ref", "--verify", "--quiet", candidate).returncode == 0:
            return candidate
    return None


def _is_ancestor(repo: pathlib.Path, commit_or_ref: str, target_ref: str) -> bool:
    return _run_git(repo, "merge-base", "--is-ancestor", commit_or_ref, target_ref).returncode == 0


def _upstream_is_gone(repo: pathlib.Path, branch_ref: str) -> bool:
    result = _run_git(repo, "for-each-ref", "--format=%(upstream:track)", branch_ref)
    return result.returncode == 0 and "[gone]" in result.stdout


def _ref_exists(repo: pathlib.Path, ref: str) -> bool:
    return _run_git(repo, "show-ref", "--verify", "--quiet", ref).returncode == 0


def _current_toplevel(repo: pathlib.Path) -> pathlib.Path | None:
    result = _run_git(repo, "rev-parse", "--show-toplevel")
    if result.returncode != 0 or not result.stdout.strip():
        return None
    return pathlib.Path(result.stdout.strip()).resolve()


def _diagnose_worktree(
    repo: pathlib.Path,
    record: WorktreeRecord,
    default_ref: str | None,
) -> str | None:
    wt_path = pathlib.Path(record.path)
    if record.prunable is not None or not wt_path.exists():
        detail = record.prunable or "directory missing"
        return f"prunable ({detail})"
    if record.branch is not None:
        short_branch = record.branch.removeprefix("refs/heads/")
        if not _ref_exists(repo, record.branch):
            return f"branch '{short_branch}' does not exist"
        if _upstream_is_gone(repo, record.branch):
            return f"upstream for branch '{short_branch}' is gone"
        default_short = default_ref.rsplit("/", 1)[-1] if default_ref else None
        if default_ref is not None and short_branch != default_short and _is_ancestor(repo, record.branch, default_ref):
            return f"branch '{short_branch}' is already merged into {default_short}"
        return None
    if record.detached and record.head:
        short_sha = record.head[:7]
        if default_ref is not None and _is_ancestor(repo, record.head, default_ref):
            default_short = default_ref.rsplit("/", 1)[-1]
            return f"detached HEAD ({short_sha}) already merged into {default_short}"
        return f"detached HEAD ({short_sha}) with no branch"
    return None


def find_stale_worktrees(repo: pathlib.Path) -> list[tuple[str, str]]:
    """Return (worktree_path, reason) pairs for stale linked worktrees."""
    listed = _run_git(repo, "worktree", "list", "--porcelain")
    if listed.returncode != 0:
        return []
    records = _parse_worktree_porcelain(listed.stdout)
    if len(records) <= 1:
        return []
    current = _current_toplevel(repo)
    default_ref = _default_ref(repo)
    findings: list[tuple[str, str]] = []
    for record in records[1:]:
        if record.bare:
            continue
        if current is not None:
            try:
                if pathlib.Path(record.path).resolve() == current:
                    continue
            except OSError:
                pass
        reason = _diagnose_worktree(repo, record, default_ref)
        if reason is not None:
            findings.append((record.path, reason))
    return findings


def main(argv: list[str] | None = None) -> int:
    """Warn on stderr when stale linked worktrees exist; never block the Git operation."""
    args = sys.argv[1:] if argv is None else argv
    repo = pathlib.Path(args[0]) if args else pathlib.Path.cwd()
    findings = find_stale_worktrees(repo)
    if not findings:
        return 0
    print(f"WARNING: {len(findings)} stale Git worktree(s) exist for this repository:", file=sys.stderr)
    for wt_path, reason in findings:
        print(f"  - {wt_path}: {reason}", file=sys.stderr)
    print("Clean up with `git worktree remove <path>` or `git worktree prune`.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
