"""The release resolver names the published image and the develop revision it was built from."""

import json
import os
from pathlib import Path
import subprocess
import sys

from tests.test_sage_docker_update import git


ROOT = Path(__file__).resolve().parents[1]
IMAGE = "ghcr.io/dzackgarza/sage@sha256:" + "c" * 64


class Develop:
    def __init__(self, tmp_path: Path) -> None:
        self.home = tmp_path / "home"
        self.origin = tmp_path / "origin"
        self.origin.mkdir()
        git("init", "-q", "-b", "develop", cwd=self.origin)
        self.revision = self.push({
            "src/sage/all.py": "from sage.rings.all import *\n",
            "docker/SAGE-ENVIRONMENT.md": "# Sage environment\n",
        })
        tree = self.home / "Dropbox/repos/sage"
        tree.parent.mkdir(parents=True)
        git("clone", "-q", str(self.origin), str(tree), cwd=tmp_path)
        record = json.dumps([{"RepoDigests": [IMAGE], "Config": {"Labels": {"org.opencontainers.image.revision": self.revision}}}])
        self.bin_dir = tmp_path / "bin"
        self.bin_dir.mkdir()
        (tmp_path / "record.json").write_text(record)
        docker = self.bin_dir / "docker"
        docker.write_text(
            "#!/bin/sh\n"
            'case "$*" in\n'
            '"pull --quiet ghcr.io/dzackgarza/sage:develop") exit 0 ;;\n'
            f'"image inspect ghcr.io/dzackgarza/sage:develop") exec cat {tmp_path}/record.json ;;\n'
            "esac\n"
            'echo "unexpected runtime request: $*" >&2\n'
            "exit 97\n"
        )
        docker.chmod(0o755)

    def push(self, files: dict[str, str]) -> str:
        for name, text in files.items():
            path = self.origin / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        git("add", *files, cwd=self.origin)
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", "commit", "-qm", "change", cwd=self.origin)
        return git("rev-parse", "HEAD", cwd=self.origin)

    def resolve(self) -> subprocess.CompletedProcess[str]:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment.update(
            HOME=str(self.home), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
            PATH=f"{self.bin_dir}:{Path(sys.executable).parent}:{os.environ['PATH']}",
        )
        command = ["uv", "run", "--script", str(ROOT / "scripts" / "sage-cloud.py")]
        return subprocess.run(command, env=environment, text=True, capture_output=True, check=False, timeout=60)


def test_resolver_names_the_image_revision_when_develop_has_moved_past_it(tmp_path: Path) -> None:
    develop = Develop(tmp_path)
    develop.push({"src/sage/all.py": "from sage.rings.all import *\nfrom sage.modules.all import *\n"})

    result = develop.resolve()

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == f"{IMAGE} {develop.revision}\n"


def test_image_is_refused_when_its_revision_is_not_in_the_history_of_develop(tmp_path: Path) -> None:
    develop = Develop(tmp_path)
    git("checkout", "-q", "-b", "side", cwd=develop.origin)
    side = develop.push({"src/sage/all.py": "from sage.modules.all import *\n"})
    git("checkout", "-q", "develop", cwd=develop.origin)
    head = develop.push({"docker/SAGE-ENVIRONMENT.md": "# Sage environment\n\nThe image unpacks to 45 GB.\n"})
    git("fetch", "-q", "origin", "side", cwd=develop.home / "Dropbox/repos/sage")
    (tmp_path / "record.json").write_text((tmp_path / "record.json").read_text().replace(develop.revision, side))

    result = develop.resolve()

    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.splitlines()[-1] == f"Published image {side} is not in the history of develop at {head}"
