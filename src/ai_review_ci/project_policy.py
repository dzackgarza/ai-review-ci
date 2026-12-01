"""Resolve owner-authorized scanner exceptions from live project metadata."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ai_review_ci.doctor import _github_repo


class RepositoryTopics(BaseModel):
    model_config = ConfigDict(strict=True)
    names: list[str]


def ast_grep_arguments(target: Path) -> tuple[str, ...]:
    identity = subprocess.run(["git", "remote"], cwd=target, capture_output=True, text=True, check=False)
    if identity.returncode != 0:
        return ()
    remotes = identity.stdout.splitlines()
    if "origin" not in remotes:
        return ()
    remote = subprocess.check_output(["git", "remote", "get-url", "origin"], cwd=target, text=True).strip()
    repository = _github_repo(remote)
    if not repository:
        return ()
    if os.environ.get("GITHUB_ACTIONS") == "true" and "GH_TOKEN" not in os.environ:
        if repository.casefold() != os.environ["GITHUB_REPOSITORY"].casefold():
            raise ValueError(f"Project policy metadata belongs to a different repository: {repository}")
        payload = (Path(os.environ["RUNNER_TEMP"]) / "ai-review-ci-repository-topics.json").read_bytes()
    else:
        payload = subprocess.check_output(
            ["gh", "api", "--method", "GET", f"repos/{repository}/topics"], cwd=target, timeout=30
        )
    topics = RepositoryTopics.model_validate_json(payload)
    if "in-progress-database" in topics.names:
        print(f"Project {repository}: in-progress-database exempts no-field-default.", file=sys.stderr)
        return ("--off=no-field-default",)
    return ()


if __name__ == "__main__":
    for argument in ast_grep_arguments(Path.cwd()):
        print(argument)
