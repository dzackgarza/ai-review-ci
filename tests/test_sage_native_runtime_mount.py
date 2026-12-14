import os
from pathlib import Path
import subprocess
from uuid import uuid4

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(
    os.environ.get("AI_REVIEW_CI_TEST_NATIVE_MOUNT") != "1",
    reason="requires the disposable hosted Docker/containerd boundary job",
)
def test_runtime_mount_preserves_image_paths_and_excludes_caller(tmp_path: Path) -> None:
    name = "ai-review-ci-mount-test-" + uuid4().hex
    ref = "docker.io/library/" + name + ":prepared"
    marker = tmp_path / "marker"
    marker.write_text("caller-only input")
    mounted = tmp_path / "rootfs"
    mounted.mkdir()
    runner = ["bash", str(ROOT / "ci/sage-native-runner.sh")]
    env = {**os.environ, "RUNNER_TEMP": str(tmp_path)}
    try:
        subprocess.run(
            ["docker", "run", "-d", "--name", name, "--network", "none",
             "--mount", f"type=bind,src={marker},dst=/caller-marker,readonly",
             "busybox:1.37.0", "sleep", "86400"],
            check=True, timeout=120,
        )
        subprocess.run(
            ["docker", "exec", name, "sh", "-ec",
             "test -f /caller-marker; mkdir -p /fixture/bin /fixture/etc; "
             "printf 'python payload' > /fixture/bin/python; chmod 755 /fixture/bin/python; "
             "ln /fixture/bin/python /fixture/bin/python-hardlink; "
             "ln -s bin /fixture/relative; ln -s /fixture/bin/python /fixture/etc/absolute; "
             "printf 'uv payload' > /fixture/bin/uv"],
            check=True, timeout=30,
        )
        subprocess.run(["docker", "commit", name, ref], check=True, timeout=60)
        subprocess.run([*runner, "mount-runtime", ref, str(mounted)], env=env, check=True, timeout=60)
        assert (mounted / "fixture/bin/python").read_bytes() == b"python payload"
        assert (mounted / "fixture/bin/python").stat().st_mode & 0o777 == 0o755
        assert (mounted / "fixture/bin/python-hardlink").samefile(mounted / "fixture/bin/python")
        assert (mounted / "fixture/bin/uv").read_bytes() == b"uv payload"
        assert (mounted / "fixture/relative").readlink() == Path("bin")
        assert (mounted / "fixture/etc/absolute").readlink() == Path("/fixture/bin/python")
        assert not (mounted / "caller-marker").exists()
        write = subprocess.run(
            ["sudo", "-n", "touch", str(mounted / "fixture/write-control")],
            capture_output=True, text=True, env={**env, "LC_ALL": "C"}, timeout=15,
        )
        assert write.returncode != 0
        assert "Read-only file system" in write.stderr
    finally:
        if subprocess.run(["mountpoint", "-q", str(mounted)], check=False).returncode == 0:
            subprocess.run([*runner, "unmount-runtime", str(mounted)], env=env, check=True, timeout=30)
        subprocess.run(["docker", "rm", "-f", name], check=False, timeout=30)
        subprocess.run(["docker", "image", "rm", ref], check=False, timeout=30)
