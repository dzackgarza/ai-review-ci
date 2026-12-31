"""A document tool started through the launcher sees the caller's exported environment."""

import os
from pathlib import Path
import subprocess
import tempfile
import uuid

import pytest

from tests import sage_runtime


ROOT = Path(__file__).resolve().parents[1]
RUNNING = {"sage-research": {"running": "true"}}


@pytest.mark.host_boundary
def test_pandoc_lua_filter_loads_module_from_caller_lua_path() -> None:
    cache = Path.home() / ".cache" / "sage-docker-tmp"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        work = Path(directory)
        pandoc = work / "pandoc"
        pandoc.symlink_to(ROOT / "scripts" / "sage-docker")
        modules = work / "modules"
        modules.mkdir()
        word = f"word{uuid.uuid4().hex}"
        (modules / "utilities.lua").write_text(f'return {{word = "{word}"}}\n')
        (work / "filter.lua").write_text(
            'local utilities = require "utilities"\n'
            "function Para(para) return pandoc.Para{pandoc.Str(utilities.word)} end\n"
        )

        result = subprocess.run(
            [str(pandoc), "-t", "plain", "--lua-filter", "filter.lua"],
            cwd=work, input="hello\n", text=True, capture_output=True, check=False, timeout=60,
            env=dict(os.environ, LUA_PATH=f"{modules}/?.lua;;"),
        )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{word}\n"


