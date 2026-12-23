"""Terminating the launcher stops the command it started in the container."""

import os
from pathlib import Path
import signal
import subprocess
import time
import uuid

import pytest

from tests import sage_runtime


pytestmark = pytest.mark.host_boundary
ROOT = Path(__file__).resolve().parents[1]


def _processes(marker: str) -> list[str]:
    result = subprocess.run(["ps", "-eo", "pid,args"], text=True, capture_output=True, check=True)
    return [line for line in result.stdout.splitlines() if marker in line]


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_signal_to_launcher_stops_container_command(tmp_path: Path, sig: signal.Signals) -> None:
    bin_dir = tmp_path / "bin"
    sage_runtime.install(bin_dir, tmp_path / "runtime", {"sage-research": {"running": "true"}})
    octave = bin_dir / "octave"
    octave.write_text("#!/bin/sh\nsleep 300\n")
    octave.chmod(0o755)
    launcher = tmp_path / "octave-link"
    launcher.mkdir()
    (launcher / "octave").symlink_to(ROOT / "scripts" / "sage-docker")
    marker = f"sleeper-{uuid.uuid4().hex}"

    process = subprocess.Popen(
        [str(launcher / "octave"), marker], cwd=tmp_path, stdin=subprocess.DEVNULL,
        env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}"),
    )
    deadline = time.monotonic() + 30
    while not _processes(f"{bin_dir}/octave {marker}"):
        assert time.monotonic() < deadline, "the command never started in the container"
        time.sleep(0.2)

    process.send_signal(sig)
    process.wait(timeout=15)
    deadline = time.monotonic() + 5
    while _processes(f"{bin_dir}/octave {marker}") and time.monotonic() < deadline:
        time.sleep(0.2)
    assert _processes(f"{bin_dir}/octave {marker}") == []
    assert process.returncode == 128 + sig
