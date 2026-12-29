"""Exercise the archive used by the workstation's Docker engine."""

import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile


ROOT = Path(__file__).resolve().parents[1]


def test_mounted_archive_preserves_the_setup_files(tmp_path: Path) -> None:
    kept = [
        "sage/.research-revisions", "repos/a/.git/config", "repos/a/build/__editable__.a/lib",
        "repos/a/lean-toolchain", "repos/a/lake-manifest.json", "repos/a/lakefile.toml",
        "repos/a/.lake/packages/A/source",
        "repos/sage-julia-bridge/src/sage_julia_bridge/julia_env/Manifest.toml",
    ]
    removed = ["repos/a/.git/objects/pack/data", "repos/a/data/file", "repos/a/src/code.py"]
    layer = tmp_path / "layer"
    with tarfile.open(layer, "w") as archive:
        for name in kept + removed:
            info = tarfile.TarInfo(name)
            info.size = 4
            archive.addfile(info, io.BytesIO(b"data"))
    digest = "sha256:" + hashlib.sha256(layer.read_bytes()).hexdigest()
    source = "ghcr.io/dzackgarza/sage@" + digest
    config = {
        "rootfs": {"diff_ids": [digest]},
        "config": {"Labels": {"org.opencontainers.image.revision": "revision"}},
        "history": [{"empty_layer": True}, {"created_by": "RUN just research-environment-repositories"}],
    }
    with tarfile.open(tmp_path / "input.tar", "w") as archive:
        for name, value in [("manifest.json", [{"Config": "config", "Layers": ["layer"]}]), ("config", config)]:
            data = json.dumps(value).encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        archive.add(layer, arcname="layer")
    with (tmp_path / "input.tar").open("rb") as before, (tmp_path / "result.tar").open("wb") as after:
        subprocess.run([sys.executable, ROOT / "scripts/sage_mounted.py", source], stdin=before, stdout=after, check=True)
    with tarfile.open(tmp_path / "result.tar") as archive:
        record, = json.load(archive.extractfile("manifest.json"))
        assert record["RepoTags"] == ["localhost/sage-mounted:" + digest[7:]]
        updated = json.load(archive.extractfile(record["Config"]))
        assert updated["config"]["Labels"]["local.sage.source"] == source
        output = archive.extractfile(record["Layers"][0]).read()
        assert updated["rootfs"]["diff_ids"] == ["sha256:" + hashlib.sha256(output).hexdigest()]
        with tarfile.open(fileobj=io.BytesIO(output)) as filtered:
            assert filtered.getnames() == kept
            assert all(filtered.extractfile(name).read() == b"data" for name in kept)
