import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(
    not shutil.which("mksquashfs") or not shutil.which("unsquashfs"),
    reason="SquashFS tools are installed by the hosted Sage boundary job",
)
def test_runtime_archive_is_compressed_and_preserves_image_paths(tmp_path: Path) -> None:
    source = tmp_path / "source"
    python = source / "usr/bin/python"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"python runtime payload\n" * 100_000)
    python.chmod(0o755)
    os.link(python, python.with_name("python-hardlink"))
    (source / "bin").symlink_to("usr/bin")
    cert = source / "usr/share/cert.pem"
    cert.parent.mkdir(parents=True)
    cert.write_bytes(b"certificate payload\n")
    cert_link = source / "etc/ssl/certs/cert.pem"
    cert_link.parent.mkdir(parents=True)
    cert_link.symlink_to("/usr/share/cert.pem")
    uv = source / "opt/ai-review-ci/bin/uv"
    uv.parent.mkdir(parents=True)
    uv.write_bytes(b"uv runtime payload\n" * 100_000)
    uv.chmod(0o755)
    marker = source / "caller-home-marker"
    marker.write_bytes(b"caller-only input")
    archive = subprocess.check_output(
        ["tar", "-C", str(source), "-cf", "-", "usr", "bin", "etc/ssl/certs", "opt/ai-review-ci/bin/uv"],
        timeout=15,
    )
    packed = tmp_path / "runtime.sqfs"
    subprocess.run(
        ["bash", str(ROOT / "ci/sage-native-runner.sh"), "pack-runtime", str(packed)],
        input=archive,
        env={**os.environ, "RUNNER_TEMP": str(tmp_path)},
        check=True,
        timeout=60,
    )
    assert packed.stat().st_size < len(archive) // 8
    unpacked = tmp_path / "unpacked"
    subprocess.run(
        ["unsquashfs", "-no-progress", "-processors", "2", "-d", str(unpacked), str(packed)],
        check=True,
        timeout=30,
    )
    assert (unpacked / "usr/bin/python").read_bytes() == python.read_bytes()
    assert (unpacked / "usr/bin/python").stat().st_mode & 0o777 == 0o755
    assert (unpacked / "usr/bin/python-hardlink").samefile(unpacked / "usr/bin/python")
    assert (unpacked / "opt/ai-review-ci/bin/uv").read_bytes() == uv.read_bytes()
    assert (unpacked / "bin").readlink() == Path("usr/bin")
    assert (unpacked / "etc/ssl/certs/cert.pem").readlink() == Path("/usr/share/cert.pem")
    assert (unpacked / "usr/share/cert.pem").read_bytes() == cert.read_bytes()
    assert not (unpacked / marker.name).exists()
