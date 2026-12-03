"""A document tool started through the launcher sees the caller's exported environment."""

import os
from pathlib import Path
import subprocess
import tempfile
import uuid


ROOT = Path(__file__).resolve().parents[1]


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


def test_launcher_reaches_docker_through_xdg_runtime_dir(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "bin").mkdir(parents=True)
    record = tmp_path / "docker-hosts"
    docker = home / "bin" / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$DOCKER_HOST" >> {record}\n'
        'if [ "$1" = inspect ]; then echo true; fi\n'
    )
    docker.chmod(0o755)
    pandoc = tmp_path / "pandoc"
    pandoc.symlink_to(ROOT / "scripts" / "sage-docker")
    runtime = tmp_path / "runtime"

    result = subprocess.run(
        [str(pandoc), "--version"], cwd=tmp_path, text=True, capture_output=True,
        check=False, timeout=60, env=dict(os.environ, HOME=str(home), XDG_RUNTIME_DIR=str(runtime)),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert set(record.read_text().splitlines()) == {f"unix://{runtime}/docker.sock"}


def test_installed_link_finds_docker_in_its_own_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "bin").mkdir(parents=True)
    (home / ".local" / "bin").mkdir(parents=True)
    record = tmp_path / "docker-calls"
    docker = home / "bin" / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$1" >> {record}\n'
        'if [ "$1" = inspect ]; then echo true; fi\n'
    )
    docker.chmod(0o755)
    pandoc = home / ".local" / "bin" / "pandoc"
    pandoc.symlink_to(ROOT / "scripts" / "sage-docker")
    other_home = tmp_path / "other-home"
    other_home.mkdir()

    result = subprocess.run(
        [str(pandoc), "--version"], cwd=tmp_path, text=True, capture_output=True,
        check=False, timeout=60, env=dict(os.environ, HOME=str(other_home)),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert record.read_text().splitlines() == ["inspect", "exec", "exec"]
