"""Prune stale Cargo build artifacts across legacy and build-dir layouts."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from cyclopts import Parameter

DEFAULT_MAX_AGE_DAYS = 7
DEFAULT_MAX_SIZE_MB = 4096
ACTIVE_GRACE_SECONDS = 120.0
SUPERSEDED_GAP_SECONDS = 10.0

_EXCLUDED_WALK_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".tmp",
        ".venv",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "node_modules",
        "target",
        "dist",
    }
)


@dataclass(frozen=True)
class UnitEntry:
    path: Path
    timestamp: float
    size_bytes: int
    group_key: tuple[str, ...] | None = None
    priority: int = 1


@dataclass
class SweepStats:
    target_dirs: int = 0
    removed_paths: int = 0
    reclaimed_bytes: int = 0
    remaining_bytes: int = 0


def discover_cargo_manifests(root: Path) -> list[Path]:
    """Return sorted Cargo.toml manifests under root, pruning ignored trees."""
    resolved = root.resolve()
    manifests: list[Path] = []
    for current, dirnames, filenames in os.walk(resolved):
        dirnames[:] = sorted(name for name in dirnames if name not in _EXCLUDED_WALK_DIRS)
        if "Cargo.toml" in filenames:
            manifests.append(Path(current) / "Cargo.toml")
    return sorted(manifests)


def discover_target_dirs(root: Path) -> list[Path]:
    """Return existing Cargo target directories owned by manifests under root."""
    seen: set[Path] = set()
    targets: list[Path] = []
    for manifest in discover_cargo_manifests(root):
        candidate = (manifest.parent / "target").resolve()
        if candidate.is_dir() and candidate not in seen:
            seen.add(candidate)
            targets.append(candidate)
    return sorted(targets)


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file() or path.is_symlink():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    total = 0
    for current, _, filenames in os.walk(path):
        base = Path(current)
        for name in filenames:
            try:
                total += (base / name).lstat().st_size
            except OSError:
                continue
    return total


def _latest_mtime(path: Path) -> float:
    try:
        latest = path.lstat().st_mtime
    except OSError:
        return 0.0
    if not path.is_dir():
        return latest
    for current, _, filenames in os.walk(path):
        base = Path(current)
        for name in filenames:
            try:
                mtime = (base / name).lstat().st_mtime
            except OSError:
                continue
            if mtime > latest:
                latest = mtime
    return latest


def _remove_path(path: Path, *, dry_run: bool) -> int:
    size = _dir_size(path)
    if dry_run:
        return size
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink()
        except OSError:
            return 0
    return size


def _primary_output_mtime(out_dir: Path) -> float | None:
    newest: float | None = None
    for entry in out_dir.iterdir():
        name = entry.name
        if not entry.is_file():
            continue
        if name.endswith((".d", ".rcgu.o")) or ".tmp" in name:
            continue
        if name.endswith((".rlib", ".rmeta", ".so", ".dylib", ".a")) or "." not in name:
            try:
                mtime = entry.lstat().st_mtime
            except OSError:
                continue
            if newest is None or mtime > newest:
                newest = mtime
    return newest


def _clean_out_debris(out_dir: Path, now: float, *, dry_run: bool, stats: SweepStats) -> None:
    if not out_dir.is_dir():
        return
    primary_mtime = _primary_output_mtime(out_dir)
    grace_cutoff = now - ACTIVE_GRACE_SECONDS
    for entry in sorted(out_dir.iterdir()):
        name = entry.name
        try:
            mtime = entry.lstat().st_mtime
        except OSError:
            continue
        if mtime >= grace_cutoff:
            continue
        is_temp_file = entry.is_file() and ".tmp" in name
        is_temp_dir = entry.is_dir() and (name.startswith("rmeta") or name.startswith("rustc"))
        is_stale_rcgu = (
            entry.is_file()
            and name.endswith(".rcgu.o")
            and primary_mtime is not None
            and mtime < primary_mtime - 5.0
        )
        if is_temp_file or is_temp_dir or is_stale_rcgu:
            stats.reclaimed_bytes += _remove_path(entry, dry_run=dry_run)
            stats.removed_paths += 1


def _unit_fingerprint(unit_dir: Path) -> tuple[float, tuple[str, ...] | None]:
    fp_dir = unit_dir / "fingerprint"
    if not fp_dir.is_dir():
        return _latest_mtime(unit_dir), None
    ts_file = fp_dir / "invoked.timestamp"
    if ts_file.is_file():
        try:
            timestamp = ts_file.lstat().st_mtime
        except OSError:
            timestamp = _latest_mtime(fp_dir)
    else:
        timestamp = _latest_mtime(fp_dir)
    json_files = sorted(fp_dir.glob("*.json"))
    if not json_files:
        return timestamp, None
    chosen = json_files[0]
    try:
        data = json.loads(chosen.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return timestamp, None
    if not isinstance(data, dict):
        return timestamp, None
    key = (
        unit_dir.parent.name,
        chosen.stem,
        str(data.get("features", "")),
        str(data.get("profile", "")),
        str(data.get("target", "")),
        str(data.get("path", "")),
        str(data.get("compile_kind", "")),
        str(data.get("deps", "")),
    )
    return timestamp, key


def _scan_new_layout_units(profile_dir: Path, now: float, *, dry_run: bool, stats: SweepStats) -> list[UnitEntry]:
    build_root = profile_dir / "build"
    if not build_root.is_dir():
        return []
    entries: list[UnitEntry] = []
    for pkg_dir in sorted(build_root.iterdir()):
        if not pkg_dir.is_dir():
            continue
        for unit_dir in sorted(pkg_dir.iterdir()):
            if not unit_dir.is_dir():
                continue
            if not (unit_dir / "fingerprint").is_dir() and not (unit_dir / "out").is_dir():
                continue
            _clean_out_debris(unit_dir / "out", now, dry_run=dry_run, stats=stats)
            timestamp, key = _unit_fingerprint(unit_dir)
            entries.append(
                UnitEntry(
                    path=unit_dir,
                    timestamp=timestamp,
                    size_bytes=_dir_size(unit_dir),
                    group_key=key,
                    priority=1,
                )
            )
    return entries


def _scan_incremental_sessions(profile_dir: Path) -> list[UnitEntry]:
    inc_root = profile_dir / "incremental"
    if not inc_root.is_dir():
        return []
    entries: list[UnitEntry] = []
    for crate_dir in sorted(inc_root.iterdir()):
        if not crate_dir.is_dir():
            continue
        entries.append(
            UnitEntry(
                path=crate_dir,
                timestamp=_latest_mtime(crate_dir),
                size_bytes=_dir_size(crate_dir),
                group_key=None,
                priority=0,
            )
        )
    return entries


def _sweep_legacy_layout(profile_dir: Path, cutoff: float, *, dry_run: bool, stats: SweepStats) -> None:
    fp_root = profile_dir / ".fingerprint"
    deps_root = profile_dir / "deps"
    build_root = profile_dir / "build"
    if not fp_root.is_dir():
        return
    for fp_dir in sorted(fp_root.iterdir()):
        if not fp_dir.is_dir() or "-" not in fp_dir.name:
            continue
        ts_file = fp_dir / "invoked.timestamp"
        timestamp = ts_file.lstat().st_mtime if ts_file.is_file() else _latest_mtime(fp_dir)
        if timestamp >= cutoff:
            continue
        hash_suffix = fp_dir.name.rsplit("-", 1)[1]
        stats.reclaimed_bytes += _remove_path(fp_dir, dry_run=dry_run)
        stats.removed_paths += 1
        if deps_root.is_dir():
            for dep in sorted(deps_root.glob(f"*-{hash_suffix}*")):
                stats.reclaimed_bytes += _remove_path(dep, dry_run=dry_run)
                stats.removed_paths += 1
        legacy_build = build_root / fp_dir.name
        if legacy_build.is_dir():
            stats.reclaimed_bytes += _remove_path(legacy_build, dry_run=dry_run)
            stats.removed_paths += 1


def _prune_superseded(units: list[UnitEntry], now: float, *, dry_run: bool, stats: SweepStats) -> list[UnitEntry]:
    grouped: dict[tuple[str, ...], list[UnitEntry]] = {}
    retained: list[UnitEntry] = []
    for unit in units:
        if unit.group_key is None:
            retained.append(unit)
        else:
            grouped.setdefault(unit.group_key, []).append(unit)
    for members in grouped.values():
        ordered = sorted(members, key=lambda item: item.timestamp, reverse=True)
        newest = ordered[0]
        retained.append(newest)
        for older in ordered[1:]:
            if (newest.timestamp - older.timestamp) >= SUPERSEDED_GAP_SECONDS and (now - older.timestamp) >= SUPERSEDED_GAP_SECONDS:
                stats.reclaimed_bytes += _remove_path(older.path, dry_run=dry_run)
                stats.removed_paths += 1
            else:
                retained.append(older)
    return retained


def _prune_by_age_and_size(
    target_dir: Path,
    entries: list[UnitEntry],
    now: float,
    *,
    max_age_days: int,
    max_size_mb: int,
    dry_run: bool,
    stats: SweepStats,
) -> None:
    age_cutoff = now - max_age_days * 86400.0
    grace_cutoff = now - ACTIVE_GRACE_SECONDS
    remaining: list[UnitEntry] = []
    for entry in entries:
        if entry.timestamp < age_cutoff and entry.timestamp < grace_cutoff:
            stats.reclaimed_bytes += _remove_path(entry.path, dry_run=dry_run)
            stats.removed_paths += 1
        else:
            remaining.append(entry)
    max_bytes = max_size_mb * 1024 * 1024
    current_bytes = _dir_size(target_dir)
    if dry_run:
        current_bytes = max(0, current_bytes - stats.reclaimed_bytes)
    if current_bytes <= max_bytes:
        stats.remaining_bytes += current_bytes
        return
    evictable = sorted(
        (entry for entry in remaining if entry.timestamp < grace_cutoff),
        key=lambda item: (item.priority, item.timestamp),
    )
    for entry in evictable:
        if current_bytes <= max_bytes:
            break
        reclaimed = _remove_path(entry.path, dry_run=dry_run)
        stats.reclaimed_bytes += reclaimed
        stats.removed_paths += 1
        current_bytes = max(0, current_bytes - reclaimed)
    stats.remaining_bytes += current_bytes


def _prune_empty_build_dirs(target_dir: Path, *, dry_run: bool) -> None:
    if dry_run:
        return
    for profile_dir in target_dir.iterdir():
        build_root = profile_dir / "build"
        if not build_root.is_dir():
            continue
        for pkg_dir in build_root.iterdir():
            if pkg_dir.is_dir() and not any(pkg_dir.iterdir()):
                try:
                    pkg_dir.rmdir()
                except OSError:
                    continue


def sweep_target_dir(
    target_dir: Path,
    *,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    max_size_mb: int = DEFAULT_MAX_SIZE_MB,
    dry_run: bool = False,
    now: float | None = None,
) -> SweepStats:
    """Prune stale build artifacts inside one Cargo target directory."""
    stats = SweepStats()
    if not target_dir.is_dir():
        return stats
    stats.target_dirs = 1
    current_time = time.time() if now is None else now
    age_cutoff = current_time - max_age_days * 86400.0
    all_entries: list[UnitEntry] = []
    for child in sorted(target_dir.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if not any((child / sub).is_dir() for sub in ("build", "incremental", ".fingerprint", "deps")):
            continue
        _sweep_legacy_layout(child, age_cutoff, dry_run=dry_run, stats=stats)
        units = _scan_new_layout_units(child, current_time, dry_run=dry_run, stats=stats)
        kept_units = _prune_superseded(units, current_time, dry_run=dry_run, stats=stats)
        all_entries.extend(kept_units)
        all_entries.extend(_scan_incremental_sessions(child))
    _prune_by_age_and_size(
        target_dir,
        all_entries,
        current_time,
        max_age_days=max_age_days,
        max_size_mb=max_size_mb,
        dry_run=dry_run,
        stats=stats,
    )
    _prune_empty_build_dirs(target_dir, dry_run=dry_run)
    return stats


def sweep_repository(
    target: Path,
    *,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    max_size_mb: int = DEFAULT_MAX_SIZE_MB,
    dry_run: bool = False,
    now: float | None = None,
) -> SweepStats:
    """Prune stale Cargo artifacts for every Cargo target directory under target."""
    totals = SweepStats()
    for target_dir in discover_target_dirs(target):
        sub = sweep_target_dir(
            target_dir,
            max_age_days=max_age_days,
            max_size_mb=max_size_mb,
            dry_run=dry_run,
            now=now,
        )
        totals.target_dirs += sub.target_dirs
        totals.removed_paths += sub.removed_paths
        totals.reclaimed_bytes += sub.reclaimed_bytes
        totals.remaining_bytes += sub.remaining_bytes
    return totals


def _format_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def rust_sweep(
    target: Annotated[Path, Parameter(name="--target")] = Path("."),
    *,
    max_age_days: Annotated[int, Parameter(name="--max-age-days")] = DEFAULT_MAX_AGE_DAYS,
    max_size_mb: Annotated[int, Parameter(name="--max-size-mb")] = DEFAULT_MAX_SIZE_MB,
    dry_run: Annotated[bool, Parameter(name="--dry-run")] = False,
) -> None:
    """Prune stale Cargo build units, orphaned temporaries, and excess target caches."""
    stats = sweep_repository(
        target,
        max_age_days=max_age_days,
        max_size_mb=max_size_mb,
        dry_run=dry_run,
    )
    prefix = "rust-sweep (dry-run)" if dry_run else "rust-sweep"
    print(
        f"{prefix}: targets={stats.target_dirs} removed={stats.removed_paths} "
        f"reclaimed={_format_mb(stats.reclaimed_bytes)} remaining={_format_mb(stats.remaining_bytes)}"
    )


_RUST_BUILD_PATTERNS = (
    re.compile(r"\bcargo\s+build\b"),
    re.compile(r"\bcargo\s+install\b[^\n]*--path\b"),
    re.compile(r"(?:@tauri-apps/cli|\btauri)\s+build\b"),
    re.compile(r"\bmaturin\s+(?:build|develop)\b"),
    re.compile(r"""["']cargo["']\s*,\s*["']build["']"""),
    re.compile(r"""["'](?:@tauri-apps/cli|tauri)["']\s*,\s*["']build["']"""),
    re.compile(r"""["']maturin["']\s*,\s*["'](?:build|develop)["']"""),
)

