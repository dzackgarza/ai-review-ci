import json
import os
import pathlib
import shutil
import subprocess

import pytest

from tests.justfile_copy import copy_with_imports

ROOT = pathlib.Path(__file__).resolve().parents[1]
GIT_HOOK_ENV_KEYS = (
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_WORK_TREE",
    "GIT_PREFIX",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
)


def git_test_env(**updates: str) -> dict[str, str]:
    env = os.environ.copy()
    for key in GIT_HOOK_ENV_KEYS:
        env.pop(key, None)
    for key in [key for key in env if key.startswith("SPECKIT_")]:
        del env[key]
    env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    env.update(updates)
    return env


@pytest.fixture
def hook_source_repo(tmp_path: pathlib.Path) -> pathlib.Path:
    repo = tmp_path / "ai-review-ci"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, env=git_test_env(), check=True)
    (repo / "justfile").write_text("test-commit:\n    @true\n\ntest-push:\n    @true\n\ntest-ci:\n    @true\n")
    subprocess.run(["git", "add", "justfile"], cwd=repo, env=git_test_env(), check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-q",
            "-m",
            "init",
        ],
        cwd=repo,
        env=git_test_env(),
        check=True,
    )
    target_dir = repo / "repo-hooks"
    target_dir.mkdir()
    for hook in ("pre-commit", "pre-push"):
        target = target_dir / hook
        shutil.copy(ROOT / "repo-hooks" / hook, target)
        target.chmod(0o755)
    shutil.copy(ROOT / "repo-hooks" / "qc-exempt.sh", target_dir / "qc-exempt.sh")
    shutil.copy(ROOT / "repo-hooks" / "hook-timing.sh", target_dir / "hook-timing.sh")
    shutil.copy(ROOT / "repo-hooks" / "lfs-hooks.sh", target_dir / "lfs-hooks.sh")
    shutil.copytree(ROOT / "scripts", repo / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", repo / "pyproject.toml")
    shutil.copy(ROOT / "uv.lock", repo / "uv.lock")
    shutil.copytree(ROOT / "src", repo / "src")
    (repo / "tool-configs" / "ast-grep").mkdir(parents=True)
    for config in ("sgconfig.yml", "qc-excludes.toml"):
        shutil.copy(ROOT / "tool-configs" / config, repo / "tool-configs" / config)
    shutil.copytree(ROOT / "tool-configs" / "ast-grep" / "rules", repo / "tool-configs" / "ast-grep" / "rules")
    (repo / ".venv").symlink_to(ROOT / ".venv", target_is_directory=True)
    shutil.copytree(ROOT / ".github" / "workflows", repo / ".github" / "workflows")
    (repo / "justfiles").mkdir()
    shutil.copy(ROOT / "justfiles" / "qc-tooling.just", repo / "justfiles" / "qc-tooling.just")
    copy_with_imports(ROOT / "justfiles" / "shared.just", repo / "justfiles" / "shared.just")
    (repo / "global-hooks").mkdir()
    shutil.copy(ROOT / "global-hooks" / "confront_closes.py", repo / "global-hooks" / "confront_closes.py")
    return repo


@pytest.mark.parametrize(
    ("hook_dir", "hook", "recipe"),
    [
        ("repo-hooks", "pre-commit", "test-commit"),
        ("repo-hooks", "pre-push", "test-push"),
    ],
)
def test_ai_review_ci_hooks_skip_linked_ai_review_ci_worktrees(
    hook_source_repo: pathlib.Path,
    tmp_path: pathlib.Path,
    hook_dir: str,
    hook: str,
    recipe: str,
) -> None:
    worktree = tmp_path / "ai-review-ci-worktree"
    subprocess.run(
        ["git", "-C", str(hook_source_repo), "worktree", "add", "-q", str(worktree)],
        env=git_test_env(),
        check=True,
    )
    (worktree / "justfile").write_text(f"{recipe}:\n    @echo should-not-run\n")
    write_open_run(worktree)

    env = git_test_env(PATH=path_with_only(tmp_path, "sh", "git", "readlink", "dirname", "date", "python3", "uv", "mktemp", "cat", "rm"))
    result = subprocess.run(
        hook_command(hook_source_repo / hook_dir / hook, worktree),
        cwd=worktree,
        input="",
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "should-not-run" not in result.stdout


@pytest.mark.parametrize(
    ("hook_dir", "hook", "recipe"),
    [
        ("repo-hooks", "pre-commit", "test-commit"),
        ("repo-hooks", "pre-push", "test-push"),
    ],
)
def test_ai_review_ci_hooks_still_run_in_downstream_repos(
    hook_source_repo: pathlib.Path,
    tmp_path: pathlib.Path,
    hook_dir: str,
    hook: str,
    recipe: str,
) -> None:
    downstream = tmp_path / "downstream"
    downstream.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=downstream, env=git_test_env(), check=True)
    (downstream / "justfile").write_text(f"{recipe}:\n    @echo downstream-ran\n")
    write_open_run(downstream)

    result = subprocess.run(
        hook_command(hook_source_repo / hook_dir / hook, downstream),
        cwd=downstream,
        input="",
        env=git_test_env(),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "downstream-ran" in result.stdout


@pytest.mark.parametrize("installation", ["global", "repo"])
@pytest.mark.parametrize("fork", [False, True])
def test_pre_commit_preserves_pathspec_temporary_index(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, installation: str, fork: bool) -> None:
    """The checker reads Git's temporary --only index without mutating other work."""
    hooks_path = hook_source_repo / "repo-hooks"
    if installation == "global":
        hooks_path = tmp_path / "global-hooks-dir"
        config = tmp_path / "isolated.gitconfig"
        subprocess.run(
            ["just", "--justfile", str(ROOT / "justfile"), "install-global-hooks"],
            cwd=ROOT,
            env=git_test_env(GIT_CONFIG_GLOBAL=str(config), GIT_GLOBAL_HOOKS_DIR=str(hooks_path)),
            check=True,
        )
        assert (hooks_path / "pre-commit").resolve() == ROOT / "repo-hooks" / "pre-commit"
        assert subprocess.check_output(
            ["git", "config", "--global", "core.hooksPath"],
            env=git_test_env(GIT_CONFIG_GLOBAL=str(config)), text=True,
        ).strip() == str(hooks_path)
    downstream = tmp_path / "pathspec-downstream"
    downstream.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=downstream, env=git_test_env(), check=True)
    (downstream / "justfile").write_text(delegating_justfile(hook_source_repo))
    write_open_run(downstream)
    if fork:
        subprocess.run(["git", "remote", "add", "origin", "https://github.com/dzackgarza/fork.git"], cwd=downstream, env=git_test_env(), check=True)
        _cache_upstream_owner(downstream, "jlevy")
    for key, value in (("user.name", "Test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false")):
        subprocess.run(["git", "config", key, value], cwd=downstream, env=git_test_env(), check=True)
    for name in ("sibling.py", "mine.py"):
        (downstream / name).write_text("def f(x): return x\\n".replace("\\n", "\n"))
    subprocess.run(["git", "add", "."], cwd=downstream, env=git_test_env(), check=True)
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "base"],
        cwd=downstream,
        env=git_test_env(),
        check=True,
    )
    subprocess.run(["git", "config", "core.hooksPath", str(hooks_path)], cwd=downstream, env=git_test_env(), check=True)

    (downstream / "sibling.py").write_text("def broken(:\\n".replace("\\n", "\n"))
    subprocess.run(["git", "add", "sibling.py"], cwd=downstream, env=git_test_env(), check=True)
    (downstream / "mine.py").write_text("def f(x): return x + 1\\n".replace("\\n", "\n"))
    result = subprocess.run(
        ["git", "commit", "--only", "mine.py", "-m", "pathspec commit"],
        cwd=downstream,
        env=git_test_env(),
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Staged syntax: 1 file(s)" in result.stderr
    assert subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        cwd=downstream,
        env=git_test_env(),
        text=True,
        capture_output=True,
        check=True,
    ).stdout.splitlines() == ["sibling.py"]

    (downstream / "mine.py").write_text("def broken(:\\n".replace("\\n", "\n"))
    rejected = subprocess.run(
        ["git", "commit", "--only", "mine.py", "-m", "invalid candidate"],
        cwd=downstream,
        env=git_test_env(),
        text=True,
        capture_output=True,
    )
    assert rejected.returncode == 1, rejected.stdout + rejected.stderr
    assert "mine.py" in rejected.stderr
    assert subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        cwd=downstream,
        env=git_test_env(),
        text=True,
        capture_output=True,
        check=True,
    ).stdout.splitlines() == ["sibling.py"]

    if fork:
        (downstream / "justfile").write_text("build:\n    @true\n")
        subprocess.run(["git", "add", "justfile"], cwd=downstream, env=git_test_env(), check=True)
        mismatch = subprocess.run(
            ["git", "commit", "--only", "mine.py", "-m", "wired temporary index"],
            cwd=downstream,
            env=git_test_env(),
            text=True,
            capture_output=True,
        )
        assert mismatch.returncode != 0, mismatch.stdout + mismatch.stderr
        assert "candidate Justfile recipe graph differs" in mismatch.stderr
        staged = subprocess.check_output(["git", "diff", "--cached", "--name-only"], cwd=downstream, env=git_test_env(), text=True)
        assert staged.splitlines() == ["justfile", "sibling.py"]


