"""Installed hooks use prepared tools and enforce the actual staged payload."""

import subprocess
from pathlib import Path

from tests.test_hooks import delegating_justfile, git_test_env, path_with_only, write_open_run
from tests.test_hooks import hook_source_repo as hook_source_fixture

hook_source_repo = hook_source_fixture


def test_prepared_hook_needs_no_package_manager_and_keeps_comment_check(hook_source_repo: Path, tmp_path: Path) -> None:
    target = tmp_path / "downstream"
    target.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=target, env=git_test_env(), check=True)
    (target / "justfile").write_text(delegating_justfile(hook_source_repo))
    write_open_run(target)
    source = target / "source.py"
    source.write_text("value = 3\n")
    subprocess.run(["git", "add", "justfile", "source.py"], cwd=target, env=git_test_env(), check=True)
    source.write_text("value = 3\n# unstaged comment\n")
    env = git_test_env(PATH=path_with_only(tmp_path, "sh", "git", "readlink", "dirname", "date", "python3", "mktemp", "cat", "rm", "just", "bash"))
    command = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", f"core.hooksPath={hook_source_repo / 'repo-hooks'}", "commit", "-m", "prepared hook"]
    accepted = subprocess.run(command, cwd=target, env=env, capture_output=True, text=True)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    committed = subprocess.check_output(["git", "show", "HEAD:source.py"], cwd=target, env=git_test_env(), text=True)
    assert committed == "value = 3\n"
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=target, env=git_test_env())
    subprocess.run(["git", "add", "source.py"], cwd=target, env=git_test_env(), check=True)
    rejected = subprocess.run(command, cwd=target, env=env, capture_output=True, text=True)
    assert rejected.returncode == 1, rejected.stdout + rejected.stderr
    assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=target, env=git_test_env()) == head