_RUST_CLEANUP_PATTERNS = (
    re.compile(r"\bai-review-ci\s+rust-sweep\b"),
    re.compile(r"""["']ai-review-ci["']\s*,\s*["']rust-sweep["']"""),
    re.compile(r"ai-review-ci/justfiles/rust\.just\b[^\n]*\b_(?:rust-sweep|rust-build)\b"),
)

_PACKAGE_SCRIPT_CALL_RE = re.compile(r"\b(?:bun|npm|pnpm|yarn)\s+run\s+(?:--[^\s]+\s+)*([A-Za-z0-9:_-]+)")
_LOCAL_SCRIPT_REF_RE = re.compile(r"""(?:^|[\s"'@=(])((?:\./)?(?:scripts|bin|tools)/[A-Za-z0-9_./-]+)""")
_JUST_CALL_RE = re.compile(r"\bjust\s+(?:--?[A-Za-z0-9_-]+(?:\s+\S+)?\s+)*([A-Za-z_][A-Za-z0-9_-]*)")


def _flatten_just_fragment(fragment: Any) -> str:
    if isinstance(fragment, str):
        return fragment
    if isinstance(fragment, list):
        return "".join(_flatten_just_fragment(item) for item in fragment)
    return ""


def _render_recipe_body(recipe_data: dict[str, Any]) -> str:
    body = recipe_data.get("body", [])
    if not isinstance(body, list):
        return ""
    return "\n".join(_flatten_just_fragment(line) for line in body)


