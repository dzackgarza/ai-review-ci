import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

from pygments.lexers import get_lexer_by_name, get_lexer_for_filename, guess_lexer
from pygments.lexers.python import PythonLexer
from pygments.token import Comment
from pygments.util import ClassNotFound

SEMGREP_RULE_FIXTURES = Path("tests/fixtures/semgrep")
PEP723_BLOCK = re.compile(r"(?m)^# /// (?P<type>[a-zA-Z0-9-]+)$\s(?P<content>(^#(| .*)$\s)+)^# ///$")


def merge_heads() -> list[bytes]:
    merge_head = Path(subprocess.check_output(["git", "rev-parse", "--git-path", "MERGE_HEAD"]).decode().strip())
    return merge_head.read_bytes().split() if merge_head.exists() else []


def blob_in(commit: bytes, path: bytes) -> bytes | None:
    listed = subprocess.check_output(["git", "ls-tree", "-z", commit, "--", path]).split(b"\0")[0]
    return listed.split(b"\t")[0].split()[2] if listed else None


def script_metadata_span(source: str) -> range:
    blocks = [block for block in PEP723_BLOCK.finditer(source) if block.group("type") == "script"]
    return range(*blocks[0].span()) if len(blocks) == 1 else range(0)


def recipe_shebang(source: str, offset: int, value: str) -> bool:
    line_start = source.rfind("\n", 0, offset) + 1
    line = source[line_start:].split("\n", 1)[0]
    if not line[:1].isspace() or not line.lstrip().startswith("#!") or not value.lstrip().startswith("#!"):
        return False
    previous = source[:max(line_start - 1, 0)].rsplit("\n", 1)[-1]
    return bool(previous) and not previous[0].isspace() and not previous.startswith(("#", "[")) and ":" in previous and ":=" not in previous


def lfs_payload(path: Path, data: bytes) -> bytes:
    if not data.startswith(b"version https://git-lfs.github.com/spec/v1\n"):
        return data
    checked = subprocess.run(["git-lfs", "pointer", "--check", "--strict", "--stdin"], input=data, capture_output=True)
    if checked.returncode in {1, 2}:
        return data
    checked.check_returncode()
    pointer = dict(line.split(b" ", 1) for line in data.splitlines())
    oid = pointer[b"oid"].removeprefix(b"sha256:").decode("ascii")
    environment = subprocess.check_output(["git-lfs", "env"], text=True)
    media = next(line.removeprefix("LocalMediaDir=") for line in environment.splitlines() if line.startswith("LocalMediaDir="))
    payload = (Path(media) / oid[:2] / oid[2:4] / oid).read_bytes()
    if len(payload) != int(pointer[b"size"]) or hashlib.sha256(payload).hexdigest() != oid:
        raise ValueError("local object does not match the staged pointer")
    if any(key.startswith(b"ext-") for key in pointer):
        payload = subprocess.check_output(
            ["git", "-c", "lfs.fetchinclude=", "-c", "lfs.fetchexclude=", "-c", "lfs.skipdownloaderrors=false", "lfs", "smudge", "--", os.fspath(path)],
            input=data, stderr=subprocess.PIPE,
            env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "0", "GIT_LFS_SKIP_DOWNLOAD_ERRORS": "0"},
        )
        if payload == data:
            raise ValueError("Git LFS did not decode the staged payload")
    return payload


def main() -> int:
    records = subprocess.check_output(
        ["git", "diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "--diff-filter=AMT", "-z"]
    ).split(b"\0")
    heads = merge_heads()
    failed = False
    for header, raw_path in zip(records[::2], records[1::2]):
        _, mode, _, blob, _ = header.split()
        if not mode.startswith(b"100"):
            continue
        if any(blob_in(head, raw_path) == blob for head in heads):
            continue
        path = Path(os.fsdecode(raw_path))
        if path.parent == SEMGREP_RULE_FIXTURES or path.suffix.lower() in {".md", ".markdown"}:
            continue
        data = subprocess.check_output(["git", "cat-file", "blob", blob])
        try:
            data = lfs_payload(path, data)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"{path}: cannot inspect staged LFS payload: {error}", file=sys.stderr)
            failed = True
            continue
        if b"\0" in data:
            continue
        source = data.decode("utf-8", errors="surrogateescape")
        try:
            if path.suffix in {".sage", ".pyi"}:
                lexer = get_lexer_by_name("python")
            elif path.suffix in {".pyx", ".pxd", ".pxi"}:
                lexer = get_lexer_by_name("cython")
            elif path.suffix == ".M2":
                lexer = get_lexer_by_name("macaulay2")
            elif path.suffix == ".tikz":
                lexer = get_lexer_by_name("tex")
            elif path.suffix == ".lean":
                lexer = get_lexer_by_name("lean4")
            elif path.name.lower() == "justfile" or path.suffix == ".just":
                lexer = get_lexer_by_name("make")
            else:
                lexer = get_lexer_for_filename(path.name, source)
        except ClassNotFound:
            if not source.startswith("#!"):
                continue
            lexer = guess_lexer(source)
        is_justfile = path.name.lower() == "justfile" or path.suffix == ".just"
        script_metadata = script_metadata_span(source) if isinstance(lexer, PythonLexer) else range(0)
        for offset, token, value in lexer.get_tokens_unprocessed(source):
            if token not in Comment or token in Comment.Preproc or token in Comment.PreprocFile:
                continue
            if offset == 0 and value.startswith("#!"):
                continue
            if offset in script_metadata:
                continue
            if is_justfile and recipe_shebang(source, offset, value):
                continue
            if is_justfile and source[source.rfind("\n", 0, offset) + 1:].startswith("["):
                continue
            line = source.count("\n", 0, offset) + 1
            print(f"{path}:{line}: remove code comment", file=sys.stderr)
            failed = True
            break
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
