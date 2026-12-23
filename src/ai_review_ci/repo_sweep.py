"""Remove stale scratch, cache and build output that Git ignores in a repository.

Tools fill these directories on every run and no tool empties them. The push
gate runs the sweep, so every governed repository reclaims that disk without a
recipe of its own. Only paths that Git ignores, inside a directory whose name
marks it as disposable, are removed. A path goes when nothing under it has
changed for the age limit. In a build output directory a stale path goes only
when a newer build sits beside it, so the latest build stays.
"""

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_AGE_DAYS = 7

SCRATCH_AND_CACHE_DIRS = frozenset(
    {
        ".tmp",
        "tmp",
        ".scratch",
        "scratch",
        "test-results",
        "test-artifacts",
        "playwright-report",
        "htmlcov",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".import_linter_cache",
        ".hypothesis",
        ".turbo",
    }
)
BUILD_DIRS = frozenset({"dist", "build", "release", "_site"})
DISPOSABLE = SCRATCH_AND_CACHE_DIRS | BUILD_DIRS


@dataclass
class SweepStats:
    removed: int = 0
    reclaimed_bytes: int = 0


def ignored_entries(root: Path) -> list[str]:
    """Ignored paths under root, with each wholly ignored directory as one entry ending in a slash."""
    output = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout
    return [entry for entry in os.fsdecode(output).split("\0") if entry]


def sweep_units(root: Path, entries: list[str]) -> dict[Path, set[Path]]:
    """Paths that are removed whole when they are stale, by the disposable directory that holds them.

    A wholly ignored disposable directory gives each of its children. An ignored
    path below a disposable directory gives itself, so that a partly tracked
    directory keeps its tracked files.
    """
    groups: dict[Path, set[Path]] = {}
    for entry in entries:
        parts = entry.rstrip("/").split("/")
        path = root / entry.rstrip("/")
        if entry.endswith("/") and parts[-1] == "node_modules":
            path, parts = path / ".cache", [*parts, ".cache"]
        if entry.endswith("/") and (parts[-1] in DISPOSABLE or parts[-2:] == ["node_modules", ".cache"]):
            if path.is_dir() and not path.is_symlink():
                groups.setdefault(path, set()).update(path.iterdir())
            continue
        outer = next((index for index, part in enumerate(parts[:-1]) if part in DISPOSABLE), None)
        if outer is not None:
            groups.setdefault(root.joinpath(*parts[: outer + 1]), set()).add(path)
    units = {unit for members in groups.values() for unit in members}

    def covered(path: Path) -> bool:
        return any(parent in units for parent in path.parents)

    return {holder: {unit for unit in members if not covered(unit)} for holder, members in groups.items() if holder not in units and not covered(holder)}


def changed_since(path: Path, cutoff: float) -> bool:
    if path.lstat().st_mtime >= cutoff:
        return True
    if not path.is_dir() or path.is_symlink():
        return False
    for current, dirnames, filenames in os.walk(path):
        for name in dirnames + filenames:
            if (Path(current) / name).lstat().st_mtime >= cutoff:
                return True
    return False


def disk_usage(path: Path) -> int:
    if not path.is_dir() or path.is_symlink():
        return path.lstat().st_size
    return sum((Path(current) / name).lstat().st_size for current, _, filenames in os.walk(path) for name in filenames)


def sweep_repository(root: Path, *, max_age_days: int = DEFAULT_MAX_AGE_DAYS, dry_run: bool = False) -> SweepStats:
    """Remove every sweep unit under root that has not changed for max_age_days."""
    cutoff = time.time() - max_age_days * 86400
    stats = SweepStats()
    for holder, units in sweep_units(root, ignored_entries(root)).items():
        stale = [unit for unit in units if unit.exists() and not changed_since(unit, cutoff)]
        if holder.name in BUILD_DIRS and len(stale) == len(units):
            continue
        for unit in stale:
            remove(unit, stats, dry_run=dry_run)
    return stats


def remove(unit: Path, stats: SweepStats, *, dry_run: bool) -> None:
    stats.removed += 1
    stats.reclaimed_bytes += disk_usage(unit)
    if dry_run:
        return
    if unit.is_dir() and not unit.is_symlink():
        shutil.rmtree(unit)
    else:
        unit.unlink()


def report(stats: SweepStats, *, dry_run: bool = False) -> None:
    prefix = "repo-sweep (dry-run)" if dry_run else "repo-sweep"
    print(f"{prefix}: removed={stats.removed} reclaimed={stats.reclaimed_bytes / (1024 * 1024):.1f} MB")


def repo_sweep(target: Path = Path("."), *, max_age_days: int = DEFAULT_MAX_AGE_DAYS, dry_run: bool = False) -> None:
    """Remove stale scratch, cache and build output that Git ignores."""
    report(sweep_repository(target.resolve(), max_age_days=max_age_days, dry_run=dry_run), dry_run=dry_run)