def _has_rust_build_marker(text: str) -> bool:
    return any(pattern.search(text) is not None for pattern in _RUST_BUILD_PATTERNS)


def _has_rust_cleanup_marker(text: str) -> bool:
    return any(pattern.search(text) is not None for pattern in _RUST_CLEANUP_PATTERNS)


def _package_scripts(target: Path) -> dict[str, str]:
    scripts: dict[str, str] = {}
    for candidate in (target / "package.json", target / "desktop" / "package.json"):
        if not candidate.is_file():
            continue
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        raw = data.get("scripts") if isinstance(data, dict) else None
        if isinstance(raw, dict):
            for name, value in raw.items():
                if isinstance(name, str) and isinstance(value, str):
                    scripts.setdefault(name, value)
    return scripts


def _referenced_script_texts(target: Path, text: str) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    seen: set[Path] = set()

    def collect(source_text: str, depth: int) -> None:
        for match in _LOCAL_SCRIPT_REF_RE.finditer(source_text):
            rel = match.group(1).removeprefix("./")
            candidate = (target / rel).resolve()
            if candidate in seen or not candidate.is_file():
                continue
            try:
                candidate.relative_to(target.resolve())
            except ValueError:
                continue
            seen.add(candidate)
            try:
                content = candidate.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            found.append((candidate, content))
            if depth > 0:
                collect(content, depth - 1)

    collect(text, 1)
    return found


