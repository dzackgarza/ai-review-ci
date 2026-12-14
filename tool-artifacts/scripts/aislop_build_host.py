#!/usr/bin/env python3
"""Job-owned native build broker. The caller never receives an executor socket."""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path
from typing import Any, BinaryIO

from aislop_build_bridge import (
    TIMEOUT, read_message, receive_archive, request_digest, runtime_identity,
    unpack_snapshot, validate_request, verify_snapshot, write_message,
)
from aislop_gate import _command_output, _execute_build_probe


def execute_request(stream: BinaryIO, scratch_root: Path, python: Path, uv: Path) -> None:
    operation, digest = None, None
    try:
        header = read_message(stream)
        if not isinstance(header, dict) or set(header) != {"request", "nonce", "digest", "size"}:
            raise ValueError("Malformed native build bridge header")
        request = header["request"]
        validate_request(request)
        operation = request["operation"]
        nonce = header["nonce"]
        if not isinstance(nonce, str) or len(nonce) != 64:
            raise ValueError("Malformed native build request nonce")
        digest = request_digest(request, nonce)
        if digest != header["digest"]:
            raise ValueError("Native build request identity mismatch")
        with tempfile.TemporaryDirectory(prefix="native-build-", dir=scratch_root) as directory:
            root = Path(directory)
            archive = root / "request.tar"
            receive_archive(stream, archive, header["size"])
            frozen = unpack_snapshot(archive, root)
            verify_snapshot(request, frozen)
            scratch = root / "build"
            scratch.mkdir()
            environment = {
                "PATH": os.defpath, "HOME": str(scratch), "TMPDIR": str(scratch),
                "UV_CACHE_DIR": str(scratch / "bootstrap-cache"), "UV_PYTHON_DOWNLOADS": "never",
            }
            _command_output([str(uv), "venv", "--no-project", "--no-config", "--python", str(python), str(scratch / "env")], scratch, env=environment)
            build_python = scratch / "env/bin/python"
            if runtime_identity(build_python, uv) != request["runtime"]:
                raise ValueError("Native build runtime identity mismatch")
            result = _execute_build_probe(request, frozen, scratch, build_python, uv,
                                          lambda: verify_snapshot(request, frozen), host_boundary=True)
            verify_snapshot(request, frozen)
        print(f"native-build {operation} {digest} complete", flush=True)
        write_message(stream, {"operation": operation, "digest": digest, "result": result})
    except Exception as exc:
        print(f"native-build {operation} {digest} rejected: {type(exc).__name__}", file=sys.stderr, flush=True)
        write_message(stream, {"operation": operation, "digest": digest, "error": str(exc)[:4000]})


def serve(endpoint_directory: Path, scratch_root: Path) -> None:
    python = Path(sys._base_executable).resolve(strict=True)
    uv = Path(shutil.which("uv") or "").resolve(strict=True)
    if not uv.is_file():
        raise ValueError("Native build runner requires uv")
    with socket.socket(socket.AF_UNIX) as listener:
        with contextlib.chdir(endpoint_directory):
            listener.bind("native-build.sock")
            os.chmod("native-build.sock", 0o666)
        listener.listen(8)
        while True:
            connection, _ = listener.accept()
            with connection:
                connection.settimeout(TIMEOUT)
                try:
                    with connection.makefile("rwb") as stream:
                        execute_request(stream, scratch_root, python, uv)
                except (OSError, ValueError) as exc:
                    print(f"native-build connection failed: {type(exc).__name__}", file=sys.stderr, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint-directory", type=Path, required=True)
    parser.add_argument("--scratch-root", type=Path, required=True)
    args = parser.parse_args()
    serve(args.endpoint_directory.resolve(strict=True), args.scratch_root.resolve(strict=True))


if __name__ == "__main__":
    main()
