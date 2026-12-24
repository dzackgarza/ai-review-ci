#!/usr/bin/env python3
"""Fail when a sealed suite lost or changed a line between two revisions of its repository.

The seal has one `sha256sum` line for each sealed file; the expected results and the passing list
are tab-separated tables whose lines beginning with `#` are comments. A line of the base revision
must still be in the head revision, and every sealed file of the head must have its recorded hash.
Findings go to standard output with exit status 1; a revision that Git does not know, or a seal
line that is not in the form of `sha256sum`, is an error with exit status 2.
"""

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

DESCRIPTION = "Fail when a line of the seal, of the expected results or of the passing list was changed or removed, or a sealed file is missing or changed."


def git(directory: Path, *arguments: str, request: bytes | None = None) -> bytes:
    """The output of a Git command in the repository; a command that fails ends the program with status 2."""
    result = subprocess.run(["git", "-C", str(directory), *arguments], input=request, stdout=subprocess.PIPE, check=False)
    if result.returncode != 0:
        print(f"append-only: no comparison, because `git {' '.join(arguments)}` ended with status {result.returncode}", file=sys.stderr)
        sys.exit(2)
    return result.stdout


def lines(directory: Path, revision: str, path: str) -> list[str]:
    """The lines of a file at a revision; a file that the revision does not have has none."""
    if not git(directory, "ls-tree", revision, "--", path):
        return []
    return git(directory, "show", f"{revision}:{path}").decode().splitlines()


def seal(directory: Path, revision: str, path: str) -> dict[str, str]:
    """The hash of each sealed path, from lines `<hash>  <path>`."""
    hashes: dict[str, str] = {}
    for line in lines(directory, revision, path):
        digest, separator, name = line.partition("  ")
        if len(digest) != 64 or not separator or not name:
            print(f"append-only: no comparison, because {revision}:{path} has a line that is not in the form of sha256sum: {line}", file=sys.stderr)
            sys.exit(2)
        hashes[name] = digest
    return hashes


def rows(directory: Path, revision: str, path: str) -> list[str]:
    return [line for line in lines(directory, revision, path) if line and not line.startswith("#")]


def blobs(directory: Path, revision: str, paths: list[str]) -> dict[str, str | None]:
    """The SHA-256 of each path's file in the tree of a revision, None for a path that the tree lacks."""
    answer = git(directory, "cat-file", "--batch", request="".join(f"{revision}:{path}\n" for path in paths).encode())
    digests: dict[str, str | None] = {}
    position = 0
    for path in paths:
        end = answer.index(b"\n", position)
        header = answer[position:end].split()
        position = end + 1
        if header[-1] == b"missing":
            digests[path] = None
            continue
        size = int(header[2])
        digests[path] = hashlib.sha256(answer[position : position + size]).hexdigest()
        position += size + 1
    return digests


def findings(directory: Path, base: str, head: str, sealed: str, expected: str, green: str) -> tuple[list[str], str]:
    """The messages of the comparison, and the summary of the head's three files."""
    before, after = seal(directory, base, sealed), seal(directory, head, sealed)
    found = [f"sealed line changed: {path}" for path, digest in before.items() if path in after and after[path] != digest]
    found += [f"sealed line removed: {path}" for path in before if path not in after]
    present = blobs(directory, head, list(after))
    found += [f"sealed file missing: {path}" for path in after if present[path] is None]
    found += [f"sealed file changed: {path}" for path, digest in after.items() if present[path] not in (None, digest)]
    kept_expected, kept_green = set(rows(directory, head, expected)), set(rows(directory, head, green))
    found += [f"expected row removed: {row}" for row in rows(directory, base, expected) if row not in kept_expected]
    found += [f"green row removed: {row}" for row in rows(directory, base, green) if row not in kept_green]
    return found, f"append-only: {len(after)} sealed files, {len(kept_expected)} expected rows, {len(kept_green)} green rows"


def main() -> int:
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("base", help="the revision whose lines must all be kept")
    parser.add_argument("head", help="the revision that is examined")
    parser.add_argument("-C", dest="directory", type=Path, default=Path(), help="the repository; default: the current directory")
    parser.add_argument("--sealed", required=True, help="path of the seal, lines in the form of sha256sum")
    parser.add_argument("--expected", required=True, help="path of the table of expected results")
    parser.add_argument("--green", required=True, help="path of the list of passing tests")
    arguments = parser.parse_args()
    found, summary = findings(arguments.directory, arguments.base, arguments.head, arguments.sealed, arguments.expected, arguments.green)
    print("\n".join(found or [summary]))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