def _dump_justfile_recipes(target: Path, justfile: Path) -> dict[str, dict[str, Any]]:
    result = subprocess.run(
        ["just", "--justfile", str(justfile), "-d", str(target), "--dump", "--dump-format", "json"],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return {}
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        return {}
    recipes = payload.get("recipes") if isinstance(payload, dict) else None
    if not isinstance(recipes, dict):
        return {}
    return {name: data for name, data in recipes.items() if isinstance(name, str) and isinstance(data, dict)}


def _recipe_calls_cleanup(
    recipe_name: str,
    bodies: dict[str, str],
    scripts_by_recipe: dict[str, list[tuple[Path, str]]],
    visited: set[str] | None = None,
) -> bool:
    seen = set() if visited is None else visited
    if recipe_name in seen:
        return False
    seen.add(recipe_name)
    body = bodies.get(recipe_name, "")
    if _has_rust_cleanup_marker(body):
        return True
    if any(_has_rust_cleanup_marker(content) for _, content in scripts_by_recipe.get(recipe_name, ())):
        return True
    for match in _JUST_CALL_RE.finditer(body):
        callee = match.group(1)
        if callee in bodies and _recipe_calls_cleanup(callee, bodies, scripts_by_recipe, seen):
            return True
    return False


def rust_build_cleanup_violations(target: Path, justfile: Path) -> list[str]:
    """Return violation messages for Rust build recipes that omit central target cleanup."""
    if not justfile.is_file() or not discover_cargo_manifests(target):
        return []
    recipes = _dump_justfile_recipes(target, justfile)
    if not recipes:
        return []
    pkg_scripts = _package_scripts(target)
    bodies = {name: _render_recipe_body(data) for name, data in recipes.items()}
    scripts_by_recipe = {name: _referenced_script_texts(target, body) for name, body in bodies.items()}
    violations: list[str] = []
    for name in sorted(recipes):
        body = bodies[name]
        direct_build = _has_rust_build_marker(body)
        pkg_build = any(
            _has_rust_build_marker(pkg_scripts[match.group(1)])
            for match in _PACKAGE_SCRIPT_CALL_RE.finditer(body)
            if match.group(1) in pkg_scripts
        )
        script_build = any(_has_rust_build_marker(content) for _, content in scripts_by_recipe[name])
        if not (direct_build or pkg_build or script_build):
            continue
        if _recipe_calls_cleanup(name, bodies, scripts_by_recipe):
            continue
        violations.append(
            f"{justfile} rust-build-cleanup: recipe `{name}` builds Rust without invoking "
            "`ai-review-ci rust-sweep` or `just -f ~/ai-review-ci/justfiles/rust.just -d . _rust-sweep` / `_rust-build`"
        )
    return violations


def check_rust_build_cleanup(
    target: Annotated[Path, Parameter(name="--target")] = Path("."),
) -> None:
    """Fail if a repository with Cargo.toml has Rust build recipes omitting central cleanup."""
    target_root = target.resolve()
    if not discover_cargo_manifests(target_root):
        print(f"No Cargo.toml manifests found under {target_root}; Rust build cleanup check skipped.")
        return
    candidates = [target_root / "justfile", target_root / "Justfile"]
    existing = [candidate for candidate in candidates if candidate.is_file()]
    if len(existing) != 1:
        print(f"rust-build-cleanup: {target_root} has Cargo.toml but no single root justfile.", file=sys.stderr)
        sys.exit(1)
    violations = rust_build_cleanup_violations(target_root, existing[0])
    if violations:
        for violation in violations:
            print(violation, file=sys.stderr)
        sys.exit(1)
    print(f"Rust build cleanup check passed for {target_root}.")
