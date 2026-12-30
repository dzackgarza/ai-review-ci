"""Explicit, local Graphify operations for the caller's Git worktree."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

GRAPHIFY_PACKAGE = "graphifyy[leiden,mcp]==0.9.137"
EXCLUDES = (
    ".specify/workflows/runs/", ".claude/worktrees/", ".worktrees/", ".Trash-*/", ".tmp/",
    "**/*.jsonl", "**/sessions/", "**/archived_sessions/", "**/transcripts/", "**/rollout_summaries/",
    "**/.agents/", "**/.hermes/", "**/.env*", "**/node_modules/",
)


@dataclass(frozen=True)
class GraphifyIssue:
    evidence: str
    repair: str


def _root(target: Path) -> Path:
    git = subprocess.run(["git", "-C", str(target), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if git.returncode:
        sys.exit(f"Graphify needs a Git worktree: {git.stderr.strip()}")
    return Path(git.stdout.strip()).resolve()


def _paths(root: Path) -> tuple[Path, Path]:
    # The managed memory store has a separate, skills-only index outside its checkout.
    if root == (Path.home() / ".codex/memories").resolve():
        return root / "skills", Path.home() / ".local/state/graphify/codex-memory-skills/graphify-out"
    return root, root / "graphify-out"


def _environment(output: Path) -> dict[str, str]:
    return {
        **os.environ,
        "GRAPHIFY_OUT": str(output),
        "GRAPHIFY_NO_TIPS": "1",
        "GRAPHIFY_FORCE": "0",
        "GRAPHIFY_MAX_WORKERS": "1",
        "GRAPHIFY_VIZ_NODE_LIMIT": "28000",
        "GIT_NO_LAZY_FETCH": "1",
    }


def _linked_index(output: Path) -> Path | None:
    for path in (output, output / "graph.json"):
        if path.is_symlink():
            return path
    return None


def graphify_issue(root: Path) -> GraphifyIssue | None:
    """Read the local graph through Graphify itself, including document-only graphs."""
    scan, output = _paths(root)
    graph = output / "graph.json"
    setup = shlex.join(["ai-review-ci", "graphify-setup", "--target", str(root)])
    rebuild = shlex.join(["ai-review-ci", "graphify-refresh", "--rebuild", "--target", str(root)])
    if link := _linked_index(output):
        return GraphifyIssue(f"Move the symbolic link {link} aside before indexing this worktree.", setup)
    if not shutil.which("graphify"):
        return GraphifyIssue("graphify is not on PATH", setup)
    if not graph.is_file():
        return GraphifyIssue(f"missing {graph}", setup)
    result = subprocess.run(
        ["graphify", "god-nodes", "--graph", str(graph), "--top", "1", "--json"],
        cwd=scan, env=_environment(output), capture_output=True, text=True,
    )
    if result.returncode:
        return GraphifyIssue(f"Graphify could not load {graph} (exit {result.returncode})", rebuild)
    # Graphify excludes documents and file nodes from the hub ranking.
    if not json.loads(result.stdout) and not json.loads(graph.read_bytes())["nodes"]:
        return GraphifyIssue(f"empty graph in {graph}", rebuild)
    return None


def graphify_check(target: Path = Path(".")) -> None:
    """Require an installed Graphify CLI and a readable, nonempty local graph."""
    _verify(_root(target))


def _verify(root: Path) -> None:
    issue = graphify_issue(root)
    if issue:
        sys.exit(f"Graphify: {issue.evidence}\nRun: {issue.repair}")
    print(f"Graphify ready: {_paths(root)[1] / 'graph.json'}")


def _make_local(path: Path) -> None:
    if path.is_relative_to(Path.home() / "Dropbox"):
        os.setxattr(path, "user.com.dropbox.ignored", b"1")


def _language_settings(root: Path) -> None:
    rc = root / ".graphifyrc"
    if rc.exists() or rc.is_symlink():
        return
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.sage", "*.pyi"],
        cwd=root,
    ).split(b"\0")
    mappings = [f"language.{ext}=python\n" for ext in ("sage", "pyi") if any(p.endswith(f".{ext}".encode()) for p in paths)]
    if not mappings:
        return
    exclude = subprocess.check_output(
        ["git", "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"], cwd=root, text=True,
    ).strip()
    path = Path(exclude)
    path.parent.mkdir(exist_ok=True)
    if not path.exists() or "/.graphifyrc" not in path.read_text().splitlines():
        with path.open("a") as stream:
            stream.write("\n/.graphifyrc\n")
    with rc.open("x") as stream:
        stream.writelines(mappings)
    _make_local(rc)


def _prepare(root: Path) -> tuple[Path, Path]:
    scan, output = _paths(root)
    if link := _linked_index(output):
        sys.exit(f"Refusing to write through {link}")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    _make_local(output)
    ignore = output / ".gitignore"
    if not ignore.exists():
        with ignore.open("x") as stream:
            stream.write("*\n")
    settings = output / ".graphify_build.json"
    if not settings.exists():
        with settings.open("x") as stream:
            json.dump({"code_only": False, "excludes": EXCLUDES, "gitignore": True}, stream)
    if scan == root:
        _language_settings(root)
    return scan, output


def graphify_setup(target: Path = Path(".")) -> None:
    """Install the Graphify CLI if absent and build a private index without an LLM."""
    root = _root(target)
    if not shutil.which("graphify"):
        if not shutil.which("uv"):
            sys.exit("graphify-setup needs uv on PATH to install Graphify.")
        install = subprocess.run(["uv", "tool", "install", "--no-binary-package", "graphifyy", GRAPHIFY_PACKAGE])
        if install.returncode:
            sys.exit(install.returncode)
        if not shutil.which("graphify"):
            sys.exit("Add the directory printed by 'uv tool dir --bin' to PATH and rerun graphify-setup.")
    _update(root)


def graphify_refresh(target: Path = Path("."), *, force: bool = False, rebuild: bool = False) -> None:
    """Update a prepared graph from disk.

    Args:
        force: Allow Graphify to replace a graph with a smaller one.
        rebuild: Save the old graph and re-extract without merging it.
    """
    root = _root(target)
    if not shutil.which("graphify") or not _paths(root)[1].is_dir():
        sys.exit("Run: " + shlex.join(["ai-review-ci", "graphify-setup", "--target", str(root)]))
    _update(root, force=force, rebuild=rebuild)


def _update(root: Path, *, force: bool = False, rebuild: bool = False) -> None:
    scan, output = _prepare(root)
    graph = output / "graph.json"
    if rebuild and graph.is_file():
        backup = graph.rename(output / f"graph.json.{time.time_ns()}.bak")
        print(f"Saved previous graph: {backup}", flush=True)
    command = ["graphify", "update", "."]
    if force or rebuild:
        command.append("--force")
    result = subprocess.run(command, cwd=scan, env=_environment(output))
    if result.returncode:
        sys.exit(result.returncode)
    _verify(root)