def hook_command(hook: pathlib.Path, repo: pathlib.Path) -> list[str]:
    if hook.name != "pre-push":
        return [str(hook)]
    origin = subprocess.run(["git", "config", "--get", "remote.origin.url"], cwd=repo, env=git_test_env(), text=True, capture_output=True, check=False).stdout.strip()
    return [str(hook), str(repo), origin or f"https://github.com/dzackgarza/{repo.name}.git"]


def delegating_justfile(hook_source_repo: pathlib.Path) -> str:
    """The thin downstream justfile that AGENTS.md prescribes."""
    central = hook_source_repo / "justfiles" / "qc-tooling.just"
    return "".join(f"{recipe}:\n    @just -f {central} -d . {recipe}\n\n" for recipe in ("test-commit", "test-push"))


def path_with_only(tmp_path: pathlib.Path, *commands: str) -> str:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for command in commands:
        target = shutil.which(command)
        assert target is not None, f"required command missing for test setup: {command}"
        (bin_dir / command).symlink_to(target)
    return str(bin_dir)


def _write_run(repo: pathlib.Path, run_id: str, status: str) -> None:
    run = repo / ".specify" / "workflows" / "runs" / run_id
    run.mkdir(parents=True)
    (run / "state.json").write_text(json.dumps({"run_id": run_id, "status": status}))


