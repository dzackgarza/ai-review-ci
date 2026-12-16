"""Trusted host-side filesystem view of a prepared native build runtime."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os

from aislop_gate import _build_sandbox_base


def image_path(rootfs: Path, path: Path) -> Path:
    """Resolve a Linux image path with absolute symlinks relative to the image."""
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Image runtime path must be absolute")
    remaining = list(path.parts[1:])
    resolved: list[str] = []
    links = 0
    while remaining:
        part = remaining.pop(0)
        if part == "..":
            if resolved:
                resolved.pop()
            continue
        if part == ".":
            continue
        candidate = rootfs.joinpath(*resolved, part)
        if candidate.is_symlink():
            links += 1
            if links > 40:
                raise ValueError("Image runtime symlink loop")
            target = Path(os.readlink(candidate))
            if target.is_absolute():
                resolved.clear()
            remaining = list(target.parts[1:] if target.is_absolute() else target.parts) + remaining
        else:
            resolved.append(part)
    return rootfs.joinpath(*resolved)


@dataclass(frozen=True)
class ImageRuntime:
    rootfs: Path
    python: Path
    uv: Path
    network_directory: Path | None = None

    def sandbox(self) -> list[str]:
        """Mount only the selected runtime, not the image home or workspace."""
        command = _build_sandbox_base()
        executable = image_path(self.rootfs, self.python)
        prefix = Path("/") / executable.relative_to(self.rootfs).parent.parent
        if prefix in {Path("/") / name for name in ("", "home", "root", "opt", "tmp", "run", "var")}:
            raise ValueError("Image Python must have a dedicated installation prefix")
        if not executable.is_file() or not image_path(self.rootfs, self.uv).is_file():
            raise ValueError("Image native build runtime is missing")
        mounts = []
        for path in map(Path, ("/usr", "/bin", "/lib", "/lib64", "/etc/ld.so.cache", "/etc/ssl/certs", "/etc/pki")):
            source = image_path(self.rootfs, path)
            if source.exists():
                mounts.append(path)
        for path in (prefix, self.python, self.uv):
            if not any(path.is_relative_to(mount) for mount in mounts):
                mounts.append(path)
        for path in mounts:
            source = image_path(self.rootfs, path)
            command.extend(["--ro-bind", str(source), str(path)])
        return command

    def network_files(self) -> dict[Path, Path] | None:
        if self.network_directory is None:
            return None
        files = {Path("/etc") / name: self.network_directory / name for name in ("resolv.conf", "hosts")}
        if any(not file.is_file() or file.is_symlink() for file in files.values()):
            raise ValueError("Missing trusted image network configuration")
        return files

    def uv_file(self) -> Path:
        return image_path(self.rootfs, self.uv)
