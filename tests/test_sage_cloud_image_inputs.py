"""The release resolver takes the published image as current when no input of the image workflow changed after the image revision."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from tests.test_sage_docker_update import git


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ".github/workflows/research-environment-image.yml"
TRIGGER = """name: Research environment image
'on':
  push:
    branches:
      - develop
    paths:
      - pyproject.toml
      - src/**
      - docker/research-environment.Dockerfile
      - .github/workflows/research-environment-image.yml
  workflow_dispatch:
jobs: {}
"""
STORE_REQUIRED = "Start sage-cloud-mount.service before updating Sage"


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


class Develop:
    def __init__(self, tmp_path: Path) -> None:
        self.home = tmp_path / "home"
        self.origin = tmp_path / "origin"
        self.origin.mkdir()
        git("init", "-q", "-b", "develop", cwd=self.origin)
        self.revision = self.push({
            WORKFLOW: TRIGGER,
            "src/sage/all.py": "from sage.rings.all import *\n",
            "docker/SAGE-ENVIRONMENT.md": "# Sage environment\n",
        })
        tree = self.home / ".local/share/docker/volumes/sage-tree/_data"
        tree.parent.mkdir(parents=True)
        git("clone", "-q", str(self.origin), str(tree), cwd=tmp_path)
        config = json.dumps({"config": {"Labels": {"org.opencontainers.image.revision": self.revision}}}).encode()
        manifest = json.dumps({"schemaVersion": 2, "config": {"digest": digest(config)}, "layers": []}).encode()
        index = json.dumps({"manifests": [{"digest": digest(manifest), "platform": {"os": "linux", "architecture": "amd64"}}]})
        staged = self.home / ".cache/sage-cloud-publish" / digest(manifest)[7:] / "source/blobs/sha256"
        staged.mkdir(parents=True)
        (staged / digest(config)[7:]).write_bytes(config)
        registry = tmp_path / "registry"
        registry.mkdir()
        (registry / "index").write_text(index)
        (registry / "manifest").write_bytes(manifest)
        self.bin_dir = tmp_path / "bin"
        self.bin_dir.mkdir()
        skopeo = self.bin_dir / "skopeo"
        skopeo.write_text(
            "#!/bin/sh\n"
            'case "$3" in\n'
            f"docker://ghcr.io/dzackgarza/sage:develop) exec cat {registry}/index ;;\n"
            f"docker://ghcr.io/dzackgarza/sage@{digest(manifest)}) exec cat {registry}/manifest ;;\n"
            "esac\n"
            'echo "unexpected registry request: $*" >&2\n'
            "exit 97\n"
        )
        skopeo.chmod(0o755)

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
        command = ["uv", "run", "--script", str(ROOT / "scripts" / "sage-cloud.py"), ""]
        return subprocess.run(command, env=environment, text=True, capture_output=True, check=False, timeout=60)


def test_image_is_current_when_the_head_changes_only_a_path_outside_the_image_inputs(tmp_path: Path) -> None:
    develop = Develop(tmp_path)
    develop.push({"docker/SAGE-ENVIRONMENT.md": "# Sage environment\n\nThe image unpacks to 30 GB.\n"})

    result = develop.resolve()

    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.splitlines()[-1] == STORE_REQUIRED


def test_image_is_refused_when_the_head_changes_the_image_workflow(tmp_path: Path) -> None:
    develop = Develop(tmp_path)
    head = develop.push({WORKFLOW: TRIGGER.replace("jobs: {}", "jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps: []")})

    result = develop.resolve()

    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.splitlines()[-1] == f"Published image {develop.revision} lacks current develop inputs at {head}"


def test_image_is_refused_when_the_head_changes_a_source_file(tmp_path: Path) -> None:
    develop = Develop(tmp_path)
    head = develop.push({"src/sage/all.py": "from sage.rings.all import *\nfrom sage.modules.all import *\n"})

    result = develop.resolve()

    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.splitlines()[-1] == f"Published image {develop.revision} lacks current develop inputs at {head}"