def write_open_run(repo: pathlib.Path) -> None:
    _write_run(repo, "6067d297", "paused")


def _init_downstream(path: pathlib.Path, recipe: str, body: str, remote: str | None = None) -> pathlib.Path:
    _init_repo(path, recipe, body, remote)
    write_open_run(path)
    return path


def _init_repo(path: pathlib.Path, recipe: str, body: str, remote: str | None = None) -> pathlib.Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, env=git_test_env(), check=True)
    if remote is not None:
        subprocess.run(["git", "remote", "add", "origin", remote], cwd=path, env=git_test_env(), check=True)
    (path / "justfile").write_text(f"{recipe}:\n    {body}\n")
    return path


BYPASS_HOOKS = [
    ("repo-hooks", "pre-commit", "test-commit"),
    ("repo-hooks", "pre-push", "test-push"),
]


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
def test_hooks_skip_wiki_repositories(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str) -> None:
    wiki = _init_downstream(tmp_path / "research.wiki", recipe, "@echo should-not-run")
    env = git_test_env(PATH=path_with_only(tmp_path, "sh", "git", "readlink", "dirname", "date", "python3", "uv", "mktemp", "cat", "rm"))
    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, wiki), cwd=wiki, env=env, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "should-not-run" not in result.stdout
    assert "wiki repository" in result.stderr


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
def test_hooks_skip_repos_not_under_dzackgarza(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str) -> None:
    foreign = _init_downstream(tmp_path / "foreign", recipe, "@echo should-not-run", remote="https://github.com/someoneelse/foo.git")
    env = git_test_env(PATH=path_with_only(tmp_path, "sh", "git", "readlink", "dirname", "date", "python3", "uv", "mktemp", "cat", "rm"))
    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, foreign), cwd=foreign, env=env, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "should-not-run" not in result.stdout
    assert "not under the dzackgarza account" in result.stderr


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
def test_hooks_still_gate_dzackgarza_repos(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str) -> None:
    owned = _init_downstream(tmp_path / "owned", recipe, "@echo owned-ran", remote="https://github.com/dzackgarza/foo.git")
    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, owned), cwd=owned, env=git_test_env(), text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "owned-ran" in result.stdout


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
def test_hooks_run_the_recipe_of_the_repository_despite_inherited_just_settings(
    hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str
) -> None:
    """An agent session exports the justfile of the project that it started in."""
    other = _init_repo(tmp_path / "other", recipe, "@echo other-ran")
    owned = _init_downstream(tmp_path / "owned", recipe, "@echo owned-ran", remote="https://github.com/dzackgarza/foo.git")
    env = git_test_env(JUST_JUSTFILE=str(other / "justfile"), JUST_WORKING_DIRECTORY=str(other))
    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, owned), cwd=owned, env=env, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "owned-ran" in result.stdout
    assert "other-ran" not in result.stdout


