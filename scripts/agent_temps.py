"""Clean only the calling launcher's private Linux scratch directory."""

import argparse
import fcntl
import os
import signal
import stat
from contextlib import ExitStack
from pathlib import Path

SCRATCH = Path("/tmp/agent-scratch")
UID = os.getuid()


def mount_id(fd: int) -> str:
    lines = Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines()
    return next(line.split()[1] for line in lines if line.startswith("mnt_id:"))


def authorized(fd: int) -> bool:
    root = os.fstat(fd)
    if root.st_uid != UID or stat.S_IMODE(root.st_mode) != 0o700:
        return False
    parent = SCRATCH.parent.stat()
    marker = SCRATCH.parent / f".agent-scratch-{root.st_dev}-{root.st_ino}"
    if parent.st_uid != UID or parent.st_dev != root.st_dev or not marker.exists():
        return False
    identity = marker.lstat()
    if (not stat.S_ISDIR(identity.st_mode) or identity.st_uid != UID
            or identity.st_dev != root.st_dev or stat.S_IMODE(identity.st_mode) != 0o700):
        return False
    # Codex may bind the same private directory onto itself inside its sandbox.
    mount = mount_id(fd)
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split()
        if fields[0] == mount:
            return (fields[3:5] in (["/", "/tmp"], ["/agent-scratch", str(SCRATCH)])
                    and " - tmpfs " in line)
    return False


def clean_file(parent: int, name: str, info: os.stat_result, delete: bool) -> bool:
    # A Linux write lease fails if another process has the file open or mapped.
    # Hold it through unlink so another opener cannot slip past the check.
    try:
        fd = os.open(name, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    except PermissionError:
        return False
    try:
        if not os.path.samestat(info, os.fstat(fd)):
            return False
        try:
            fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_WRLCK)
        except BlockingIOError:
            return False
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not os.path.samestat(info, current) or current.st_nlink != 1:
            return False
        if fcntl.fcntl(fd, fcntl.F_GETLEASE) != fcntl.F_WRLCK:
            return False
        if delete:
            os.unlink(name, dir_fd=parent)
        return True
    finally:
        os.close(fd)


def visit(directory: Path, fd: int, mount: str, delete: bool) -> int:
    names = os.listdir(fd)
    if ".git" in names:
        # Codex overlays an empty, read-only .git mount at writable roots.
        git = os.open(".git", os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
        try:
            if mount_id(git) == mount:
                return 0
        finally:
            os.close(git)
        names.remove(".git")
    size = 0
    for name in sorted(names):
        try:
            entry = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if entry.st_uid != UID:
                continue
            path = directory / name
            if stat.S_ISDIR(entry.st_mode):
                with ExitStack() as stack:
                    child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    stack.callback(os.close, child)
                    if os.path.samestat(entry, os.fstat(child)) and mount_id(child) == mount:
                        size += visit(path, child, mount, delete)
            elif (stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1
                  and not name.endswith(".lock") and clean_file(fd, name, entry, delete)):
                print(f"{'Deleted' if delete else 'Would delete'} {path}")
                size += entry.st_size
        except FileNotFoundError:
            continue  # The writer removed its own output.
    return size


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preview", "delete"))
    args = parser.parse_args()
    if os.environ.get("TMPDIR") != str(SCRATCH) or not SCRATCH.is_dir() or SCRATCH.is_symlink():
        print("No private agent scratch directory in this session. Skipping cleanup.")
        return
    fd = os.open(SCRATCH, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not authorized(fd):
            print("Scratch identity mismatch. Skipping cleanup.")
            return
        signal.signal(signal.SIGIO, signal.SIG_IGN)
        fcntl.flock(fd, fcntl.LOCK_EX)
        size = visit(SCRATCH, fd, mount_id(fd), args.mode == "delete")
        print(f"{args.mode}: {size} bytes")
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