@pytest.mark.host_boundary
def test_lualatex_compiles_under_host_locale() -> None:
    cache = Path.home() / ".cache" / "sage-docker-tmp"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        work = Path(directory)
        lualatex = work / "lualatex"
        lualatex.symlink_to(ROOT / "scripts" / "sage-docker")
        (work / "t.tex").write_text("\\documentclass{article}\\begin{document}x\\end{document}\n")

        result = subprocess.run(
            [str(lualatex), "-interaction=batchmode", "t.tex"],
            cwd=work, text=True, capture_output=True, check=False, timeout=60,
            env=dict(os.environ, LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8", LANGUAGE="en_US"),
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert (work / "t.pdf").read_bytes().startswith(b"%PDF-")


def _fake_pandoc(bin_dir: Path) -> None:
    pandoc = bin_dir / "pandoc"
    pandoc.write_text('#!/bin/sh\nprintf "%s|%s|%s\\n" "$*" "$LUA_PATH" "${HOME:-unset}"\n')
    pandoc.chmod(0o755)


def test_launcher_forwards_the_callers_exported_environment_to_the_document_tool(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    state = sage_runtime.install(bin_dir, tmp_path / "runtime", RUNNING)
    _fake_pandoc(bin_dir)
    pandoc = tmp_path / "pandoc"
    pandoc.symlink_to(ROOT / "scripts" / "sage-docker")

    result = subprocess.run(
        [str(pandoc), "--version"], cwd=tmp_path, text=True, capture_output=True, check=False, timeout=60,
        env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", LUA_PATH="/caller/?.lua;;"),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "--version|/caller/?.lua;;|unset\n"
    run = next(call for call in sage_runtime.calls(state) if "setsid" in call)
    path = next(entry for entry in run if entry.startswith("PATH="))
    assert path.startswith(f"PATH={bin_dir}:")
    assert path.endswith(":/sage/.venv/bin:/opt/elan/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    assert path.split(":").count("/usr/bin") == 1
    assert not [entry for entry in run if entry.startswith("HOME=")]


def test_launcher_drops_a_temporary_directory_that_the_container_does_not_hold(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    sage_runtime.install(bin_dir, tmp_path / "runtime", RUNNING)
    tool = bin_dir / "pandoc"
    tool.write_text('#!/bin/sh\nprintf "%s\\n" "${TMPDIR:-unset}"\n')
    tool.chmod(0o755)
    pandoc = tmp_path / "pandoc"
    pandoc.symlink_to(ROOT / "scripts" / "sage-docker")
    held = tmp_path / "held"
    held.mkdir()

    def temporary(directory: Path) -> str:
        result = subprocess.run(
            [str(pandoc)], cwd=tmp_path, text=True, capture_output=True, check=False, timeout=60,
            env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", TMPDIR=str(directory)),
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    assert temporary(held) == f"{held}\n"
    assert temporary(tmp_path / "absent") == "unset\n"


def test_installed_link_runs_the_tool_in_the_sage_namespace_container(tmp_path: Path) -> None:
    home = tmp_path / "home"
    bin_dir = tmp_path / "bin"
    state = sage_runtime.install(bin_dir, tmp_path / "runtime", RUNNING)
    _fake_pandoc(bin_dir)
    (home / ".local" / "bin").mkdir(parents=True)
    pandoc = home / ".local" / "bin" / "pandoc"
    pandoc.symlink_to(ROOT / "scripts" / "sage-docker")
    other_home = tmp_path / "other-home"
    other_home.mkdir()

    result = subprocess.run(
        [str(pandoc), "--version"], cwd=tmp_path, text=True, capture_output=True, check=False, timeout=60,
        env=dict(os.environ, HOME=str(other_home), PATH=f"{bin_dir}:{os.environ['PATH']}"),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert [call[0] for call in sage_runtime.calls(state)] == ["inspect", "exec", "exec"]
    assert sage_runtime.calls(state)[0] == ["inspect", "--format", "{{.State.Running}}", "sage-research"]


def test_launcher_runs_with_a_path_that_holds_only_the_tool_and_the_runtime(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    state = sage_runtime.install(bin_dir, tmp_path / "runtime", RUNNING)
    _fake_pandoc(bin_dir)
    pandoc = tmp_path / "pandoc"
    pandoc.symlink_to(ROOT / "scripts" / "sage-docker")

    result = subprocess.run(
        [str(pandoc), "--version"], cwd=tmp_path, text=True, capture_output=True, check=False, timeout=60,
        env=dict(os.environ, PATH=str(bin_dir)),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.startswith("--version|")


def test_launcher_link_called_inside_the_container_runs_the_tool_of_the_container(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    state = sage_runtime.install(bin_dir, tmp_path / "runtime", RUNNING)
    printf = tmp_path / "printf"
    printf.symlink_to(ROOT / "scripts" / "sage-docker")

    result = subprocess.run(
        [str(printf), "%s", "inside"], cwd=tmp_path, text=True, capture_output=True, check=False, timeout=60,
        env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", SAGE_DOCKER_CONTAINER="1"),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "inside"
    assert sage_runtime.calls(state) == []


def test_tool_of_the_caller_that_calls_the_launcher_link_inside_the_container_reaches_the_tool_of_the_container(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    state = sage_runtime.install(bin_dir, tmp_path / "runtime", RUNNING)
    link = tmp_path / "links" / "printf"
    link.parent.mkdir()
    link.symlink_to(ROOT / "scripts" / "sage-docker")
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    shim = shim_dir / "printf"
    shim.write_text(f'#!/bin/sh\necho shim\nexec {link} "$@"\n')
    shim.chmod(0o755)

    result = subprocess.run(
        [str(shim), "%s", "inside"], cwd=tmp_path, text=True, capture_output=True, check=False, timeout=20,
        env=dict(os.environ, PATH=f"{shim_dir}:{link.parent}:{bin_dir}:{os.environ['PATH']}", SAGE_DOCKER_CONTAINER="1"),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "shim\ninside"
    assert sage_runtime.calls(state) == []


def test_launcher_link_called_inside_the_container_gives_the_tool_the_input_of_the_caller(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    sage_runtime.install(bin_dir, tmp_path / "runtime", RUNNING)
    cat = tmp_path / "cat"
    cat.symlink_to(ROOT / "scripts" / "sage-docker")

    result = subprocess.run(
        [str(cat)], cwd=tmp_path, input="from the caller\n", text=True, capture_output=True, check=False, timeout=20,
        env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", SAGE_DOCKER_CONTAINER="1"),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "from the caller\n"
