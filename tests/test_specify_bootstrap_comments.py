import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from tests.test_hooks import delegating_justfile, git_test_env, hook_source_repo, write_open_run


@pytest.mark.parametrize(("fixture_name", "relative"), [
    ("setup-plan.sh.txt", ".specify/scripts/bash/setup-plan.sh"),
    ("workflow.yml.txt", ".specify/workflows/speckit/workflow.yml"),
])
def test_specify_bootstrap_accepts_only_unchanged_upstream_assets(
    hook_source_repo: Path, tmp_path: Path, fixture_name: str, relative: str,
) -> None:
    repo = tmp_path / "downstream"
    repo.mkdir()
    env = git_test_env()
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    for key, value in (
        ("user.name", "Test"), ("user.email", "test@example.com"),
        ("core.hooksPath", str(hook_source_repo / "repo-hooks")),
        ("ai-review-ci.upstream-owner", "none"),
    ):
        subprocess.run(["git", "config", key, value], cwd=repo, env=env, check=True)
    subprocess.run(
        ["git", "remote", "add", "origin", "https://github.com/dzackgarza/specify-boundary-test.git"],
        cwd=repo, env=env, check=True,
    )
    (repo / "justfile").write_text(delegating_justfile(hook_source_repo))
    write_open_run(repo)
    source = (Path(__file__).parent / "fixtures/specify-1.4.4" / fixture_name).read_bytes()
    asset = repo / relative
    asset.parent.mkdir(parents=True)
    asset.write_bytes(source)
    subprocess.run(["git", "add", "--", "justfile", relative], cwd=repo, env=env, check=True)
    modified = source + b"\n# authored explanation\n"
    asset.write_bytes(modified)
    committed = subprocess.run(
        ["git", "commit", "-qm", "Install native upstream bootstrap"],
        cwd=repo, env=env, text=True, capture_output=True,
    )
    assert committed.returncode == 0, committed.stdout + committed.stderr
    assert asset.read_bytes() == modified
    manifest = repo / ".specify/integrations/speckit.manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        "integration": "speckit", "version": "1.4.4",
        "files": {relative: hashlib.sha256(modified).hexdigest()},
    }))
    subprocess.run(
        ["git", "add", "--", relative, str(manifest)], cwd=repo, env=env, check=True,
    )
    rejected = subprocess.run(
        ["git", "commit", "-qm", "Modify generated source"],
        cwd=repo, env=env, text=True, capture_output=True,
    )
    assert rejected.returncode != 0, rejected.stdout + rejected.stderr
    assert f"{relative}:" in rejected.stderr
    assert "remove code comment" in rejected.stderr
    asset.write_bytes(source)
    authored = repo / "src" / asset.name
    authored.parent.mkdir()
    authored.write_bytes(source)
    subprocess.run(
        ["git", "add", "--", relative, "src"], cwd=repo, env=env, check=True,
    )
    misplaced = subprocess.run(
        ["git", "commit", "-qm", "Copy content into authored source"],
        cwd=repo, env=env, text=True, capture_output=True,
    )
    assert misplaced.returncode != 0, misplaced.stdout + misplaced.stderr
    assert f"src/{asset.name}:" in misplaced.stderr
    assert "remove code comment" in misplaced.stderr
