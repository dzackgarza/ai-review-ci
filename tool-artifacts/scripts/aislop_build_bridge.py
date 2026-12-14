"""Wire boundary for native Hatch operations; no host paths or commands in the protocol."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shlex
import shutil
import socket
import stat
import struct
import subprocess
import tarfile
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO
from urllib.parse import urlparse

from aislop_build_snapshot import content_digest

ENDPOINT = Path("/run/ai-review-ci/native-build.sock")
MAX_MESSAGE = 16 * 1024 * 1024
MAX_ARCHIVE = 1024 * 1024 * 1024
TIMEOUT = 600

UV_ENVIRONMENT = {
    "UV_INDEX", "UV_DEFAULT_INDEX", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL",
    "UV_FIND_LINKS", "UV_NO_INDEX", "UV_INDEX_STRATEGY", "UV_OFFLINE", "UV_NATIVE_TLS",
}


def bridge_available() -> bool:
    """An ordinary caller cannot opt into a caller-created endpoint.

    The runner must mount the fixed directory read-only; once that mount is
    present, missing or unusable service is a gate error, not a local fallback.
    """
    directory = ENDPOINT.parent
    if not os.path.lexists(directory):
        return False
    if directory.is_symlink() or not directory.is_dir() or not os.statvfs(directory).f_flag & os.ST_RDONLY:
        raise ValueError("Native build bridge requires a host-owned read-only endpoint mount")
    with Path("/proc/self/mountinfo").open(encoding="utf-8") as mounts:
        if not any(fields[4] == str(directory) and "ro" in fields[5].split(",")
                   for line in mounts if len(fields := line.split()) >= 6):
            raise ValueError("Native build bridge endpoint is not a read-only mount")
    if not os.path.lexists(ENDPOINT) or not stat.S_ISSOCK(ENDPOINT.lstat().st_mode):
        raise ValueError("Native build bridge socket is unavailable")
    return True


def hook_variable(name: str) -> bool:
    return name in {"HATCH_BUILD_NO_HOOKS", "HATCH_BUILD_HOOKS_ENABLE"} or name.startswith("HATCH_BUILD_HOOK_ENABLE_")


def build_environment() -> dict[str, str]:
    result = {}
    for name, value in os.environ.items():
        if name in UV_ENVIRONMENT or (hook_variable(name) and value in {"1", "true"}):
            result[name] = value
    validate_build_environment(result)
    return result


def validate_build_environment(environment: dict[str, str]) -> None:
    for name, value in environment.items():
        if name in {"UV_INDEX", "UV_DEFAULT_INDEX", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS"}:
            for entry in shlex.split(value):
                url = urlparse(entry.split("=", 1)[-1] if "://" in entry and "=" in entry.split("://", 1)[0] else entry)
                if url.username is not None or url.password is not None or url.query or url.fragment:
                    raise ValueError(f"Credential-bearing or parameterized {name} cannot be exposed to build code")


def runtime_identity(python: Path, uv: Path, *, command_prefix: list[str] | None = None, uv_file: Path | None = None) -> dict[str, Any]:
    """Measure the interpreter used for the build, not the scanner's ambient Python."""
    probe = """\
import hashlib, json, os, platform, sys, sysconfig
from pathlib import Path

def tree_digest(root):
    digest = hashlib.sha256()
    def field(value):
        digest.update(len(value).to_bytes(8, 'big'))
        digest.update(value)
    def walk(path):
        field(os.fsencode(path.relative_to(root)))
        if path.is_symlink():
            field(b'link')
            field(os.fsencode(os.readlink(path)))
        elif path.is_dir():
            field(b'directory')
            for child in sorted(path.iterdir()):
                if child.name not in {'__pycache__', 'site-packages'} and not child.name.endswith('.pyc'):
                    walk(child)
        else:
            field(b'file')
            with path.open('rb') as stream:
                field(hashlib.file_digest(stream, 'sha256').digest())
    walk(root)
    return digest.hexdigest()

with open(sys._base_executable, 'rb') as stream:
    executable = hashlib.file_digest(stream, 'sha256').hexdigest()
print(json.dumps({
    'python': sys.version,
    'executable': executable,
    'implementation': sys.implementation.name,
    'abi': sysconfig.get_config_var('SOABI'),
    'platform': sysconfig.get_platform(),
    'machine': platform.machine(),
    'libc': platform.libc_ver(),
    'system': platform.system(),
    'release': platform.release(),
    'platform_version': platform.version(),
    'sys_platform': sys.platform,
    'os': os.name,
    'stdlib': tree_digest(Path(sysconfig.get_path('stdlib')).resolve()),
}))
"""
    result = subprocess.run([*(command_prefix or []), str(python), "-I", "-c", probe], check=False, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError("Could not measure native build interpreter identity")
    identity = json.loads(result.stdout)
    with (uv if uv_file is None else uv_file).open("rb") as stream:
        identity["uv"] = hashlib.file_digest(stream, "sha256").hexdigest()
    return identity


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def request_digest(request: dict[str, Any], nonce: str) -> str:
    return hashlib.sha256(_canonical({"nonce": nonce, "request": request})).hexdigest()


def _path(value: Any) -> Path:
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("Invalid native build namespace path")
    path = PurePosixPath(value)
    if not path.is_absolute() or str(path) != value or ".." in path.parts or value.startswith("//"):
        raise ValueError("Invalid native build namespace path")
    return Path(value)


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and "\x00" not in item for item in value)


