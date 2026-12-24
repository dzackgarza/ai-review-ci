import json
import os
import pathlib
import subprocess
import sys
from typing import Any

import pytest

from ai_review_ci.doctor import doctor_preflight, doctor_report
from ai_review_ci.install import _write_trigger_workflows
from ai_review_ci.rust_sweep import (
    rust_build_cleanup_violations,
    sweep_repository,
    sweep_target_dir,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHARED_JUST = ROOT / "justfiles" / "shared.just"
RUST_JUST = ROOT / "justfiles" / "rust.just"


def _set_mtime(path: pathlib.Path, ts: float) -> None:
    os.utime(path, (ts, ts))


def _make_new_layout_unit(
    target_dir: pathlib.Path,
    profile: str,
    pkg: str,
    unit_hash: str,
    *,
    target_stem: str,
    features: str,
    ts: float,
    payload_bytes: int,
    source: int = 1,
    deps: tuple[int, ...] = (),
) -> pathlib.Path:
    unit = target_dir / profile / "build" / pkg / unit_hash
    fp = unit / "fingerprint"
    out = unit / "out"
    fp.mkdir(parents=True)
    out.mkdir(parents=True)
    (fp / f"{target_stem}.json").write_text(
        json.dumps({"features": features, "profile": 1, "target": 1, "path": source, "compile_kind": 0, "deps": deps}),
        encoding="utf-8",
    )
    invoked = fp / "invoked.timestamp"
    invoked.write_text("", encoding="utf-8")
    _set_mtime(invoked, ts)
    artifact = out / f"lib{pkg}-{unit_hash}.rlib"
    artifact.write_bytes(b"x" * payload_bytes)
    _set_mtime(artifact, ts)
    return unit


def _init_git_repo(project: pathlib.Path) -> None:
    for cmd in (
        ["git", "-C", str(project), "init", "-q"],
        ["git", "-C", str(project), "config", "user.email", "test@example.invalid"],
        ["git", "-C", str(project), "config", "user.name", "Test"],
        ["git", "-C", str(project), "config", "core.hooksPath", str(ROOT / "repo-hooks")],
    ):
        assert subprocess.run(cmd, check=False, capture_output=True).returncode == 0
    (project / "README.md").write_text("# fixture\n", encoding="utf-8")
    assert subprocess.run(["git", "-C", str(project), "add", "README.md"], check=False).returncode == 0
    assert (
        subprocess.run(
            ["git", "-C", str(project), "-c", "core.hooksPath=/dev/null", "commit", "-m", "baseline"],
            check=False,
            capture_output=True,
        ).returncode
        == 0
    )


def test_sweep_prunes_debris_superseded_hashes_age_and_size_cap(tmp_path: pathlib.Path) -> None:
    now = 1_800_000_000.0
    target_dir = tmp_path / "target"

    live_server = _make_new_layout_unit(
        target_dir, "debug", "app", "aaa111", target_stem="lib-app", features='["server"]', ts=now - 30.0, payload_bytes=200_000
    )
    stale_rcgu = live_server / "out" / "app-aaa111.old.rcgu.o"
    stale_rcgu.write_bytes(b"r" * 500_000)
    _set_mtime(stale_rcgu, now - 3600.0)
    tmp_file = live_server / "out" / "app.tmpdeadbeef"
    tmp_file.write_bytes(b"t" * 400_000)
    _set_mtime(tmp_file, now - 3600.0)

    superseded_server = _make_new_layout_unit(
        target_dir, "debug", "app", "bbb222", target_stem="lib-app", features='["server"]', ts=now - 600.0, payload_bytes=300_000
    )
    distinct_desktop = _make_new_layout_unit(
        target_dir, "debug", "app", "ccc333", target_stem="lib-app", features='["desktop"]', ts=now - 600.0, payload_bytes=200_000
    )
    expired_dep = _make_new_layout_unit(
        target_dir, "debug", "olddep", "ddd444", target_stem="lib-olddep", features="[]", ts=now - 10 * 86400.0, payload_bytes=250_000
    )
    inc_dir = target_dir / "debug" / "incremental" / "app-oldinc"
    inc_dir.mkdir(parents=True)
    inc_blob = inc_dir / "s.bin"
    inc_blob.write_bytes(b"i" * 1_200_000)
    _set_mtime(inc_blob, now - 500.0)
    _set_mtime(inc_dir, now - 500.0)

    dry = sweep_target_dir(target_dir, max_age_days=7, max_size_mb=1, dry_run=True, now=now)
    assert dry.reclaimed_bytes > 2_000_000
    assert stale_rcgu.exists()
    assert tmp_file.exists()
    assert superseded_server.exists()
    assert expired_dep.exists()
    assert inc_dir.exists()

    actual = sweep_target_dir(target_dir, max_age_days=7, max_size_mb=1, dry_run=False, now=now)
    assert actual.removed_paths >= 5
    assert live_server.exists()
    assert (live_server / "out" / "libapp-aaa111.rlib").exists()
    assert not stale_rcgu.exists()
    assert not tmp_file.exists()
    assert not superseded_server.exists()
    assert distinct_desktop.exists()
    assert not expired_dep.exists()
    assert not inc_dir.exists()


@pytest.mark.parametrize(
    ("stem", "older", "newer"),
    [
        ("lib-nix", {"source": 28}, {"source": 31}),
        ("run-build-script-build-script-build", {"source": 0, "deps": (28,)}, {"source": 0, "deps": (31,)}),
    ],
)
def test_sweep_keeps_every_version_of_a_dependency(
    tmp_path: pathlib.Path, stem: str, older: dict[str, Any], newer: dict[str, Any]
) -> None:
    now = 1_800_000_000.0
    units = [
        _make_new_layout_unit(tmp_path, "debug", "nix", name, target_stem=stem, features="[]", ts=now - age, payload_bytes=10, **identity)
        for name, age, identity in (("aaa111", 200.0, older), ("bbb222", 30.0, newer))
    ]

    stats = sweep_target_dir(tmp_path, now=now)

    assert stats.removed_paths == 0
    assert all(unit.exists() for unit in units)


def test_sweep_prunes_legacy_cargo_layout(tmp_path: pathlib.Path) -> None:
    now = 1_800_000_000.0
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "legacy"\nversion = "0.1.0"\n', encoding="utf-8")
    target_dir = tmp_path / "target"
    fp_old = target_dir / "debug" / ".fingerprint" / "dep-deadbeef"
    fp_old.mkdir(parents=True)
    ts_old = fp_old / "invoked.timestamp"
    ts_old.write_text("", encoding="utf-8")
    _set_mtime(ts_old, now - 9 * 86400.0)
    deps_dir = target_dir / "debug" / "deps"
    deps_dir.mkdir(parents=True)
    dep_rlib = deps_dir / "libdep-deadbeef.rlib"
    dep_rlib.write_bytes(b"d" * 100_000)

    fp_new = target_dir / "debug" / ".fingerprint" / "dep-cafebabe"
    fp_new.mkdir(parents=True)
    ts_new = fp_new / "invoked.timestamp"
    ts_new.write_text("", encoding="utf-8")
    _set_mtime(ts_new, now - 30.0)
    keep_rlib = deps_dir / "libdep-cafebabe.rlib"
    keep_rlib.write_bytes(b"k" * 100_000)

    stats = sweep_repository(tmp_path, max_age_days=7, max_size_mb=1024, now=now)
    assert stats.target_dirs == 1
    assert not fp_old.exists()
    assert not dep_rlib.exists()
    assert fp_new.exists()
    assert keep_rlib.exists()


def test_doctor_and_preflight_reject_rust_build_recipe_without_cleanup(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project = tmp_path / "bun-tauri-bad"
    project.mkdir()
    _init_git_repo(project)
    (project / "package.json").write_text(json.dumps({"scripts": {"package": "tauri build --bundles deb"}}) + "\n", encoding="utf-8")
    (project / "bun.lock").write_text("", encoding="utf-8")
    (project / "src-tauri").mkdir()
    (project / "src-tauri" / "Cargo.toml").write_text('[package]\nname = "app"\nversion = "0.1.0"\n', encoding="utf-8")
    scaffold = (ROOT / "src" / "ai_review_ci" / "scaffolds" / "bun" / "justfile").read_text(encoding="utf-8")
    (project / "justfile").write_text(
        scaffold
        + "\n[private]\nbuild-rust:\n    cargo build --manifest-path src-tauri/Cargo.toml\n"
        + "\n[private]\npackage:\n    bun run package\n",
        encoding="utf-8",
    )
    _write_trigger_workflows(project, "bun")

    report = doctor_report(project)
    assert report.global_status == "misconfigured"
    evidences = [f.evidence for f in report.findings if f.surface == "justfile_conformance"]
    assert any("`build-rust`" in e and "rust-build-cleanup" in e for e in evidences)
    assert any("`package`" in e and "rust-build-cleanup" in e for e in evidences)

    with pytest.raises(SystemExit):
        doctor_preflight(project)
    assert "rust-build-cleanup" in capsys.readouterr().err

    shared_check = subprocess.run(
        ["just", "-f", str(SHARED_JUST), "-d", str(project), "_check-rust-build-cleanup"],
        text=True,
        capture_output=True,
        check=False,
    )
    assert shared_check.returncode != 0
    assert "rust-build-cleanup" in (shared_check.stdout + shared_check.stderr)


def test_doctor_accepts_rust_build_recipes_with_central_cleanup_and_script_delegation(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-tauri-good"
    project.mkdir()
    _init_git_repo(project)
    (project / "package.json").write_text(json.dumps({"scripts": {"package": "tauri build --bundles deb"}}) + "\n", encoding="utf-8")
    (project / "bun.lock").write_text("", encoding="utf-8")
    (project / "src-tauri").mkdir()
    (project / "src-tauri" / "Cargo.toml").write_text('[package]\nname = "app"\nversion = "0.1.0"\n', encoding="utf-8")
    (project / "scripts").mkdir()
    (project / "scripts" / "build.sh").write_text(
        "#!/usr/bin/env bash\ncargo build --manifest-path src-tauri/Cargo.toml\nai-review-ci rust-sweep --target .\n",
        encoding="utf-8",
    )
    scaffold = (ROOT / "src" / "ai_review_ci" / "scaffolds" / "bun" / "justfile").read_text(encoding="utf-8")
    (project / "justfile").write_text(
        scaffold
        + "\n[private]\nbuild:\n    @scripts/build.sh\n"
        + "\n[private]\npackage:\n    bun run package\n    @ai-review-ci rust-sweep --target .\n",
        encoding="utf-8",
    )
    _write_trigger_workflows(project, "bun")

    assert rust_build_cleanup_violations(project, project / "justfile") == []
    report = doctor_report(project)
    assert report.global_status == "current"


def test_doctor_preflight_allows_rust_sweep_delegation_in_bun_test_ci(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "bun-tauri-ci"
    project.mkdir()
    _init_git_repo(project)
    (project / "package.json").write_text(json.dumps({"scripts": {}}) + "\n", encoding="utf-8")
    (project / "bun.lock").write_text("", encoding="utf-8")
    (project / "src-tauri").mkdir()
    (project / "src-tauri" / "Cargo.toml").write_text('[package]\nname = "app"\nversion = "0.1.0"\n', encoding="utf-8")
    scaffold = (ROOT / "src" / "ai_review_ci" / "scaffolds" / "bun" / "justfile").read_text(encoding="utf-8")
    updated = scaffold.replace(
        "test-ci:\n    @just -d . -f ~/ai-review-ci/justfiles/bun.just test-ci",
        "test-prepare:\n    cargo build --manifest-path src-tauri/Cargo.toml\n    @just -f ~/ai-review-ci/justfiles/rust.just -d . _rust-sweep\n\n[private]\ntest-ci: test-prepare\n    @just -d . -f ~/ai-review-ci/justfiles/bun.just test-ci",
    )
    (project / "justfile").write_text(updated, encoding="utf-8")
    _write_trigger_workflows(project, "bun")

    doctor_preflight(project)
    assert doctor_report(project).global_status == "current"

    shared_check = subprocess.run(
        ["just", "-f", str(SHARED_JUST), "-d", str(project), "_check-rust-build-cleanup"],
        text=True,
        capture_output=True,
        check=False,
    )
    assert shared_check.returncode == 0, shared_check.stdout + shared_check.stderr

    sweep_recipe = subprocess.run(
        ["just", "-f", str(RUST_JUST), "-d", str(project), "_rust-sweep"],
        env={key: value for key, value in os.environ.items() if key != "GITHUB_ACTIONS"},
        text=True,
        capture_output=True,
        check=False,
    )
    assert sweep_recipe.returncode == 0, sweep_recipe.stdout + sweep_recipe.stderr
    assert "rust-sweep: targets=" in sweep_recipe.stdout


def test_check_rust_build_cleanup_cli_skips_non_rust_repo(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "python-only"
    project.mkdir()
    (project / "pyproject.toml").write_text('[project]\nname = "py"\nversion = "0.1.0"\n', encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.cli", "check-rust-build-cleanup", "--target", str(project)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "skipped" in result.stdout
