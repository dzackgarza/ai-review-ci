"""Every push removes stale, Git-ignored scratch, cache and build output, and nothing else."""

import os
import subprocess
import time
from pathlib import Path

from tests.test_development_tiers import git
from tests.test_hooks import git_test_env, hook_command, hook_source_repo
from tests.test_local_feedback import published

OLD = time.time() - 30 * 86400

IGNORED = ".tmp/\ntmp/\n__pycache__/\ndist/\nbuild/\n.mypy_cache/\n.venv/\nnode_modules/\nnotes/\n.cache/\n*.egg-info/\n"


def push(hook_source_repo: Path, repo: Path) -> tuple[int, str]:
    git(repo, "remote", "add", "origin", f"https://github.com/dzackgarza/{repo.name}.git")
    git(repo, "config", "--local", "ai-review-ci.upstream-owner", "thirdparty")
    result = subprocess.run(
        hook_command(hook_source_repo / "repo-hooks" / "pre-push", repo), cwd=repo, env=git_test_env(), input="", text=True, capture_output=True, check=False
    )
    return result.returncode, result.stdout + result.stderr


def place(repo: Path, name: str, *, old: bool) -> Path:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    if old:
        for aged in [path, *path.relative_to(repo).parents][:-1]:
            os.utime(repo / aged, (OLD, OLD))
    return path


def test_push_removes_stale_ignored_scratch_cache_and_build_output(hook_source_repo: Path, tmp_path: Path) -> None:
    repo = tmp_path / "downstream"
    repo.mkdir()
    published(repo, {".gitignore": IGNORED, "pkg/m.py": "VALUE = 1\n"})
    stale = [
        ".tmp/run-1/out.log",
        "tmp/scratch.txt",
        "pkg/__pycache__/m.cpython-312.pyc",
        ".mypy_cache/3.12/m.data.json",
        "dist/pkg-0.1.0.whl",
        "node_modules/.cache/babel/entry.json",
    ]
    fresh = [
        ".tmp/run-2/out.log",
        "pkg/__pycache__/m.cpython-314.pyc",
        ".mypy_cache/3.14/m.data.json",
        "dist/pkg-0.2.0.whl",
    ]
    kept_old = [
        ".venv/lib/site.py",
        "node_modules/left-pad/index.js",
        "build/lib/pkg/m.py",
        "notes/draft.md",
        ".cache/user.png",
        "pkg.egg-info/PKG-INFO",
        "scratch/unignored.txt",
    ]
    for name in stale + kept_old:
        place(repo, name, old=True)
    for name in fresh:
        place(repo, name, old=False)

    status, output = push(hook_source_repo, repo)

    assert status == 0, output
    assert "repo-sweep: removed=6" in output, output
    assert [name for name in stale if (repo / name).exists()] == []
    assert [name for name in fresh + kept_old if not (repo / name).exists()] == []
    assert (repo / "pkg/m.py").exists()


def test_push_removes_a_superseded_build_and_keeps_tracked_files_beside_it(hook_source_repo: Path, tmp_path: Path) -> None:
    repo = tmp_path / "downstream"
    repo.mkdir()
    published(repo, {".gitignore": "build/*\n!build/keep.txt\n", "build/keep.txt": "x"})
    os.utime(repo / "build/keep.txt", (OLD, OLD))
    place(repo, "build/stale.o", old=True)
    place(repo, "build/new.o", old=False)

    status, output = push(hook_source_repo, repo)

    assert status == 0, output
    assert (repo / "build/keep.txt").exists()
    assert (repo / "build/new.o").exists()
    assert not (repo / "build/stale.o").exists()


def test_push_keeps_the_latest_build_when_no_newer_build_replaced_it(hook_source_repo: Path, tmp_path: Path) -> None:
    repo = tmp_path / "downstream"
    repo.mkdir()
    published(repo, {".gitignore": "dist/\n", "app.py": "VALUE = 1\n"})
    place(repo, "dist/index.html", old=True)
    place(repo, "dist/assets/app.js", old=True)

    status, output = push(hook_source_repo, repo)

    assert status == 0, output
    assert "repo-sweep: removed=0" in output, output
    assert (repo / "dist/index.html").exists()
    assert (repo / "dist/assets/app.js").exists()
