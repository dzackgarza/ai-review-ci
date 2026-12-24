import hashlib
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path

from packaging.licenses import InvalidLicenseExpression, canonicalize_license_expression
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pygments.lexer import ExtendedRegexLexer, LexerContext
from pygments.lexers import find_lexer_class_for_filename, get_lexer_by_name, get_lexer_for_filename, guess_lexer
from pygments.lexers.haskell import HaskellLexer
from pygments.lexers.lean import Lean4Lexer
from pygments.lexers.python import PythonLexer
from pygments.token import Comment, _TokenType
from pygments.util import ClassNotFound

SEMGREP_RULE_FIXTURES = Path("tests/fixtures/semgrep")
SPECKIT_1_4_4_ASSETS = {
    ".specify/scripts/bash/check-prerequisites.sh": "ac3d9bfd836c4e873bfb8fb5d898ba4c1d2f80d3488c2298148408a3830ac8d1",
    ".specify/scripts/bash/setup-tasks.sh": "cf6e99575a24b64ac01ffa3a50a40971ba95e3c1ec269b9a6dc3e35bbbb09191",
    ".specify/scripts/bash/common.sh": "821b60c2b6d60cfbb8acda35b5d7fdbfd692375e65164446e2f2de68020ce952",
    ".specify/scripts/bash/resolve-template.sh": "829e227096abc8bf0889889ec9f792f503ca5d395b7836a8a7eb739ee75214e7",
    ".specify/scripts/bash/setup-plan.sh": "d378ec66ba20d2da01c71dad8935062c1c27f0bba890be9a6d3dda52ea056a4e",
    ".specify/scripts/bash/create-new-feature.sh": "1e422acb000ab106b63ba1f9f9258bbcdc5b5c93f4e9f88588c0e671ad61b872",
    ".specify/scripts/bash/markdown_sections.py": "189e980b7c86f54c0886be57e3113cf47fc474467a08dff851144b5cc5e1fe39",
    ".specify/workflows/speckit/workflow.yml": "dc0409237d62f267b2d496022cbafadb1fcebe2c1335127fead51dbcd5acbd84",
}
INLINE_METADATA = re.compile(
    r"^# /// (?P<type>[a-zA-Z0-9-]+)\n(?P<content>(?:^#(?: .*)?\n)*)^# ///$",
    re.MULTILINE,
)


HASKELL_PRAGMAS = frozenset("""
    ANN CTYPE COMPLETE CORE DEPRECATED GENERATED INCOHERENT INLINE INLINABLE
    LANGUAGE LINE COLUMN MINIMAL NOINLINE NOUNPACK OPAQUE OPTIONS OPTIONS_GHC
    OPTIONS_HADDOCK OVERLAPPABLE OVERLAPPING OVERLAPS RULES SCC SOURCE SPECIALISE
    SPECIALISE_INLINE SPECIALIZE SPECIALIZE_INLINE UNPACK WARNING
""".split())
HASKELL_NULLARY_PRAGMAS = frozenset({
    "INCOHERENT", "NOUNPACK", "OVERLAPPABLE", "OVERLAPPING", "OVERLAPS", "SOURCE", "UNPACK",
})
HASKELL_MODULE_NOTICE = re.compile(
    r"\{-\s*\|[ \t]*\n"
    r"[ \t]*Module[ \t]*:[ \t]*(?P<module>[A-Z][\w.']*)[ \t]*\n"
    r"[ \t]*Copyright[ \t]*:[ \t]*(?:Copyright[ \t]+\(C\)|©)[ \t]*"
    r"\d{4}(?:-\d{4})?[ \t]+\S[^\n]*\n"
    r"[ \t]*License[ \t]*:[ \t]*(?P<license>[^\n]+)\n"
    r"(?:(?!\{-|-\})[\s\S])*-\}"
)


PYTHON_GPL_NOTICE = (
    "# ****************************************************************************\n"
    "# This program is free software: you can redistribute it and/or modify\n"
    "# it under the terms of the GNU General Public License as published by\n"
    "# the Free Software Foundation, either version 2 of the License, or\n"
    "# (at your option) any later version.\n"
    "#                  https://www.gnu.org/licenses/\n"
    "# ****************************************************************************\n"
)


