"""Exercise both public cleanup and Git dispatch inside disposable private mounts."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_session_cleanup() -> None:
    subprocess.run(
        [
            "bwrap", "--dev-bind", "/", "/", "--perms", "01777", "--tmpfs", "/tmp",
            "--perms", "0700", "--dir", "/tmp/agent-scratch", "--chdir", "/tmp",
            "--", sys.executable, str(Path(__file__).resolve()),
        ],
        check=True,
    )


def exercise() -> None:
    scratch = Path("/tmp/agent-scratch")
    identity = scratch.stat()
    env = {**os.environ, "TMPDIR": str(scratch)}
    marker = scratch.parent / f".agent-scratch-{identity.st_dev}-{identity.st_ino}"
    caller = Path("/tmp/caller repo")
    caller.mkdir()
    shared = Path(f"/tmp/claude-{os.getuid()}")
    shared.mkdir()
    other = shared / "other-agent"
    other.write_text("preserve")
    (scratch / "external").symlink_to(shared)
    (scratch / "another-link").hardlink_to(other)
    tasks = scratch / "tasks"
    tasks.mkdir()
    output = tasks / "just-created"
    output.write_text("temporary")
    active = scratch / "busy"
    active.write_text("still needed")
    recipe = ["just", "-f", str(ROOT / "justfiles/shared.just"), "-d", "."]

    def run(*args: str, **overrides: str) -> str:
        return subprocess.run(
            args, cwd=caller, env=env | overrides, text=True, stdout=subprocess.PIPE, check=True,
        ).stdout

    assert "clean-agent-temps" in run(*recipe, "--list")
    recipe.append("clean-agent-temps")
    run(*recipe, "delete")
    assert output.read_text() == "temporary"
    marker.mkdir(mode=0o700)
    with active.open():
        preview = run(*recipe)
        assert str(output) in preview and str(active) not in preview
        run(*recipe, "delete", TMPDIR=str(shared))
        assert output.read_text() == "temporary"
        run(*recipe, "delete")
        assert not output.exists()
        output.write_text("for the commit")
        run("git", "init", "-q")
        run("git", "config", "core.hooksPath", str(ROOT / "repo-hooks"))
        run("git", "hook", "run", "post-merge", "--", "0")
        assert output.read_text() == "for the commit"
        run("git", "hook", "run", "post-commit")
        assert not output.exists()
        assert active.read_text() == "still needed"
        assert (scratch / "external").is_symlink()
        assert (scratch / "another-link").samefile(other)
        assert other.read_text() == "preserve"
    run(*recipe, "delete")
    assert not active.exists()


if __name__ == "__main__":
    exercise()
