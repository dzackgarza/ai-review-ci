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
        repos = self.home / "Dropbox" / "repos"
        self.tree = repos / "sage"
        (repos / "example").mkdir(parents=True)
        (self.home / ".local" / "share" / "sage-julia").mkdir(parents=True)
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
        (scripts / "sage-cloud.py").write_text(f"print({IMAGE!r}, {self.revisions[1]!r})\n")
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
    container = sage_runtime.containers(sage.state)
    assert list(container) == ["sage-research"]
    assert container["sage-research"]["running"] == "true"
    assert container["sage-research"]["sage.image"] == IMAGE
    assert ["pull", "--quiet", IMAGE] in sage_runtime.calls(sage.state)
    assert git("rev-parse", "HEAD", cwd=sage.tree) == sage.revisions[1]


def test_rootless_update_reads_mathlib_from_the_image(tmp_path: Path) -> None:
    sage = SageHome(tmp_path, {})
    (sage.state / "rootless").touch()
    result = sage.update()
    assert result.returncode == 0, result.stdout + result.stderr
    calls = sage_runtime.calls(sage.state)
    launch = next(call for call in calls if call[0] == "run" and "-d" in call)
    assert "--user" not in launch
    assert not any("chmod" in call for call in calls)
    assert sage_runtime.containers(sage.state)["sage-research"]["running"] == "true"


def test_mounted_release_uses_the_local_image_and_keeps_the_digest(tmp_path: Path) -> None:
    old = "localhost/sage-mounted:" + "a" * 64
    sage = SageHome(tmp_path, {"sage-research": {
        "running": "true", "sage.config": "prior", "sage.image": "prior release", "image": old,
    }})
    local = "localhost/sage-mounted:" + "b" * 64
    resolver = sage.launcher.resolve().parent / "sage-cloud.py"
    resolver.write_text(f"print({IMAGE!r}, {sage.revisions[1]!r}, {local!r})\n")
    result = sage.update()
    assert result.returncode == 0, result.stdout + result.stderr
    calls = sage_runtime.calls(sage.state)
    assert not any(call[0] == "pull" for call in calls)
    assert all(local in call for call in calls if call[0] == "run")
    assert ["rmi", old] in calls
    assert sage_runtime.containers(sage.state)["sage-research"]["sage.image"] == IMAGE
    again = sage.update()
    assert again.returncode == 0, again.stdout + again.stderr
    assert not any(call[0] in {"run", "pull", "rmi"} for call in sage_runtime.calls(sage.state)[len(calls):])


def test_update_clones_the_checkouts_that_the_image_imports_from(tmp_path: Path) -> None:
    sage = SageHome(tmp_path, {})
    repos = sage.tree.parent
    (sage.state / "checkouts.txt").write_text(f"sage {tmp_path / 'missing'}\nvinal {tmp_path / 'origin'}\n")

    result = sage.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert git("rev-parse", "HEAD", cwd=repos / "vinal") == sage.revisions[1]


def test_update_links_the_pandoc_data_directory_of_the_caller_into_the_container_home(tmp_path: Path) -> None:
    sage = SageHome(tmp_path, {})

    result = sage.update()

    assert result.returncode == 0, result.stdout + result.stderr
    link = sage.home / ".local" / "state" / "sage" / "home" / ".pandoc"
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


def test_update_links_the_lean_releases_of_the_host_into_the_new_container(tmp_path: Path) -> None:
    sage = SageHome(tmp_path, {})
    store = sage.home / ".local" / "share" / "elan" / "toolchains"
    pinned, shipped = "leanprover--lean4---v4.37.0", "leanprover--lean4---v4.38.0-rc2"
    for name in (pinned, shipped):
        (store / name).mkdir(parents=True)
    held = tmp_path / "container" / "toolchains"
    (held / shipped).mkdir(parents=True)

    result = sage.update()

    assert result.returncode == 0, result.stdout + result.stderr
    calls = sage_runtime.calls(sage.state)
    link = next(call for call in calls if call[0] == "exec" and call[-1] == "/opt/elan/toolchains")
    subprocess.run([*link[link.index("/bin/sh"):-1], str(held)], check=True)
    assert (held / pinned).readlink() == store / pinned
    assert not (held / shipped).is_symlink()