LEAN_APACHE_NOTICE = re.compile(
    r"\A/-\n"
    r"Copyright \(c\) \d{4} [^/\n]+\. All rights reserved\.\n"
    r"Released under Apache 2\.0 license as described in the file LICENSE\.\n"
    r"-/(?=\n|$)"
)


TYPESCRIPT_CVM_NOTICE = re.compile(
    r"\A/\*\*\n"
    r" \* @ignore\n"
    r" \* BEGIN HEADER\n"
    r" \*\n"
    r" \* Contains: [^\n]+\n"
    r" \* CVM-Role: [^\n]+\n"
    r" \* Maintainer: [^\n]+\n"
    r" \* License: GNU GPL v3\n"
    r" \*\n"
    r" \* Description: [^\n]+\n"
    r"(?: \* {13,}[^\n]+\n)*"
    r" \*\n"
    r" \* END HEADER\n"
    r" \*/(?=\n|$)"
)


def typescript_cvm_notice(source: str) -> range:
    """Locate a complete leading CVM GPL license notice."""
    notice = TYPESCRIPT_CVM_NOTICE.match(source)
    return range(*notice.span()) if notice else range(0)


def lean_apache_notice(source: str) -> range:
    """Locate the complete leading Lean Apache license notice."""
    notice = LEAN_APACHE_NOTICE.match(source)
    return range(*notice.span()) if notice else range(0)


class LeanContextLexer(Lean4Lexer, ExtendedRegexLexer):
    """Expose the inherited Lean lexer's state stack."""


def lean_tokens(source: str) -> Iterator[tuple[int, _TokenType, str]]:
    """Omit only complete module documentation using the lexer's comment state."""
    context = LexerContext(source, 0)
    module_doc = None
    for offset, token, value in LeanContextLexer().get_tokens_unprocessed(context=context):
        if module_doc is not None and context.stack[-1] != "comment":
            module_doc = None
        if module_doc is None and token == Comment and value == "/-" and source.startswith("/-!", offset):
            module_doc = offset
        if module_doc is None:
            yield offset, token, value
    if module_doc is not None and context.stack[-1] == "comment":
        yield module_doc, Comment, source[module_doc:]


def python_gpl_notice(source: str) -> range:
    """Recognize the complete Sage GPL notice as Python comment tokens."""
    matches = list(re.finditer(r"^" + re.escape(PYTHON_GPL_NOTICE), source, re.MULTILINE))
    if len(matches) != 1:
        return range(0)
    notice = matches[0]
    comments = {
        offset: value
        for offset, token, value in PythonLexer().get_tokens_unprocessed(source)
        if token in Comment.Single and notice.start() <= offset < notice.end()
    }
    offset = notice.start()
    for line in PYTHON_GPL_NOTICE.splitlines(keepends=True):
        if comments.get(offset) != line.rstrip("\n"):
            return range(0)
        offset += len(line)
    return range(*notice.span())


def haskell_pragma_end(source: str, offset: int) -> int:
    """Recognize a complete GHC pragma at a lexer-confirmed comment opener."""
    if not source.startswith("{-#", offset):
        return offset
    end = source.find("-}", offset + 3)
    if end < 0 or source[end - 1] != "#" or "{-" in source[offset + 3:end]:
        return offset
    parts = source[offset + 3:end - 1].strip().split(maxsplit=1)
    if not parts or parts[0].upper() not in HASKELL_PRAGMAS:
        return offset
    name = parts[0].upper()
    body = parts[1] if len(parts) == 2 else ""
    if name in HASKELL_NULLARY_PRAGMAS:
        valid = not body
    elif name == "LANGUAGE":
        valid = bool(re.fullmatch(r"[A-Z][A-Za-z0-9_]*(?:\s*,\s*[A-Z][A-Za-z0-9_]*)*", body))
    elif name in {"OPTIONS", "OPTIONS_GHC", "OPTIONS_HADDOCK"}:
        valid = body.startswith("-")
    else:
        valid = bool(body)
    return end + 2 if valid else offset