@pytest.mark.parametrize("delegated", [False, True])
def test_commit_failure_recommends_reasoning_skills(
    hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, delegated: bool
) -> None:
    gated = _init_downstream(tmp_path / "gated", "test-commit", '@printf "caller diagnostic\\n"; printf "explanation without location\\n" >&2; exit 17')
    home = tmp_path / "home"
    (home / "ai" / "hooks").mkdir(parents=True)
    (home / "ai" / "hooks" / "pre-commit-failed.md").write_text("Load systematic-debugging and known-solution-first before the next edit.\n")
    if delegated:
        central = hook_source_repo / "justfiles" / "qc-tooling.just"
        central.write_text((gated / "justfile").read_text())
        (gated / "justfile").write_text(f"test-commit:\n    @just -f {central} -d . test-commit\n")
    result = subprocess.run(
        [str(hook_source_repo / "repo-hooks/pre-commit")],
        cwd=gated, env=git_test_env(HOME=str(home)), text=True, capture_output=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "caller diagnostic" in result.stdout
    assert "explanation without location" in result.stderr
    assert "systematic-debugging" in result.stderr
    assert "known-solution-first" in result.stderr
    (gated / "justfile").write_text("test-commit:\n    @true\n")
    passed = subprocess.run(
        [str(hook_source_repo / "repo-hooks/pre-commit")],
        cwd=gated, env=git_test_env(HOME=str(home)), text=True, capture_output=True,
    )
    assert passed.returncode == 0, passed.stdout + passed.stderr
    assert "systematic-debugging" not in passed.stderr


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
def test_hooks_fail_when_the_repo_recipe_fails(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str) -> None:
    gated = _init_downstream(tmp_path / "gated", recipe, "@exit 1", remote="https://github.com/dzackgarza/foo.git")
    (gated / "broken.py").write_text("def broken(:\\n".replace("\\n", "\n"))
    subprocess.run(["git", "add", "broken.py"], cwd=gated, env=git_test_env(), check=True)
    stdin = ""
    if hook == "pre-push":
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "invalid outgoing tree"],
            cwd=gated,
            env=git_test_env(),
            check=True,
        )
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=gated, text=True).strip()
        stdin = f"refs/heads/main {sha} refs/heads/main {'0' * 40}\n"
    result = subprocess.run(
        hook_command(hook_source_repo / hook_dir / hook, gated),
        cwd=gated,
        env=git_test_env(),
        input=stdin,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"gate failed: just {recipe}" in result.stderr
    assert "red-commit" not in result.stderr
    assert "xfail" not in result.stderr


def _cache_upstream_owner(repo: pathlib.Path, owner: str) -> None:
    """Record the resolved fork origin the way the hook itself caches it."""
    subprocess.run(
        ["git", "config", "--local", "ai-review-ci.upstream-owner", owner],
        cwd=repo,
        env=git_test_env(),
        check=True,
    )


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
@pytest.mark.parametrize("has_justfile", [False, True])
def test_hooks_skip_unwired_forks_of_third_party_upstreams(
    hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str, has_justfile: bool
) -> None:
    fork = _init_downstream(tmp_path / "sage", "build", "@exit 1", remote="https://github.com/dzackgarza/sage.git")
    if not has_justfile:
        (fork / "justfile").unlink()
        (tmp_path / "justfile").write_text(f"{recipe}:\n    @exit 1\n")
    _cache_upstream_owner(fork, "sagemath")

    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, fork), cwd=fork, env=git_test_env(), text=True, capture_output=True, check=False)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "fork of sagemath" in result.stderr


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
@pytest.mark.parametrize("filename", ["justfile", "Justfile", ".justfile"])
def test_hooks_gate_qc_wired_third_party_forks(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str, filename: str) -> None:
    fork = _init_downstream(tmp_path / "flowmark", recipe, "@exit 1", remote="https://github.com/dzackgarza/flowmark.git")
    (fork / "justfile").unlink()
    (fork / filename).write_text(delegating_justfile(hook_source_repo))
    _cache_upstream_owner(fork, "jlevy")
    (fork / "broken.py").write_text("def broken(:\n")
    subprocess.run(["git", "add", "broken.py"], cwd=fork, env=git_test_env(), check=True)
    stdin = ""
    if hook == "pre-push":
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "invalid outgoing tree"],
            cwd=fork,
            env=git_test_env(),
            check=True,
        )
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=fork, text=True).strip()
        stdin = f"refs/heads/main {sha} refs/heads/main {'0' * 40}\n"
    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, fork), cwd=fork, env=git_test_env(), input=stdin, text=True, capture_output=True, check=False)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "broken.py" in result.stderr
    assert f"gate failed: just {recipe}" in result.stderr


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
def test_hooks_accept_valid_qc_wired_third_party_forks(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str) -> None:
    fork = _init_downstream(tmp_path / "flowmark", recipe, "@true", remote="https://github.com/dzackgarza/flowmark.git")
    _cache_upstream_owner(fork, "jlevy")
    (fork / "justfile").write_text("[private]\n" + f"{recipe}:\n    @echo gate-ran\n")
    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, fork), cwd=fork, env=git_test_env(), text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "gate-ran" in result.stdout


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
@pytest.mark.parametrize("malformed", [False, True])
def test_hooks_do_not_exempt_incomplete_fork_gate_config(
    hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str, malformed: bool
) -> None:
    other_recipe = "test-push" if recipe == "test-commit" else "test-commit"
    fork = _init_downstream(tmp_path / "flowmark", other_recipe, "@true", remote="https://github.com/dzackgarza/flowmark.git")
    _cache_upstream_owner(fork, "jlevy")
    if malformed:
        (fork / "justfile").write_text("test-commit: [\n")
    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, fork), cwd=fork, env=git_test_env(), text=True, capture_output=True, check=False)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"gate failed: just {recipe}" in result.stderr
    if malformed:
        assert "cannot inspect fork's justfile" in result.stderr


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
def test_hooks_gate_a_repo_that_is_not_a_fork(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str) -> None:
    owned = _init_downstream(tmp_path / "owned", recipe, "@echo owned-ran", remote="https://github.com/dzackgarza/foo.git")
    _cache_upstream_owner(owned, "none")

    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, owned), cwd=owned, env=git_test_env(), text=True, capture_output=True, check=False)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "owned-ran" in result.stdout


