#!/usr/bin/env python3
"""Check a fork's candidate recipe configuration without consulting unstaged blobs.

Exit 0 to run the gate, 1 if no candidate is wired, 2 to reject an
uninspectable candidate or a wired candidate whose recipe graph differs from
what the hook would actually execute. The caller also checks untracked recipes.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

GATES = {"test-commit", "test-push"}
ROOT_NAMES = {"justfile", ".justfile"}


def git(*args):
    return subprocess.check_output(["git", *args])


def candidates(mode, refs):
    if mode == "pre-commit":
        yield None
        return
    for line in Path(refs).read_bytes().splitlines():
        fields = line.split()
        if len(fields) != 4:
            raise ValueError("malformed outgoing ref")
        oid = fields[1].decode("ascii")
        if set(oid) == {"0"}:
            continue
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid):
            raise ValueError("malformed outgoing object ID")
        kind = git("cat-file", "-t", oid).strip()
        if kind == b"tag":
            oid = git("rev-parse", "--verify", oid + "^{}").decode().strip()
            kind = git("cat-file", "-t", oid).strip()
        if kind == b"commit":
            yield oid
        elif kind not in (b"blob", b"tree"):
            raise ValueError(f"unknown outgoing object type {kind!r}")


def entries(commit, *, root_only=False):
    if commit is None:
        patterns = ("--", ":(icase,top,literal)justfile", ":(icase,top,literal).justfile") if root_only else ()
        raw = git("ls-files", "--stage", "-z", *patterns)
    else:
        flags = ("-z",) if root_only else ("-r", "-z")
        raw = git("ls-tree", *flags, commit)
    result = {}
    for item in raw.split(b"\0"):
        if not item:
            continue
        meta, name = item.split(b"\t", 1)
        fields = meta.decode("ascii").split()
        if commit is None:
            mode, oid, stage = fields
            if stage != "0":
                raise ValueError("unmerged candidate index")
        else:
            mode, kind, oid = fields
            if kind == "tree":
                continue
        result[os.fsdecode(name)] = (mode, oid)
    return result


def root_justfile(name):
    return name.lower() in ROOT_NAMES


def materialize(directory, files):
    """Read literal blobs, not checkout filters, export attributes or local files."""
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        assert proc.stdin is not None and proc.stdout is not None
        for name, (mode, oid) in files.items():
            if mode == "160000":
                continue
            proc.stdin.write(oid.encode("ascii") + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[1] != b"blob":
                raise ValueError(f"unreadable candidate blob {oid}")
            size = int(header[2])
            relative = Path(name)
            if relative.is_absolute() or any(part in ("..", ".git") for part in relative.parts):
                raise ValueError(f"unsafe candidate path {name!r}")
            path = directory / relative
            if not path.parent.resolve().is_relative_to(directory.resolve()):
                raise ValueError(f"candidate path escapes snapshot: {name!r}")
            path.parent.mkdir(parents=True, exist_ok=True)
            if mode == "120000":
                target = os.fsdecode(proc.stdout.read(size))
                path.symlink_to(target)
            else:
                with path.open("wb") as output:
                    remaining = size
                    while remaining:
                        chunk = proc.stdout.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            raise ValueError(f"truncated candidate blob {oid}")
                        output.write(chunk)
                        remaining -= len(chunk)
            if proc.stdout.read(1) != b"\n":
                raise ValueError(f"truncated candidate blob {oid}")
        proc.stdin.close()
        if proc.wait() != 0:
            raise ValueError("could not read candidate blobs")


def recipe_graph(directory, *, candidate=False):
    if not any(root_justfile(path.name) for path in directory.iterdir()):
        return None
    env = os.environ.copy()
    if candidate:
        for key in ("JUST_JUSTFILE", "JUST_WORKING_DIRECTORY", "JUST_CEILING"):
            env.pop(key, None)
    output = subprocess.check_output(
        ["just", "--ceiling", str(directory), "--dump", "--dump-format", "json"],
        cwd=directory,
        env=env,
    )
    graph = json.loads(output)
    return normalize(graph, directory)


def normalize(graph, directory):
    graph["source"] = os.path.relpath(graph["source"], directory)
    for module in graph["modules"].values():
        normalize(module, directory)
    return graph


def wired(graph):
    return graph is not None and bool(GATES & (graph["recipes"].keys() | graph["aliases"].keys()))


def candidate_graph(commit):
    """Materialize root recipes and their potential imports from literal Git blobs."""
    roots = {name: entry for name, entry in entries(commit, root_only=True).items() if root_justfile(name)}
    if not roots:
        return None
    with tempfile.TemporaryDirectory(prefix="qc-justfile-") as tmp:
        directory = Path(tmp)
        materialize(directory, roots)
        if any(path.is_symlink() or re.search(rb"\b(?:import|mod)\b", path.read_bytes()) for path in directory.iterdir()):
            materialize(directory, {name: entry for name, entry in entries(commit).items() if name not in roots})
        return recipe_graph(directory, candidate=True)


def main():
    mode, *args = sys.argv[1:]
    worktree = Path.cwd()
    live = None
    needs_gate = False
    for commit in dict.fromkeys(candidates(mode, args[0] if args else None)):
        graph = candidate_graph(commit)
        if not wired(graph):
            continue
        if not needs_gate:
            live = recipe_graph(worktree)
        if graph != live:
            raise ValueError("candidate Justfile recipe graph differs from the working tree; restore the candidate configuration before proceeding")
        needs_gate = True
    return 0 if needs_gate else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError, KeyError) as error:
        print(f"ai-review-ci hook: cannot verify candidate Justfile: {error}", file=sys.stderr)
        sys.exit(2)