def validate_request(request: Any) -> None:
    fields = {"operation", "workspace", "manifest", "external", "source", "requirements",
              "sources", "constraints", "manifest_constraints", "aliases", "alias_identity", "environment", "runtime", "snapshot"}
    if not isinstance(request, dict) or set(request) != fields:
        raise ValueError("Malformed native build request")
    workspace, manifest = _path(request["workspace"]), _path(request["manifest"])
    if manifest.name != "pyproject.toml" or not manifest.is_relative_to(workspace):
        raise ValueError("Native build manifest is not in the workspace")
    if not _strings(request["external"]):
        raise ValueError("Malformed native build inputs")
    origins = [workspace, *map(_path, request["external"])]
    if len(set(origins)) != len(origins) or any(origin.is_relative_to(workspace) for origin in origins[1:]):
        raise ValueError("Overlapping native build inputs")
    source = request["source"]
    if request["operation"] == "environments":
        if not isinstance(source, list) or len(source) != 2:
            raise ValueError("Malformed native build discovery operation")
        root, hook = map(_path, source)
        if not hook.is_relative_to(root) or not manifest.is_relative_to(root):
            raise ValueError("Native build discovery is outside its source")
    elif request["operation"] != "owners" or source is not None:
        raise ValueError("Unknown native build operation")
    for key in ("requirements", "constraints", "manifest_constraints"):
        if not _strings(request[key]):
            raise ValueError(f"Malformed native build {key}")
    if not isinstance(request["sources"], dict):
        raise ValueError("Malformed native build sources")
    aliases = request["aliases"]
    if not isinstance(aliases, dict) or any(_path(target) not in origins[1:] or _path(alias) in origins for alias, target in aliases.items()):
        raise ValueError("Malformed native build aliases")
    alias_identity = request["alias_identity"]
    if not isinstance(alias_identity, dict) or set(alias_identity) != set(aliases) or any(
        not isinstance(link, str) or not link or "\x00" in link for link in alias_identity.values()
    ):
        raise ValueError("Malformed native build symlink identity")
    environment = request["environment"]
    if not isinstance(environment, dict) or any(
        not isinstance(value, str) or "\x00" in value
        or not (name in UV_ENVIRONMENT or (hook_variable(name) and value in {"1", "true"}))
        for name, value in environment.items()
    ):
        raise ValueError("Malformed native build environment")
    validate_build_environment(environment)
    if not isinstance(request["runtime"], dict) or not isinstance(request["snapshot"], str) or len(request["snapshot"]) != 64:
        raise ValueError("Malformed native build identity")


def _exact(stream: BinaryIO, size: int) -> bytes:
    data = stream.read(size)
    if data is None or len(data) != size:
        raise ValueError("Incomplete native build bridge message")
    return data


def read_message(stream: BinaryIO) -> Any:
    size, = struct.unpack("!I", _exact(stream, 4))
    if size > MAX_MESSAGE:
        raise ValueError("Oversized native build bridge message")
    return json.loads(_exact(stream, size))


def write_message(stream: BinaryIO, message: Any) -> None:
    data = _canonical(message)
    if len(data) > MAX_MESSAGE:
        raise ValueError("Oversized native build bridge message")
    stream.write(struct.pack("!I", len(data)))
    stream.write(data)
    stream.flush()


