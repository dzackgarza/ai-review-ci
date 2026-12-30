"""Stream missing registry layers for a workstation that bind-mounts /repos."""

import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import BinaryIO


def required(name: str) -> bool:
    """The updater reads origins, built extensions, Lake inputs and the Julia environment before mounting."""
    parts = PurePosixPath(name).parts
    if len(parts) < 3 or parts[0] != "repos":
        return True
    return (
        parts[2:] == (".git", "config")
        or parts[2] in {"build", ".lake", "lake-manifest.json", "lean-toolchain", "lakefile.toml", "lakefile.lean"}
        or parts[1:5] == ("sage-julia-bridge", "src", "sage_julia_bridge", "julia_env")
    )


def mounted_layer(source: "Blob", target: tarfile.TarFile, name: str) -> str:
    with tempfile.TemporaryFile() as output:
        with tarfile.open(fileobj=source, mode="r|*", stream=True) as layer, tarfile.open(fileobj=output, mode="w") as kept:
            for item in layer:
                if required(item.name):
                    if item.islnk() and not required(item.linkname):
                        raise ValueError(f"Required hard link into hidden checkout: {item.name}")
                    kept.addfile(item, layer.extractfile(item) if item.isfile() else None)
        info = tarfile.TarInfo(name)
        info.size = output.tell()
        output.seek(0)
        digest = hashlib.file_digest(output, "sha256").hexdigest()
        output.seek(0)
        target.addfile(info, output)
        return "sha256:" + digest


def write_json(target: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    target.addfile(info, io.BytesIO(data))


class Blob:
    """Verify the original bytes even when the checkout layer is rewritten."""

    def __init__(self, source: BinaryIO):
        self.source = source
        self.hasher = hashlib.sha256()
        self.size = 0

    def read(self, size: int) -> bytes:
        data = self.source.read(size)
        self.hasher.update(data)
        self.size += len(data)
        return data


def checkout_layer(entry: dict) -> bool:
    return "just research-environment-repositories" in entry.get("created_by", "")


def convert(registry: Path, target: tarfile.TarFile, release: str, config: dict, blobs: list[dict], shared: int) -> None:
    history = [entry for entry in config["history"] if not entry.get("empty_layer")]
    ids = config["rootfs"]["diff_ids"]
    if len(history) != len(blobs) or len(ids) != len(blobs):
        raise ValueError("Image history does not match its layers")
    replace = {i for i, entry in enumerate(history) if checkout_layer(entry)}
    if not replace or min(replace) < shared:
        raise ValueError("Missing checkout layer in workstation import")
    layers = [f"layer-{i}.tar" for i in range(len(blobs))]
    for index in range(shared, len(blobs)):
        descriptor = blobs[index]
        command = [registry, "blob", "get", release.split("@")[0], descriptor["digest"]]
        with subprocess.Popen(command, stdout=subprocess.PIPE) as download:
            assert download.stdout is not None
            blob = Blob(download.stdout)
            if index in replace:
                ids[index] = mounted_layer(blob, target, layers[index])
                history[index]["created_by"] = "Use host repositories at /repos"
            else:
                info = tarfile.TarInfo(layers[index])
                info.size = descriptor["size"]
                target.addfile(info, blob)
            while blob.read(1024 * 1024):
                pass
            if download.wait():
                raise subprocess.CalledProcessError(download.returncode, command)
            if blob.size != descriptor["size"] or "sha256:" + blob.hasher.hexdigest() != descriptor["digest"]:
                raise ValueError(f"Invalid registry blob for layer {index}")
    config["config"]["Labels"].update({"local.sage.source": release, "local.sage.mount": "/repos"})
    tag = "localhost/sage-mounted:" + release.split("@sha256:")[1]
    write_json(target, "config.json", json.dumps(config).encode())
    write_json(target, "manifest.json", json.dumps([{"Config": "config.json", "RepoTags": [tag], "Layers": layers}]).encode())


def load(registry: Path, release: str, config: dict, blobs: list[dict], shared: int) -> None:
    with subprocess.Popen(["docker", "load"], stdin=subprocess.PIPE, stdout=sys.stderr) as docker:
        assert docker.stdin is not None
        with tarfile.open(fileobj=docker.stdin, mode="w|") as archive:
            convert(registry, archive, release, config, blobs, shared)
        docker.stdin.close()
        if docker.wait():
            raise subprocess.CalledProcessError(docker.returncode, docker.args)
