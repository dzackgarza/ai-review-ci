from pathlib import Path
import subprocess

import pytest

from tests.test_justfiles import commit_without_hooks, init_git_repo, run_git


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("linked", [False, True])
def test_snapshot_git_context_with_mounted_source(tmp_path: Path, linked: bool) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    init_git_repo(repository)
    (repository / "source.py").write_text("VALUE = 7\n")
    run_git(repository, "add", "source.py").check_returncode()
    commit_without_hooks(repository, "fixture source")
    run_git(repository, "tag", "v1").check_returncode()
    run_git(repository, "config", "fixture.secret", "not-for-build").check_returncode()
    source = repository
    if linked:
        source = tmp_path / "linked"
        run_git(repository, "worktree", "add", "--detach", str(source), "HEAD").check_returncode()
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    init_git_repo(unrelated)
    snapshot = tmp_path / "capture" / "snapshot"
    snapshot.mkdir(parents=True)
    (snapshot / "source.py").write_bytes((source / "source.py").read_bytes())
    script = """
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import aislop_gate
source, snapshot, unrelated = map(Path, sys.argv[2:])
run = subprocess.run

def simulate_mounted_owner(command, *args, **kwargs):
    if kwargs.get('cwd') == source:
        kwargs['env'] = {**kwargs['env'], 'GIT_TEST_ASSUME_DIFFERENT_OWNER': '1'}
        if 'clone' in command:
            denied = run(['git', '-C', str(unrelated), 'rev-parse', '--git-dir'],
                         env=kwargs['env'], capture_output=True, text=True)
            assert denied.returncode != 0 and 'dubious ownership' in denied.stderr, denied.stderr
    return run(command, *args, **kwargs)

with patch.object(subprocess, 'run', simulate_mounted_owner):
    aislop_gate._snapshot_git_context(source, snapshot)
"""
    result = subprocess.run(
        ["uv", "run", "--no-project", "--python", "3.14", "--with", "packaging", "--with", "tomli-w",
         "python", "-c", script, str(ROOT / "tool-artifacts/scripts"), str(source), str(snapshot), str(unrelated)],
        cwd=tmp_path, capture_output=True, text=True, check=False, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert run_git(snapshot, "describe", "--tags", "--exact-match").stdout.strip() == "v1"
    assert run_git(snapshot, "rev-parse", "HEAD").stdout == run_git(source, "rev-parse", "HEAD").stdout
    assert run_git(snapshot, "status", "--porcelain").stdout == ""
    assert run_git(snapshot, "remote").stdout == ""
    assert run_git(snapshot, "config", "--local", "--get", "fixture.secret").returncode != 0