def send_archive(stream: BinaryIO, archive: Path) -> None:
    with archive.open("rb") as source:
        shutil.copyfileobj(source, stream)
    stream.flush()


def receive_archive(stream: BinaryIO, archive: Path, size: Any) -> None:
    if type(size) is not int or not 0 < size <= MAX_ARCHIVE:
        raise ValueError("Invalid native build archive size")
    with archive.open("xb") as target:
        while size:
            block = _exact(stream, min(size, 1024 * 1024))
            target.write(block)
            size -= len(block)


def pack_snapshot(frozen: Path, archive: Path) -> None:
    with tarfile.open(archive, "w") as output:
        output.add(frozen, arcname="inputs")
    if archive.stat().st_size > MAX_ARCHIVE:
        raise ValueError("Oversized native build input snapshot")


def unpack_snapshot(archive: Path, parent: Path) -> Path:
    """Extract only regular files, directories and literal symlinks in a fresh tree.

    No archive path may traverse a symlink (even if that symlink appears later).
    Absolute symlink *targets* are preserved as data; the host never follows them.
    """
    with tarfile.open(archive, "r:") as source:
        members = {}
        total_size = 0
        for entry in source:
            path = PurePosixPath(entry.name)
            if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] != "inputs" or str(path) != entry.name:
                raise ValueError("Unsafe native build archive path")
            if (path in members or not (entry.isfile() or entry.isdir() or entry.issym())
                or entry.sparse is not None or entry.size < 0
                or entry.mode & ~(0o7777 if entry.isdir() else 0o777)):
                raise ValueError("Unsafe native build archive entry")
            total_size += entry.size
            if total_size > MAX_ARCHIVE or len(members) >= 1_000_000:
                raise ValueError("Oversized native build archive contents")
            members[path] = entry
        root = PurePosixPath("inputs")
        if root not in members or not members[root].isdir():
            raise ValueError("Missing native build archive root")
        for path in members:
            if path != root and (path.parent not in members or not members[path.parent].isdir()):
                raise ValueError("Native build archive traverses a non-directory")
        for path, entry in sorted(members.items(), key=lambda item: len(item[0].parts)):
            target = parent / path
            if entry.isdir():
                target.mkdir()
            elif entry.issym():
                target.symlink_to(entry.linkname)
            else:
                with source.extractfile(entry) as content, target.open("xb") as output:
                    shutil.copyfileobj(content, output)
                target.chmod(entry.mode)
        for path, entry in sorted(members.items(), key=lambda item: -len(item[0].parts)):
            if entry.isdir():
                (parent / path).chmod(entry.mode)
    return parent / root


def verify_snapshot(request: dict[str, Any], frozen: Path) -> None:
    names = {"workspace", *(f"input-{index}" for index in range(len(request["external"])))}
    if request["source"] is not None and request["source"][0] != request["workspace"]:
        names.add("source")
    if {child.name for child in frozen.iterdir()} != names:
        raise ValueError("Native build snapshot does not match selected inputs")
    for child in frozen.iterdir():
        if child.is_symlink() or (child.name in {"workspace", "source"} and not child.is_dir()):
            raise ValueError("Invalid native build snapshot root")
    if content_digest(frozen) != request["snapshot"]:
        raise ValueError("Native build snapshot digest mismatch")


def exchange(request: dict[str, Any], frozen: Path, scratch: Path) -> str:
    validate_request(request)
    nonce = secrets.token_hex(32)
    digest = request_digest(request, nonce)
    archive = scratch / "request.tar"
    pack_snapshot(frozen, archive)
    try:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(TIMEOUT)
            connection.connect(str(ENDPOINT))
            with connection.makefile("rwb") as stream:
                write_message(stream, {"request": request, "nonce": nonce, "digest": digest, "size": archive.stat().st_size})
                send_archive(stream, archive)
                response = read_message(stream)
        if not isinstance(response, dict) or response.get("operation") != request["operation"] or response.get("digest") != digest:
            raise ValueError("Native build bridge response identity mismatch")
        if set(response) == {"operation", "digest", "error"} and isinstance(response["error"], str):
            raise ValueError(f"Native build bridge rejected operation: {response['error']}")
        if set(response) != {"operation", "digest", "result"} or not isinstance(response["result"], str):
            raise ValueError("Malformed native build bridge result")
        return response["result"]
    except (OSError, ValueError) as exc:
        raise ValueError(f"Native build bridge failed: {exc}") from exc