@pytest.mark.parametrize(("hook_dir", "hook", "recipe"), BYPASS_HOOKS)
def test_hooks_gate_a_fork_of_another_repo_in_the_account(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, hook_dir: str, hook: str, recipe: str) -> None:
    fork = _init_downstream(tmp_path / "own-fork", recipe, "@echo owned-ran", remote="https://github.com/dzackgarza/own-fork.git")
    _cache_upstream_owner(fork, "dzackgarza")

    result = subprocess.run(hook_command(hook_source_repo / hook_dir / hook, fork), cwd=fork, env=git_test_env(), text=True, capture_output=True, check=False)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "owned-ran" in result.stdout


def test_pre_push_checks_committed_tree_and_not_empty_index(
    hook_source_repo: pathlib.Path,
    tmp_path: pathlib.Path,
) -> None:
    """A prior commit's syntax defect cannot disappear at the next push."""
    source = tmp_path / "source"
    destination = tmp_path / "dzackgarza" / "remote.git"
    destination.parent.mkdir()
    source.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=source, env=git_test_env(), check=True)
    subprocess.run(["git", "init", "--bare", "-q", str(destination)], env=git_test_env(), check=True)
    subprocess.run(
        ["git", "remote", "add", "origin", str(destination)],
        cwd=source,
        env=git_test_env(),
        check=True,
    )
    subprocess.run(
        ["git", "config", "core.hooksPath", str(hook_source_repo / "repo-hooks")],
        cwd=source,
        env=git_test_env(),
        check=True,
    )
    subprocess.run(
        ["git", "config", "ai-review-ci.upstream-owner", "none"],
        cwd=source,
        env=git_test_env(),
        check=True,
    )
    (source / "justfile").write_text(delegating_justfile(hook_source_repo))

    def commit(content: str) -> str:
        (source / "module.py").write_text(content)
        subprocess.run(["git", "add", "module.py"], cwd=source, env=git_test_env(), check=True)
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "candidate"],
            cwd=source,
            env=git_test_env(),
            check=True,
        )
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()

    original = commit("def f(x): return x\n")
    initial = subprocess.run(
        ["git", "push", str(destination), "HEAD:refs/heads/main"],
        cwd=source,
        env=git_test_env(),
        capture_output=True,
        text=True,
    )
    assert initial.returncode == 0, initial.stdout + initial.stderr

    commit("def broken(:\n")
    assert (
        subprocess.run(
            ["git", "diff", "--cached", "--quiet"],
            cwd=source,
            env=git_test_env(),
        ).returncode
        == 0
    )

    rejected = subprocess.run(
        ["git", "push", str(destination), "HEAD:refs/heads/main"],
        cwd=source,
        env=git_test_env(),
        capture_output=True,
        text=True,
    )
    assert rejected.returncode != 0, rejected.stdout + rejected.stderr
    assert "module.py" in rejected.stderr
    assert "push gate failed: just test-push" in rejected.stderr
    assert (
        subprocess.check_output(
            ["git", "--git-dir", str(destination), "rev-parse", "refs/heads/main"],
            text=True,
        ).strip()
        == original
    )

    commit("def f(x): return x + 1\n")
    accepted = subprocess.run(
        ["git", "push", str(destination), "HEAD:refs/heads/main"],
        cwd=source,
        env=git_test_env(),
        capture_output=True,
        text=True,
    )
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr


