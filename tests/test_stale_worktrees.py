import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_stale_worktrees.py"
POST_CHECKOUT = ROOT / "repo-hooks" / "post-checkout"


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in (
        "GIT_DIR",
        "GIT_INDEX_FILE",
        "GIT_WORK_TREE",
        "GIT_PREFIX",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
    ):
        env.pop(key, None)
    env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    return env


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        text=True,
        capture_output=True,
        env=_git_env(),
        check=False,
    )


def _init_repo(path: pathlib.Path) -> None:
    path.mkdir(parents=True)
    assert _git(path, "init", "-b", "main", "-q").returncode == 0
    assert _git(path, "config", "user.name", "Test").returncode == 0
    assert _git(path, "config", "user.email", "test@example.invalid").returncode == 0
    (path / "README.md").write_text("base\n", encoding="utf-8")
    assert _git(path, "add", "README.md").returncode == 0
    assert _git(path, "commit", "-q", "-m", "init").returncode == 0


def test_warns_for_missing_branch_merged_detached_prunable_and_ignores_active_branch(tmp_path: pathlib.Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)

    active_wt = tmp_path / "wt-active"
    assert _git(repo, "worktree", "add", "-q", "-b", "feat/active", str(active_wt)).returncode == 0
    (active_wt / "active.txt").write_text("wip\n", encoding="utf-8")
    assert _git(active_wt, "add", "active.txt").returncode == 0
    assert _git(active_wt, "commit", "-q", "-m", "active wip").returncode == 0

    merged_wt = tmp_path / "wt-merged"
    assert _git(repo, "worktree", "add", "-q", "-b", "feat/merged", str(merged_wt)).returncode == 0

    missing_ref_wt = tmp_path / "wt-missing-ref"
    assert _git(repo, "worktree", "add", "-q", "-b", "feat/deleted", str(missing_ref_wt)).returncode == 0
    (repo / ".git" / "refs" / "heads" / "feat" / "deleted").unlink()

    detached_wt = tmp_path / "wt-detached"
    assert _git(repo, "worktree", "add", "-q", "--detach", str(detached_wt)).returncode == 0

    prunable_wt = tmp_path / "wt-prunable"
    assert _git(repo, "worktree", "add", "-q", "-b", "feat/gone-dir", str(prunable_wt)).returncode == 0
    shutil.rmtree(prunable_wt)

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(repo)],
        text=True,
        capture_output=True,
        env=_git_env(),
        check=False,
    )
    assert result.returncode == 0
    assert str(active_wt) not in result.stderr
    assert f"{merged_wt}: branch 'feat/merged' is already merged into main" in result.stderr
    assert f"{missing_ref_wt}: branch 'feat/deleted' does not exist" in result.stderr
    assert f"{detached_wt}: detached HEAD" in result.stderr
    assert f"{prunable_wt}: prunable" in result.stderr


def test_warns_for_gone_upstream_tracking_branch(tmp_path: pathlib.Path) -> None:
    remote = tmp_path / "origin.git"
    remote.mkdir()
    assert _git(remote, "init", "--bare", "-q").returncode == 0

    repo = tmp_path / "repo"
    _init_repo(repo)
    assert _git(repo, "remote", "add", "origin", str(remote)).returncode == 0
    assert _git(repo, "push", "-q", "-u", "origin", "main").returncode == 0

    gone_wt = tmp_path / "wt-gone-upstream"
    assert _git(repo, "worktree", "add", "-q", "-b", "feat/upstream-gone", str(gone_wt)).returncode == 0
    (gone_wt / "work.txt").write_text("x\n", encoding="utf-8")
    assert _git(gone_wt, "add", "work.txt").returncode == 0
    assert _git(gone_wt, "commit", "-q", "-m", "work").returncode == 0
    assert _git(gone_wt, "push", "-q", "-u", "origin", "feat/upstream-gone").returncode == 0
    assert _git(repo, "push", "-q", "origin", ":feat/upstream-gone").returncode == 0
    assert _git(repo, "fetch", "-q", "--prune", "origin").returncode == 0

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(repo)],
        text=True,
        capture_output=True,
        env=_git_env(),
        check=False,
    )
    assert result.returncode == 0
    assert f"{gone_wt}: upstream for branch 'feat/upstream-gone' is gone" in result.stderr


def test_post_hook_warns_without_blocking(tmp_path: pathlib.Path) -> None:
    repo = tmp_path / "repo"
    _init_repo(repo)
    detached_wt = tmp_path / "wt-detached"
    assert _git(repo, "worktree", "add", "-q", "--detach", str(detached_wt)).returncode == 0

    result = subprocess.run(
        [str(POST_CHECKOUT), "0" * 40, "0" * 40, "1"],
        cwd=repo,
        text=True,
        capture_output=True,
        env=_git_env(),
        check=False,
    )
    assert result.returncode == 0
    assert "stale Git worktree" in result.stderr
    assert str(detached_wt) in result.stderr