def haskell_module_notice(source: str) -> range:
    """Locate a leading structured Haddock copyright and license notice."""
    start = len(source) - len(source.lstrip())
    while (end := haskell_pragma_end(source, start)) > start:
        start = end + len(source[end:]) - len(source[end:].lstrip())
    notice = HASKELL_MODULE_NOTICE.match(source, start)
    if not notice:
        return range(0)
    license_expression = notice["license"].strip()
    if license_expression == "GNU GPL, version 2 or above":
        license_expression = "GPL-2.0-or-later"
    try:
        canonicalize_license_expression(license_expression)
    except InvalidLicenseExpression:
        return range(0)
    if not re.match(r"\s*module\s+" + re.escape(notice["module"]) + r"(?=[\s(])", source[notice.end():]):
        return range(0)
    return range(*notice.span())


def unchanged_legal_notice(
    source: str, old_mode: bytes, old_blob: bytes, find_notice: Callable[[str], range],
) -> range:
    """Keep only an already tracked, unchanged legal header, not arbitrary inherited prose."""
    notice = find_notice(source)
    if not notice or not old_mode.startswith(b":100") or not old_blob.strip(b"0"):
        return range(0)
    old_source = subprocess.check_output(["git", "cat-file", "blob", old_blob]).decode(
        "utf-8", errors="surrogateescape"
    ).replace("\r\n", "\n")
    previous = find_notice(old_source)
    if previous and source[notice.start:notice.stop] == old_source[previous.start:previous.stop]:
        return notice
    return range(0)


def script_metadata_range(source: str) -> range:
    """Find the PEP 723 script block using the PyPA inline metadata grammar.

    The staged comment check recognizes structured TOML, not the runner's
    dependency resolution or tool-specific configuration semantics.
    """
    matches = [
        match for match in INLINE_METADATA.finditer(source)
        if match.group("type") == "script"
    ]
    if len(matches) != 1:
        return range(0)
    match = matches[0]
    content = match.group("content")
    if re.search(r"^# /// [a-zA-Z0-9-]+$", content, re.MULTILINE):
        return range(0)
    raw = "".join(
        line[2:] if line.startswith("# ") else line[1:]
        for line in content.splitlines(keepends=True)
    )
    try:
        metadata = tomllib.loads(raw)
    except tomllib.TOMLDecodeError:
        return range(0)
    dependencies = metadata.get("dependencies", [])
    if not isinstance(dependencies, list) or not all(isinstance(item, str) for item in dependencies):
        return range(0)
    if not isinstance(metadata.get("requires-python", ""), str) or not isinstance(metadata.get("tool", {}), dict):
        return range(0)
    try:
        for dependency in dependencies:
            Requirement(dependency)
        SpecifierSet(metadata.get("requires-python", ""))
    except (InvalidRequirement, InvalidSpecifier):
        return range(0)
    return range(*match.span())


def merge_heads() -> list[bytes]:
    merge_head = Path(subprocess.check_output(["git", "rev-parse", "--git-path", "MERGE_HEAD"]).decode().strip())
    return merge_head.read_bytes().split() if merge_head.exists() else []


def blob_in(commit: bytes, path: bytes) -> bytes | None:
    listed = subprocess.check_output(["git", "ls-tree", "-z", commit, "--", path]).split(b"\0")[0]
    return listed.split(b"\t")[0].split()[2] if listed else None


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


CYTHON_BUILD_SETTINGS = frozenset({
    "name", "sources", "define_macros", "undef_macros", "libraries",
    "library_dirs", "runtime_library_dirs", "include_dirs", "extra_objects",
    "extra_compile_args", "extra_link_args", "export_symbols", "depends",
    "language", "np_pythran",
})


def cython_build_directive(source: str, offset: int, value: str) -> bool:
    """Recognize Cython's leading distutils assignment syntax, not prose.

    Cython.Build.Dependencies.DistutilsInfo reads only the initial blank/comment
    lines and applies keys from distutils_settings. Values may contain build-time
    aliases, which are resolved by cythonize, not by the comment checker.
    The np_pythran setting is parsed as a truth value by Cython itself.
    """
    match = re.fullmatch(r"#[ \t]*distutils:[ \t]*(\w+)[ \t]*=[ \t]*(\S[^\r\n]*)", value.rstrip("\r\n"))
    return (
        match is not None
        and match[1] in CYTHON_BUILD_SETTINGS
        and (match[1] != "np_pythran" or match[2].strip().lower() in {
            "y", "yes", "t", "true", "on", "1", "n", "no", "f", "false", "off", "0",
        })
        and all(not line.strip() or line.lstrip().startswith("#") for line in source[:offset].splitlines())
    )


