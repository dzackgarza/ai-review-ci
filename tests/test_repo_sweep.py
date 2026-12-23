"""A push removes stale, Git-ignored scratch, cache and build output, and nothing else."""

import os
import time
from pathlib import Path

from tests.test_development_tiers import LOCAL_PUSH, git
from tests.test_local_feedback import gate, published

OLD = time.time() - 30 * 86400

IGNORED = ".tmp/\ntmp/\n__pycache__/\ndist/\nbuild/\n.mypy_cache/\n.venv/\nnode_modules/\nnotes/\n.cache/\n*.egg-info/\n"


def place(repo: Path, name: str, *, old: bool) -> Path:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    if old:
        for aged in [path, *path.relative_to(repo).parents][:-1]:
            os.utime(repo / aged, (OLD, OLD))
    return path


def test_push_removes_stale_ignored_scratch_cache_and_build_output(tmp_path: Path) -> None:
    published(tmp_path, {".gitignore": IGNORED, "pkg/m.py": "VALUE = 1\n"})
    stale = [
        ".tmp/run-1/out.log",
        "tmp/scratch.txt",
        "pkg/__pycache__/m.cpython-312.pyc",
        ".mypy_cache/3.12/m.data.json",
        "dist/pkg-0.1.0.whl",
        "node_modules/.cache/babel/entry.json",
    ]
    fresh = [
        ".tmp/run-2/out.log",
        "pkg/__pycache__/m.cpython-314.pyc",
        ".mypy_cache/3.14/m.data.json",
        "dist/pkg-0.2.0.whl",
    ]
    kept_old = [
        ".venv/lib/site.py",
        "node_modules/left-pad/index.js",
        "build/lib/pkg/m.py",
        "notes/draft.md",
        ".cache/user.png",
        "pkg.egg-info/PKG-INFO",
        "scratch/unignored.txt",
    ]
    for name in stale + kept_old:
        place(tmp_path, name, old=True)
    for name in fresh:
        place(tmp_path, name, old=False)

    status, output = gate(tmp_path, LOCAL_PUSH)

    assert status == 0, output
    assert "repo-sweep: removed=6" in output, output
    assert [name for name in stale if (tmp_path / name).exists()] == []
    assert [name for name in fresh + kept_old if not (tmp_path / name).exists()] == []
    assert (tmp_path / "pkg/m.py").exists()


def test_push_removes_a_superseded_build_and_keeps_tracked_files_beside_it(tmp_path: Path) -> None:
    published(tmp_path, {".gitignore": "build/*\n!build/keep.txt\n", "build/keep.txt": "x"})
    os.utime(tmp_path / "build/keep.txt", (OLD, OLD))
    place(tmp_path, "build/stale.o", old=True)
    place(tmp_path, "build/new.o", old=False)

    status, output = gate(tmp_path, LOCAL_PUSH)

    assert status == 0, output
    assert (tmp_path / "build/keep.txt").exists()
    assert (tmp_path / "build/new.o").exists()
    assert not (tmp_path / "build/stale.o").exists()


def test_push_keeps_the_latest_build_when_no_newer_build_replaced_it(tmp_path: Path) -> None:
    published(tmp_path, {".gitignore": "dist/\n", "app.py": "VALUE = 1\n"})
    place(tmp_path, "dist/index.html", old=True)
    place(tmp_path, "dist/assets/app.js", old=True)

    status, output = gate(tmp_path, LOCAL_PUSH)

    assert status == 0, output
    assert "repo-sweep: removed=0" in output, output
    assert (tmp_path / "dist/index.html").exists()
    assert (tmp_path / "dist/assets/app.js").exists()
