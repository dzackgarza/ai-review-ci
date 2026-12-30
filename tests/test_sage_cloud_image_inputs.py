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


def test_resolver_reuses_only_the_matching_mounted_release(tmp_path: Path) -> None:
    develop = Develop(tmp_path)
    local = "localhost/sage-mounted:" + IMAGE.split(":")[-1]
    registry = develop.home / ".local/libexec/sage/regctl"
    registry.parent.mkdir(parents=True)
    labels = {"org.opencontainers.image.revision": develop.revision}
    registry.write_text(
        "#!/bin/sh\n"
        f"case \"$2\" in\ndigest) echo {IMAGE.split('@')[1]} ;;\n"
        f"inspect) echo '{json.dumps({'config': {'Labels': labels}})}' ;;\n"
        "*) exit 98 ;;\nesac\n"
    )
    registry.chmod(0o755)
    docker = develop.bin_dir / "docker"
    docker.write_text(f'#!/bin/sh\ntest "$*" = "image inspect {local}" || exit 97\ncat {tmp_path}/record.json\n')
    labels.update({"local.sage.source": IMAGE, "local.sage.mount": "/repos"})
    record = tmp_path / "record.json"
    record.write_text(json.dumps([{"Config": {"Labels": labels}}]))
    result = develop.resolve()
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == f"{IMAGE} {develop.revision} {local}\n"

    labels["local.sage.source"] = "another release"
    record.write_text(json.dumps([{"Config": {"Labels": labels}}]))
    result = develop.resolve()
    assert result.returncode == 1
    assert "does not match" in result.stderr


def test_resolver_checks_docker_space_before_export(tmp_path: Path) -> None:
    develop = Develop(tmp_path)
    registry = develop.home / ".local/libexec/sage/regctl"
    registry.parent.mkdir(parents=True)
    config = {"config": {"Labels": {"org.opencontainers.image.revision": develop.revision}},
              "rootfs": {"diff_ids": ["new"]}}
    manifest = {"layers": [{"size": 2**60}]}
    registry.write_text(
        "#!/bin/sh\n"
        f"case \"$2\" in\ndigest) echo {IMAGE.split('@')[1]} ;;\n"
        f"inspect) echo '{json.dumps(config)}' ;;\n"
        f"get) echo '{json.dumps(manifest)}' ;;\n"
        "*) exit 98 ;;\nesac\n"
    )
    registry.chmod(0o755)
    (develop.bin_dir / "docker").write_text(f'#!/bin/sh\ntest "$1" = info || exit 1\necho {tmp_path}\n')
    result = develop.resolve()
    assert result.returncode == 1
    assert "GiB free" in result.stderr


def test_mounted_import_skips_the_layers_already_in_docker(tmp_path: Path) -> None:
    import hashlib
    import io
    import tarfile

    develop = Develop(tmp_path)
    layer = tmp_path / "layer"
    with tarfile.open(layer, "w") as archive:
        for name in ("repos/sample/.git/config", "repos/sample/duplicate"):
            entry = tarfile.TarInfo(name)
            entry.size = 4
            archive.addfile(entry, io.BytesIO(b"data"))
    digest = "sha256:" + hashlib.sha256(layer.read_bytes()).hexdigest()
    shared = "sha256:" + "1" * 64
    labels = {"org.opencontainers.image.revision": develop.revision}
    config = {"config": {"Labels": labels}, "rootfs": {"diff_ids": [shared, digest]},
              "history": [{"created_by": "FROM base"}, {"created_by": "RUN just research-environment-repositories"}]}
    manifest = {"layers": [{"size": 2**60, "digest": shared}, {"size": layer.stat().st_size, "digest": digest}]}
    registry = develop.home / ".local/libexec/sage/regctl"
    registry.parent.mkdir(parents=True)
    registry.write_text(
        "#!/bin/sh\n"
        f'case "$1 $2" in\n"image digest") echo {IMAGE.split("@")[1]} ;;\n'
        f'"image inspect") echo \'{json.dumps(config)}\' ;;\n'
        f'"manifest get") echo \'{json.dumps(manifest)}\' ;;\n'
        f'"blob get") test "$4" = {digest} || exit 96\ncat {layer} ;;\n'
        "*) exit 98 ;;\nesac\n"
    )
    registry.chmod(0o755)
    labels.update({"local.sage.source": IMAGE, "local.sage.mount": "/repos"})
    prior = [{"RootFS": {"Layers": [shared]}}]
    imported = tmp_path / "import.tar"
    (develop.bin_dir / "docker").write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        f'info*) echo {tmp_path} ;;\n'
        'inspect*) echo active ;;\n'
        f'"image inspect active") echo \'{json.dumps(prior)}\' ;;\n'
        f'load) cat > {imported} ;;\n'
        f'"image inspect localhost/"*) test -s {imported} || exit 1\n'
        f"echo '{json.dumps([{'Config': {'Labels': labels}}])}' ;;\n"
        "*) exit 97 ;;\nesac\n"
    )
    result = develop.resolve()
    assert result.returncode == 0, result.stdout + result.stderr
    with tarfile.open(imported) as archive:
        record, = json.load(archive.extractfile("manifest.json"))
        assert record["Layers"][0] not in archive.getnames()
        updated = json.load(archive.extractfile(record["Config"]))
        assert updated["rootfs"]["diff_ids"][0] == shared
        body = archive.extractfile(record["Layers"][1]).read()
        with tarfile.open(fileobj=io.BytesIO(body)) as filtered:
            assert filtered.getnames() == ["repos/sample/.git/config"]


def test_missing_regctl_cannot_replace_a_mounted_image_with_a_full_pull(tmp_path: Path) -> None:
    develop = Develop(tmp_path)
    pulled = tmp_path / "pulled"
    (develop.bin_dir / "docker").write_text(
        '#!/bin/sh\ncase "$1" in\ninspect) echo /repos ;;\n'
        f'pull) touch {pulled} ;;\n*) exit 97 ;;\nesac\n'
    )
    result = develop.resolve()
    assert result.returncode == 1
    assert "needs regctl" in result.stderr
    assert not pulled.exists()