def test_pre_push_rejects_configured_lfs_without_executable(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path) -> None:
    repo = _init_downstream(tmp_path / "downstream", "test-push", "@echo should-not-run")
    subprocess.run(["git", "config", "filter.lfs.required", "true"], cwd=repo, env=git_test_env(), check=True)
    env = git_test_env(PATH=path_with_only(tmp_path, "sh", "git", "readlink", "dirname", "date", "python3", "uv", "mktemp", "cat", "rm"))
    result = subprocess.run(
        hook_command(hook_source_repo / "repo-hooks" / "pre-push", repo),
        cwd=repo,
        input="",
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Git LFS is configured but git-lfs is not installed" in result.stderr
    assert "should-not-run" not in result.stdout


@pytest.mark.parametrize("mode", ["deleted", "unrelated", "noop"])
@pytest.mark.parametrize("hook", ["pre-commit", "pre-push"])
def test_wired_candidate_cannot_be_exempted_by_worktree_justfile(
    hook_source_repo: pathlib.Path,
    tmp_path: pathlib.Path,
    mode: str,
    hook: str,
) -> None:
    remote = tmp_path / "dzackgarza" / "remote.git"
    remote.parent.mkdir()
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], env=git_test_env(), check=True)
    fork = _init_downstream(tmp_path / "fork", "build", "@true", remote=str(remote))
    _cache_upstream_owner(fork, "jlevy")
    justfile = fork / "justfile"
    justfile.write_text(delegating_justfile(hook_source_repo))
    (fork / "broken.py").write_text("def broken(:\n")
    env = git_test_env()
    subprocess.run(["git", "add", "justfile", "broken.py"], cwd=fork, env=env, check=True)
    stdin = ""
    if hook == "pre-push":
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "candidate"], cwd=fork, env=env, check=True
        )
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=fork, env=env, text=True).strip()
        subprocess.run(["git", "branch", "candidate", sha], cwd=fork, env=env, check=True)
        stdin = f"refs/heads/candidate {sha} refs/heads/candidate {'0' * 40}\n"
    if mode == "deleted":
        justfile.unlink()
    elif mode == "unrelated":
        justfile.write_text("build:\n    @true\n")
    else:
        justfile.write_text("test-commit:\n    @true\n\ntest-push:\n    @true\n")
    result = subprocess.run(hook_command(hook_source_repo / "repo-hooks" / hook, fork), cwd=fork, env=env, input=stdin, text=True, capture_output=True, check=False)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "no local QC gate recipes" not in result.stderr
    assert "candidate Justfile" in result.stderr or "broken.py" in result.stderr


@pytest.mark.parametrize("optional", [False, True])
@pytest.mark.parametrize("hook", ["pre-commit", "pre-push"])
def test_imported_candidate_gate_cannot_be_replaced(
    hook_source_repo: pathlib.Path,
    tmp_path: pathlib.Path,
    optional: bool,
    hook: str,
) -> None:
    remote = tmp_path / "dzackgarza" / "remote.git"
    remote.parent.mkdir()
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], env=git_test_env(), check=True)
    fork = _init_downstream(tmp_path / "fork", "build", "@true", remote=str(remote))
    _cache_upstream_owner(fork, "jlevy")
    (fork / "justfile").write_text(f'import{"?" if optional else ""} "recipes"\n')
    (fork / "recipes").write_text(delegating_justfile(hook_source_repo))
    (fork / "broken.py").write_text("def broken(:\n")
    env = git_test_env()
    subprocess.run(["git", "add", "."], cwd=fork, env=env, check=True)
    stdin = ""
    if hook == "pre-push":
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "candidate"], cwd=fork, env=env, check=True
        )
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=fork, env=env, text=True).strip()
        stdin = f"refs/heads/main {sha} refs/heads/main {'0' * 40}\n"
    check = hook_command(hook_source_repo / "repo-hooks" / hook, fork)
    matching = subprocess.run(check, cwd=fork, env=env, input=stdin, text=True, capture_output=True, check=False)
    assert matching.returncode != 0, matching.stdout + matching.stderr
    assert "broken.py" in matching.stderr
    (fork / "recipes").write_text("build:\n    @true\n")
    replaced = subprocess.run(check, cwd=fork, env=env, input=stdin, text=True, capture_output=True, check=False)
    assert replaced.returncode != 0, replaced.stdout + replaced.stderr
    assert "candidate Justfile recipe graph differs" in replaced.stderr


