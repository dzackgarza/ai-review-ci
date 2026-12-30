"""Exercise the archive used by the workstation's Docker engine."""

import hashlib
import io
import json
from pathlib import Path
import runpy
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
    registry = tmp_path / "registry"
    registry.write_text(f"#!/bin/sh\ncat {layer}\n")
    registry.chmod(0o755)
    convert = runpy.run_path(str(ROOT / "scripts/sage_mounted.py"))["convert"]
    with tarfile.open(tmp_path / "result.tar", "w") as archive:
        convert(registry, archive, source, config, [{"digest": digest, "size": layer.stat().st_size}], 0)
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
