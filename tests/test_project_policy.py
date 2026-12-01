"""Project-tag exceptions use live GitHub metadata and the real scanner."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.gh_boundary
def test_database_topic_exempts_only_field_defaults(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/dzackgarza/lattice-database.git"], cwd=tmp_path, check=True)
    source = tmp_path / "record.py"
    source.write_text("from pydantic import BaseModel, Field\nclass Record(BaseModel):\n    unknown: int | None = Field(default=None)\n")
    subprocess.run(["git", "add", "record.py"], cwd=tmp_path, check=True)
    command = ["just", "-f", str(ROOT / "justfiles" / "python.just"), "-d", str(tmp_path), "_ast-grep"]
    tagged = subprocess.run(command, capture_output=True, text=True, check=False)
    assert tagged.returncode == 0, tagged.stdout + tagged.stderr
    source.write_text(source.read_text() + "\ndef configure(verbose: bool) -> None:\n    pass\n")
    subprocess.run(["git", "add", "record.py"], cwd=tmp_path, check=True)
    other_rule = subprocess.run(command, capture_output=True, text=True, check=False)
    assert other_rule.returncode != 0
    assert "no-boolean-param" in other_rule.stdout + other_rule.stderr
    assert "error[no-field-default]" not in other_rule.stdout + other_rule.stderr
    subprocess.run(["git", "remote", "set-url", "origin", "https://github.com/dzackgarza/ai-review-ci.git"], cwd=tmp_path, check=True)
    untagged = subprocess.run(command, capture_output=True, text=True, check=False)
    assert untagged.returncode != 0
    assert "no-field-default" in untagged.stdout + untagged.stderr
    subprocess.run(["git", "remote", "set-url", "origin", "https://github.com/dzackgarza/ai-review-ci-missing-topic-proof-20261016.git"], cwd=tmp_path, check=True)
    unavailable = subprocess.run(command, capture_output=True, text=True, check=False)
    assert unavailable.returncode != 0
    assert "HTTP 404" in unavailable.stdout + unavailable.stderr
    assert "exempts no-field-default" not in unavailable.stdout + unavailable.stderr

@pytest.mark.gh_boundary
def test_tokenless_hosted_scanner_uses_scoped_live_topic_metadata(tmp_path: Path) -> None:
    repository = "dzackgarza/lattice-database"
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    subprocess.run(["git", "init", "--quiet", str(checkout)], check=True)
    subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{repository}.git"], cwd=checkout, check=True)
    source = checkout / "record.py"
    source.write_text("from pydantic import BaseModel, Field\nclass Record(BaseModel):\n    unknown: int | None = Field(default=None)\n")
    subprocess.run(["git", "add", "record.py"], cwd=checkout, check=True)
    metadata = tmp_path / "ai-review-ci-repository-topics.json"
    metadata.write_bytes(subprocess.check_output(["gh", "api", "--method", "GET", f"repos/{repository}/topics"], timeout=30))
    env = {key: value for key, value in os.environ.items() if key not in ("GH_TOKEN", "GITHUB_TOKEN")}
    env.update(GITHUB_ACTIONS="true", GITHUB_REPOSITORY=repository, RUNNER_TEMP=str(tmp_path))
    command = ["just", "-f", str(ROOT / "justfiles" / "python.just"), "-d", str(checkout), "_ast-grep"]
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "exempts no-field-default" in result.stderr
    source.write_text(source.read_text() + "\ndef configure(verbose: bool) -> None:\n    pass\n")
    rejected = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    assert rejected.returncode != 0
    assert "no-boolean-param" in rejected.stdout + rejected.stderr
    source.write_text(source.read_text().split("\ndef configure")[0])
    subprocess.run(["git", "remote", "set-url", "origin", "https://github.com/dzackgarza/ai-review-ci.git"], cwd=checkout, check=True)
    wrong_repository = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    assert wrong_repository.returncode != 0
    assert "different repository" in wrong_repository.stderr
    assert "exempts no-field-default" not in wrong_repository.stderr
    subprocess.run(["git", "remote", "set-url", "origin", f"https://github.com/{repository}.git"], cwd=checkout, check=True)
    metadata.unlink()
    missing = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    assert missing.returncode != 0
    assert "FileNotFoundError" in missing.stderr
    assert "exempts no-field-default" not in missing.stderr