def test_outgoing_wired_fork_ref_is_checked_when_head_is_unwired(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path) -> None:
    remote = tmp_path / "dzackgarza" / "remote.git"
    remote.parent.mkdir()
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], env=git_test_env(), check=True)
    fork = _init_downstream(tmp_path / "fork", "build", "@true", remote=str(remote))
    _cache_upstream_owner(fork, "jlevy")
    env = git_test_env()

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=fork, env=env, check=True)

    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    (fork / "justfile").write_text(delegating_justfile(hook_source_repo))
    (fork / "broken.py").write_text("def broken(:\n")
    git("add", ".")
    git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "wired candidate")
    git("branch", "candidate")
    git("switch", "-c", "unwired")
    (fork / "justfile").write_text("build:\n    @true\n")
    git("rm", "broken.py")
    git("add", "justfile")
    git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "unwired head")
    git("config", "core.hooksPath", str(hook_source_repo / "repo-hooks"))
    allowed = subprocess.run(["git", "push", "origin", "unwired:refs/heads/unwired"], cwd=fork, env=env, text=True, capture_output=True, check=False)
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert "no local QC gate recipes" in allowed.stderr
    rejected = subprocess.run(
        ["git", "push", "origin", "unwired:refs/heads/another-unwired", "candidate:refs/heads/candidate"], cwd=fork, env=env, text=True, capture_output=True, check=False
    )
    assert rejected.returncode != 0, rejected.stdout + rejected.stderr
    assert "candidate Justfile recipe graph differs" in rejected.stderr
    assert subprocess.run(["git", "--git-dir", str(remote), "show-ref", "--verify", "--quiet", "refs/heads/candidate"], env=env, check=False).returncode == 1


def _run_pre_commit(hook_source_repo: pathlib.Path, repo: pathlib.Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(hook_source_repo / "repo-hooks" / "pre-commit")], cwd=repo, env=git_test_env(**env), text=True, capture_output=True, check=False)


@pytest.mark.parametrize("finished_status", [None, "completed", "aborted"])
def test_pre_commit_refuses_a_working_tree_with_no_open_run(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, finished_status: str | None) -> None:
    downstream = _init_repo(tmp_path / "downstream", "test-commit", "@echo downstream-ran")
    if finished_status is not None:
        _write_run(downstream, "e96aa957", finished_status)

    result = _run_pre_commit(hook_source_repo, downstream)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "speckit-flow start WORK_UNIT" in result.stderr
    assert "spec-kit/workflows/README.md" in result.stderr


def test_pre_commit_needs_no_run_for_a_declared_trivial_task(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path) -> None:
    downstream = _init_repo(tmp_path / "downstream", "test-commit", "@echo downstream-ran")

    undeclared = _run_pre_commit(hook_source_repo, downstream)
    declared = _run_pre_commit(hook_source_repo, downstream, SPECKIT_TRIVIAL="1")

    assert undeclared.returncode == 1, undeclared.stdout + undeclared.stderr
    assert "SPECKIT_TRIVIAL=1 git commit" in undeclared.stderr
    assert declared.returncode == 0, declared.stdout + declared.stderr
    assert "downstream-ran" in declared.stdout


def test_pre_commit_needs_no_run_for_an_edit_of_the_workflow_definitions(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path) -> None:
    home = tmp_path / "home"
    ai = _init_repo(home / "ai", "test-commit", "@echo downstream-ran")
    (ai / "spec-kit" / "workflows").mkdir(parents=True)
    (ai / "spec-kit" / "workflows" / "owner-sdd.yml").write_text("schema_version: '1.0'\n")
    subprocess.run(["git", "add", "spec-kit/workflows/owner-sdd.yml"], cwd=ai, env=git_test_env(), check=True)

    definitions_only = _run_pre_commit(hook_source_repo, ai, HOME=str(home))

    subprocess.run(["git", "add", "justfile"], cwd=ai, env=git_test_env(), check=True)
    with_another_file = _run_pre_commit(hook_source_repo, ai, HOME=str(home))

    assert definitions_only.returncode == 0, definitions_only.stdout + definitions_only.stderr
    assert "downstream-ran" in definitions_only.stdout
    assert with_another_file.returncode == 1, with_another_file.stdout + with_another_file.stderr


@pytest.mark.host_boundary
def test_intake_only_workflow_cannot_authorize_commit(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path) -> None:
    repo = _init_repo(tmp_path / "intake-only", "test-commit", "@true", remote="https://github.com/dzackgarza/chat-on-steroids.git")
    workflow = pathlib.Path.home() / "ai/spec-kit/workflows/owner-sdd.yml"
    native = subprocess.run(["specify", "workflow", "run", str(workflow), "--input", "work_unit=intake-only regression", "--json"],
                            cwd=repo, env=git_test_env(), text=True, capture_output=True, check=True)
    state = json.loads(native.stdout)
    assert state["gate"]["step_id"] == "intake"
    subprocess.run(["git", "add", "justfile"], cwd=repo, env=git_test_env(), check=True)
    result = _run_pre_commit(hook_source_repo, repo)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "native Spec Kit workflow stage" in result.stderr


