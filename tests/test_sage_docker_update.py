"""sage-docker-update starts the research container on the release that the release resolver names."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

from tests import sage_runtime


ROOT = Path(__file__).resolve().parents[1]
IMAGE = "ghcr.io/dzackgarza/sage@sha256:" + "b" * 64
RECORDS = (".research-revisions", ".spinor-base-revision", ".spinor-source-revision")


def git(*args: str, cwd: Path) -> str:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    result = subprocess.run(["git", *args], cwd=cwd, env=environment, text=True, capture_output=True, check=True)
    return result.stdout.strip()


class SageHome:
    def __init__(self, tmp_path: Path, containers: sage_runtime.Containers) -> None:
        self.home = tmp_path / "home"
        volumes = self.home / ".local" / "share" / "docker" / "volumes"
        self.tree = volumes / "sage-tree" / "_data"
        (volumes / "sage-repos" / "_data" / "example").mkdir(parents=True)
        (volumes / "sage-julia" / "_data").mkdir(parents=True)
        (self.home / "gitclones").mkdir()
        origin = tmp_path / "origin"
        origin.mkdir()
        git("init", "-q", "-b", "main", cwd=origin)
        self.revisions = []
        for release in ("previous", "current"):
            for record in RECORDS:
                (origin / record).write_text(f"{release} {record}\n")
            git("add", *RECORDS, cwd=origin)
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", "commit", "-qm", release, cwd=origin)
            self.revisions.append(git("rev-parse", "HEAD", cwd=origin))
        git("clone", "-q", str(origin), str(self.tree), cwd=tmp_path)
        git("checkout", "-q", "--detach", self.revisions[0], cwd=self.tree)
        scripts = tmp_path / "scripts"
        scripts.mkdir()
        shutil.copy2(ROOT / "scripts" / "sage-docker", scripts / "sage-docker")
        self.resolved = tmp_path / "resolved-from"
        (scripts / "sage-cloud.py").write_text(
            "import pathlib, sys\n"
            f"pathlib.Path({str(self.resolved)!r}).write_text(sys.argv[1])\n"
            f"print({IMAGE!r}, {self.revisions[1]!r})\n"
        )
        self.launcher = self.home / "sage-docker-update"
        self.launcher.symlink_to(scripts / "sage-docker")
        self.bin_dir = tmp_path / "bin"
        self.state = sage_runtime.install(self.bin_dir, tmp_path / "runtime", containers)

    def update(self) -> subprocess.CompletedProcess[str]:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment.update(HOME=str(self.home), PATH=f"{self.bin_dir}:{Path(sys.executable).parent}:{os.environ['PATH']}")
        return subprocess.run([str(self.launcher)], env=environment, text=True, capture_output=True, check=False, timeout=60)


def test_update_runs_the_container_on_the_resolved_release(tmp_path: Path) -> None:
    sage = SageHome(tmp_path, {})

    result = sage.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == f"Active Sage release {IMAGE}"
    assert sage.resolved.read_text() == ""
    container = sage_runtime.containers(sage.state)
    assert list(container) == ["sage-research"]
    assert container["sage-research"]["running"] == "true"
    assert container["sage-research"]["sage.image"] == IMAGE
    assert ["pull", "--quiet", IMAGE] in sage_runtime.calls(sage.state)
    assert git("rev-parse", "HEAD", cwd=sage.tree) == sage.revisions[1]
    assert (sage.home / "gitclones" / "sage").readlink() == sage.tree
    assert (sage.home / "gitclones" / "example").readlink() == sage.tree.parent.parent / "sage-repos" / "_data" / "example"


def test_update_links_the_pandoc_data_directory_of_the_caller_into_the_container_home(tmp_path: Path) -> None:
    sage = SageHome(tmp_path, {})

    result = sage.update()

    assert result.returncode == 0, result.stdout + result.stderr
    link = sage.home / ".local" / "state" / "sage-cloud" / "home" / ".pandoc"
    assert link.readlink() == sage.home / ".pandoc"


def test_update_runs_the_release_resolver_on_the_interpreter_that_it_declares(tmp_path: Path) -> None:
    sage = SageHome(tmp_path, {})
    resolver = sage.launcher.resolve().parent / "sage-cloud.py"
    resolver.write_text('# /// script\n# requires-python = ">=3.14"\n# ///\nfrom compression import zstd\n' + resolver.read_text())
    python3 = sage.bin_dir / "python3"
    python3.write_text("#!/bin/sh\nexit 1\n")
    python3.chmod(0o755)

    result = sage.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == f"Active Sage release {IMAGE}"
    assert sage.resolved.read_text() == ""
