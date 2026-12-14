"""Content-bound inputs to a native build operation, before sandbox execution."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


EXCLUDED_DIRECTORIES = {".git", ".venv", "node_modules", ".qc-triage", "__pycache__", ".ruff_cache", ".pytest_cache", ".mypy_cache"}


def package_artifact(path: Path) -> bool:
    return path.name.endswith((".whl", ".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".zip"))


def _entries(root: Path, kind: str):
    """Enumerate exactly the existing source/index copy selection, without following links."""
    yield root
    if root.is_symlink() or not root.is_dir():
        return
    for child in sorted(root.iterdir()):
        if kind == "index":
            if child.is_symlink() or child.name.startswith(".") or child.name in EXCLUDED_DIRECTORIES:
                continue
            if not child.is_dir() and not (package_artifact(child) or child.name == "index.html" or child.name.endswith(".metadata")):
                continue
        elif kind != "complete" and child.name in EXCLUDED_DIRECTORIES:
            continue
        yield from _entries(child, kind)


def content_digest(root: Path, kind: str = "complete") -> str:
    digest = hashlib.sha256()

    def field(value: bytes) -> None:
        digest.update(len(value).to_bytes(8, "big"))
        digest.update(value)

    for path in _entries(root, kind):
        info = path.lstat()
        field(os.fsencode(path.relative_to(root)))
        if stat.S_ISLNK(info.st_mode):
            field(b"link")
            field(os.fsencode(os.readlink(path)))
        elif stat.S_ISDIR(info.st_mode):
            field(b"directory")
            field(str(stat.S_IMODE(info.st_mode) if kind != "index" else 0).encode())
        elif stat.S_ISREG(info.st_mode):
            field(b"file")
            field(str(stat.S_IMODE(info.st_mode)).encode())
            with path.open("rb") as stream:
                field(hashlib.file_digest(stream, "sha256").digest())
        else:
            raise ValueError(f"Unsupported native build input type: {path}")
    return digest.hexdigest()


def copy_index(root: Path, destination: Path) -> None:
    for path in _entries(root, "index"):
        target = destination / path.relative_to(root)
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            shutil.copy2(path, target)


@dataclass(frozen=True)
class CapturedInput:
    origin: Path
    snapshot: Path
    kind: str
    digest: str
    git_context: str

    @classmethod
    def capture(cls, origin: Path, snapshot: Path, kind: str,
                copy_git: Callable[[Path, Path], None], git_identity: Callable[[Path], str]) -> CapturedInput:
        selection = "index" if kind == "index" and origin.is_dir() else "source"
        digest = content_digest(origin, selection)
        git_context = git_identity(origin) if kind == "package" else ""
        if origin.is_file():
            shutil.copy2(origin, snapshot)
        elif kind == "index":
            copy_index(origin, snapshot)
        else:
            shutil.copytree(origin, snapshot, symlinks=True, ignore=shutil.ignore_patterns(*EXCLUDED_DIRECTORIES))
            copy_git(origin, snapshot)
        captured = cls(origin, snapshot, selection, digest, git_context)
        if content_digest(snapshot, selection) != digest:
            raise ValueError(f"Build inputs changed while copying {origin}")
        captured.verify(git_identity)
        return captured

    def verify(self, git_identity: Callable[[Path], str]) -> None:
        try:
            unchanged = content_digest(self.origin, self.kind) == self.digest
            if self.git_context:
                unchanged = unchanged and git_identity(self.origin) == self.git_context
        except OSError as exc:
            raise ValueError(f"Build inputs changed: {self.origin}") from exc
        if not unchanged:
            raise ValueError(f"Build inputs changed: {self.origin}")

    def disposable_copy(self, target: Path) -> None:
        if self.snapshot.is_dir():
            shutil.copytree(self.snapshot, target, symlinks=True)
        else:
            shutil.copy2(self.snapshot, target)
