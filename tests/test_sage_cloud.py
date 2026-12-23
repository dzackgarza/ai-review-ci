import gzip
import hashlib
import io
import json
import os
import runpy
import subprocess
import tarfile
from compression import zstd
from pathlib import Path

import pytest


pytestmark = pytest.mark.host_boundary


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def test_publish_verified_release(tmp_path: Path) -> None:
    cloud = runpy.run_path("scripts/sage-cloud.py")
    publish = cloud["publish"]
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as tar:
        entry = tarfile.TarInfo("sage/example")
        payload = os.urandom(11 * 1024**2)
        entry.size = len(payload)
        tar.addfile(entry, io.BytesIO(payload))
    raw = archive.getvalue()
    compressed = zstd.compress(raw)
    config = json.dumps({
        "architecture": "amd64", "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": [digest(raw)]},
    }).encode()
    source = json.dumps({
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {"mediaType": "application/vnd.oci.image.config.v1+json",
                   "size": len(config), "digest": digest(config)},
        "layers": [{"mediaType": "application/vnd.oci.image.layer.v1.tar+zstd",
                    "size": len(compressed), "digest": digest(compressed)}],
    }).encode()
    cache = tmp_path / "cache"
    cache.mkdir()
    layer = cache / digest(compressed)[7:]
    layer.write_bytes(compressed[:-1])
    (cache / digest(config)[7:]).write_bytes(config)
    remote = tmp_path / "archive"
    remote.mkdir()
    with pytest.raises(ValueError, match="source digest"):
        publish(source, cache, str(remote))
    assert not list(remote.rglob("index.json"))
    layer.write_bytes(compressed)
    release = publish(source, cache, str(remote))
    blobs = remote / "blobs/sha256"

    def blob(ref: str) -> bytes:
        data = (blobs / ref[7:]).read_bytes()
        assert digest(data) == ref
        return data

    image_ref, soci_ref = json.loads(blob(release))["manifests"]
    image = json.loads(blob(image_ref["digest"]))
    assert blob(image["config"]["digest"]) == config
    converted = image["layers"][0]["digest"]
    assert gzip.decompress(blob(converted)) == raw
    assert image["annotations"]["com.amazon.soci.index-digest"] == soci_ref["digest"]
    index = json.loads(blob(soci_ref["digest"]))
    ztoc = index["layers"][0]
    assert ztoc["annotations"]["com.amazon.soci.image-layer-digest"] == converted
    assert len(blob(ztoc["digest"])) == ztoc["size"] > 0
    layout = tmp_path / "layout"
    layout.mkdir()
    (layout / "blobs").symlink_to(blobs.parent)
    (layout / "oci-layout").write_bytes(b'{"imageLayoutVersion":"1.0.0"}')
    (layout / "index.json").write_text(json.dumps({"schemaVersion": 2, "manifests": [image_ref]}))
    native = tmp_path / "native"
    subprocess.run(["soci", "convert", "--standalone", "--format", "oci-dir", layout, native], check=True)
    top = json.loads((native / "index.json").read_bytes())["manifests"][0]
    root = json.loads((native / "blobs/sha256" / top["digest"][7:]).read_bytes())
    assert soci_ref["digest"] == root["manifests"][1]["digest"]
    layer.write_bytes(b"unused on reuse")
    assert publish(source, cache, str(remote)) == release
    cloud["verify_indexes"](blobs, soci_ref["digest"])
    (blobs / ztoc["digest"][7:]).write_bytes(b"truncated")
    with pytest.raises(ValueError, match="seek index"):
        cloud["verify_indexes"](blobs, soci_ref["digest"])
