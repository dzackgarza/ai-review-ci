"""Filter regctl's Docker export for a workstation that bind-mounts /repos."""

import hashlib
import io
import json
import sys
import tarfile
import tempfile
from pathlib import PurePosixPath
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


def mounted_layer(source: BinaryIO, target: tarfile.TarFile, name: str) -> str:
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


def convert(source: tarfile.TarFile, target: tarfile.TarFile, release: str) -> None:
    config_name = ""
    layers: list[str] = []
    replace: set[int] = set()
    for item in source:
        if not item.isfile():
            continue
        stream = source.extractfile(item)
        if stream is None:
            raise ValueError(item.name)
        if item.name == "manifest.json":
            record, = json.load(stream)
            config_name = record["Config"]
            layers = record["Layers"]
        elif item.name == config_name:
            config = json.load(stream)
            history = [entry for entry in config["history"] if not entry.get("empty_layer")]
            if len(history) != len(layers):
                raise ValueError("Image history does not match its layers")
            replace = {i for i, entry in enumerate(history)
                       if "just research-environment-repositories" in entry.get("created_by", "")}
            if not replace:
                raise ValueError("No research checkout layer in this release")
        elif item.name in layers:
            indexes = [i for i, name in enumerate(layers) if name == item.name and i in replace]
            if not indexes:
                target.addfile(item, stream)
                continue
            index, = indexes
            layers[index] = f"mounted-{index}.tar"
            config["rootfs"]["diff_ids"][index] = mounted_layer(stream, target, layers[index])
            history[index]["created_by"] = "Use host repositories at /repos"
            replace.remove(index)
    if not config_name or replace or not any(name.startswith("mounted-") for name in layers):
        raise ValueError("Incomplete workstation image")
    config["config"]["Labels"].update({"local.sage.source": release, "local.sage.mount": "/repos"})
    tag = "localhost/sage-mounted:" + release.split("@sha256:")[1]
    write_json(target, "config.json", json.dumps(config).encode())
    write_json(target, "manifest.json", json.dumps([{"Config": "config.json", "RepoTags": [tag], "Layers": layers}]).encode())


if __name__ == "__main__":
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as before, tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as after:
        convert(before, after, sys.argv[1])