def comment_rule(path: Path) -> tuple[bool, bool, str, type | None]:
    """The parts of a path that select which of its comments the check refuses."""
    exempt = path.parent == SEMGREP_RULE_FIXTURES or path.as_posix() in SPECKIT_1_4_4_ASSETS
    return exempt, path.name.lower() == "justfile", path.suffix, find_lexer_class_for_filename(path.name)


def only_moved() -> set[bytes]:
    """Staged paths whose exact content moved from a removed path that has the same comment rule."""
    records = subprocess.check_output(
        ["git", "diff", "--cached", "--name-status", "--find-renames=100%", "--diff-filter=R", "-z"]
    ).split(b"\0")
    return {
        new
        for old, new in zip(records[1::3], records[2::3])
        if comment_rule(Path(os.fsdecode(old))) == comment_rule(Path(os.fsdecode(new)))
    }


def main() -> int:
    records = subprocess.check_output(
        ["git", "diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "--diff-filter=AMT", "-z"]
    ).split(b"\0")
    heads = merge_heads()
    moved = only_moved()
    failed = False
    for header, raw_path in zip(records[::2], records[1::2]):
        old_mode, mode, old_blob, blob, _ = header.split()
        if not mode.startswith(b"100"):
            continue
        if raw_path in moved or any(blob_in(head, raw_path) == blob for head in heads):
            continue
        path = Path(os.fsdecode(raw_path))
        if path.parent == SEMGREP_RULE_FIXTURES or path.suffix.lower() in {".md", ".markdown", ".bib"}:
            continue
        data = subprocess.check_output(["git", "cat-file", "blob", blob])
        try:
            data = lfs_payload(path, data)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"{path}: cannot inspect staged LFS payload: {error}", file=sys.stderr)
            failed = True
            continue
        if SPECKIT_1_4_4_ASSETS.get(path.as_posix()) == hashlib.sha256(data).hexdigest():
            print(f"Verified unchanged upstream Specify 1.4.4 asset: {path}")
            continue
        if b"\0" in data:
            continue
        source = data.decode("utf-8", errors="surrogateescape").replace("\r\n", "\n")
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
        metadata = (
            script_metadata_range(source)
            if isinstance(lexer, PythonLexer) and path.suffix not in {".sage", ".pyi"}
            else range(0)
        )
        is_haskell = isinstance(lexer, HaskellLexer)
        is_python_source = isinstance(lexer, PythonLexer) and path.suffix == ".py"
        is_lean = path.suffix == ".lean"
        is_typescript = path.suffix == ".ts"
        legal_notice = range(0)
        if is_haskell:
            legal_notice = unchanged_legal_notice(source, old_mode, old_blob, haskell_module_notice)
        elif is_python_source:
            legal_notice = unchanged_legal_notice(source, old_mode, old_blob, python_gpl_notice)
        elif is_lean:
            legal_notice = unchanged_legal_notice(source, old_mode, old_blob, lean_apache_notice)
        elif is_typescript:
            legal_notice = unchanged_legal_notice(source, old_mode, old_blob, typescript_cvm_notice)
        haskell_exempt_until = 0
        metadata_started = False
        tokens = lean_tokens(source) if is_lean else lexer.get_tokens_unprocessed(source)
        for offset, token, value in tokens:
            if token not in Comment or token in Comment.Preproc or token in Comment.PreprocFile:
                continue
            if is_haskell and token in Comment.Multiline:
                if offset == legal_notice.start and value == "{-" and legal_notice:
                    haskell_exempt_until = legal_notice.stop
                elif value == "{-" and offset >= haskell_exempt_until:
                    haskell_exempt_until = haskell_pragma_end(source, offset)
                if offset < haskell_exempt_until and offset + len(value) <= haskell_exempt_until:
                    continue
            if is_typescript and legal_notice and token in Comment.Multiline and offset == legal_notice.start and offset + len(value) == legal_notice.stop:
                continue
            if (is_python_source or is_lean) and offset in legal_notice and offset + len(value) <= legal_notice.stop:
                continue
            if offset == metadata.start:
                metadata_started = True
            if metadata_started and offset in metadata:
                continue
            if offset == 0 and value.startswith("#!"):
                continue
            if path.suffix in {".pyx", ".pxd"} and cython_build_directive(source, offset, value):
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