def test_push_uses_actual_fork_destination(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path) -> None:
    destination = tmp_path / "dzackgarza" / "remote.git"
    destination.parent.mkdir()
    subprocess.run(["git", "init", "--bare", "-q", str(destination)], env=git_test_env(), check=True)
    repo = _init_repo(tmp_path / "fork", "test-push", "@exit 1", remote="https://github.com/upstream/example.git")
    env = git_test_env()
    subprocess.run(["git", "remote", "add", "fork", str(destination)], cwd=repo, env=env, check=True)
    subprocess.run(["git", "add", "justfile"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "candidate"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "core.hooksPath", str(hook_source_repo / "repo-hooks")], cwd=repo, env=env, check=True)
    result = subprocess.run(["git", "push", "fork", "HEAD:refs/heads/main"], cwd=repo, env=env, text=True, capture_output=True, check=False)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "test-push" in result.stderr
    assert subprocess.run(["git", "--git-dir", str(destination), "show-ref", "--verify", "--quiet", "refs/heads/main"], env=env).returncode != 0


def _commit_files(repo: pathlib.Path, *names: str) -> str:
    for name in names:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(f"{name}\n")
    subprocess.run(["git", "add", *names], cwd=repo, env=git_test_env(), check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-q", "-m", "candidate"], cwd=repo, env=git_test_env(), check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, env=git_test_env(), text=True).strip()


@pytest.mark.parametrize(("staged", "gated"), [(["TODO.md", "docs/guide.md"], False), (["TODO.md", "module.rs"], True), ([], True)])
def test_pre_commit_skips_every_check_only_for_a_documentation_only_commit(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, staged: list[str], gated: bool) -> None:
    downstream = _init_repo(tmp_path / "downstream", "test-commit", "@echo gate-ran")
    for name in staged:
        (downstream / name).parent.mkdir(parents=True, exist_ok=True)
        (downstream / name).write_text("text\n")
        subprocess.run(["git", "add", name], cwd=downstream, env=git_test_env(), check=True)

    undeclared = _run_pre_commit(hook_source_repo, downstream)
    declared = _run_pre_commit(hook_source_repo, downstream, SPECKIT_TRIVIAL="1")

    assert undeclared.returncode == int(gated), undeclared.stdout + undeclared.stderr
    assert declared.returncode == 0, declared.stdout + declared.stderr
    assert ("gate-ran" in declared.stdout) == gated


def test_pre_commit_gates_source_renamed_to_documentation(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path) -> None:
    downstream = _init_repo(tmp_path / "downstream", "test-commit", "@echo gate-ran")
    _commit_files(downstream, "module.rs")
    subprocess.run(["git", "mv", "module.rs", "module.md"], cwd=downstream, env=git_test_env(), check=True)

    result = _run_pre_commit(hook_source_repo, downstream, SPECKIT_TRIVIAL="1")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "gate-ran" in result.stdout


@pytest.mark.parametrize(("outgoing", "gated"), [([["TODO.md"], ["docs/guide.md"]], False), ([["TODO.md"], ["module.rs"]], True)])
def test_pre_push_skips_qc_only_for_documentation_only_commits(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path, outgoing: list[list[str]], gated: bool) -> None:
    downstream = _init_repo(tmp_path / "dzackgarza" / "downstream", "test-push", "@echo gate-ran")
    published = _commit_files(downstream, "base.rs")
    for names in outgoing:
        head = _commit_files(downstream, *names)

    def push(old: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            hook_command(hook_source_repo / "repo-hooks" / "pre-push", downstream),
            cwd=downstream,
            input=f"refs/heads/main {head} refs/heads/main {old}\n",
            env=git_test_env(),
            text=True,
            capture_output=True,
            check=False,
        )

    update = push(published)
    new_branch = push("0" * 40)

    assert update.returncode == 0, update.stdout + update.stderr
    assert ("gate-ran" in update.stdout) == gated
    assert "gate-ran" in new_branch.stdout, new_branch.stdout + new_branch.stderr


def test_pre_push_runs_no_check_for_a_push_that_git_will_refuse(hook_source_repo: pathlib.Path, tmp_path: pathlib.Path) -> None:
    downstream = _init_repo(tmp_path / "dzackgarza" / "downstream", "test-push", "@echo gate-ran")
    head = _commit_files(downstream, "base.rs")
    result = subprocess.run(
        hook_command(hook_source_repo / "repo-hooks" / "pre-push", downstream),
        cwd=downstream,
        input=f"refs/heads/main {head} refs/heads/main {'ab' * 20}\n",
        env=git_test_env(),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "gate-ran" not in result.stdout
    assert "refs/heads/main on the remote has commits that this clone lacks" in result.stderr
