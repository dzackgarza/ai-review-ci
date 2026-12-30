import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_hooks import write_open_run


@pytest.mark.parametrize(("filename", "code", "comment"), [
    ("a.py", 's = "#"', "# note"),
    ("a.sage", 's = "#"', "# note"),
    ("a.pyx", "cdef int x", "# note"),
    ("a.lean", 'def s := "/-"', "/- outer /- inner -/ end -/"),
    ("a.M2", 's = "--"', "-- note"),
    ("a.jl", 's = "#="', "#= note =#"),
    ("a.rs", 'const S: &str = "//";', "/* note */"),
    ("a.cpp", '#include <cstdio>', "// note"),
    ("a.ts", 'const s = "//";', "/* note */"),
    ("a.tsx", 'const e = <div>text</div>;', "// note"),
    ("a.js", 'const s = "/*";', "// note"),
    ("a.sh", 'echo "#"', "# note"),
    ("a.lua", 's = "--"', "--[[note]]"),
    ("a.tex", r"10\%", "% note"),
    ("a.tikz", r"\draw (0,0) -- (1,1);", "% note"),
    ("a.g", 's := "#";', "# note"),
    ("a.css", 'p { color: #fff; }', "/* note */"),
    ("a.toml", 's = "#"', "# note"),
    ("a.yaml", 's: "#"', "# note"),
])
def test_staged_language_comments(tmp_path: Path, filename: str, code: str, comment: str) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    path = tmp_path / filename
    for source, expected in [(code, 0), (code + "\n" + comment, 1)]:
        path.write_text(source + "\n")
        subprocess.run(["git", "add", "-f", "--", filename], cwd=tmp_path, check=True)
        result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == expected, result.stderr
        if expected:
            assert f"{filename}:2: remove code comment" in result.stderr


def test_merge_does_not_reject_files_taken_unchanged_from_the_merged_branch(tmp_path: Path) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    (tmp_path / "base.txt").write_text("base\n")
    git("add", "base.txt")
    git("commit", "-q", "-m", "base")
    git("checkout", "-q", "-b", "other")
    (tmp_path / "taken.py").write_text("x = 1\n# upstream note\n")
    git("add", "taken.py")
    git("commit", "-q", "-m", "other")
    git("checkout", "-q", "main")
    (tmp_path / "local.txt").write_text("local\n")
    git("add", "local.txt")
    git("commit", "-q", "-m", "local")
    git("merge", "-q", "--no-commit", "--no-ff", "other")
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

    (tmp_path / "resolved.py").write_text("y = 2\n# merge note\n")
    git("add", "resolved.py")
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert "resolved.py:2: remove code comment" in result.stderr
    assert "taken.py" not in result.stderr


@pytest.mark.parametrize(("moves", "added", "removed", "refused"), [
    ({"a.lean": "archives/b.lean", "lakefile.toml": "archives/lakefile.toml"}, "", True, []),
    ({"a.lean": "archives/b.lean"}, "-- new\n", True, ["archives/b.lean:2"]),
    ({"a.lean": "archives/b.lean"}, "", False, ["archives/b.lean:2"]),
    ({"notes.md": "archives/notes.lean"}, "", True, ["archives/notes.lean:2"]),
    ({"settings.txt": "CMakeLists.txt"}, "", True, ["CMakeLists.txt:2"]),
    ({"tests/fixtures/semgrep/rule.py": "src/rule.py"}, "", True, ["src/rule.py:2"]),
])
def test_only_an_exact_move_keeps_its_comments(
    tmp_path: Path, moves: dict[str, str], added: str, removed: bool, refused: list[str],
) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    for name, source in {
        "a.lean": "def a := 1\n-- old\n",
        "lakefile.toml": 'name = "a"\n# old\n',
        "notes.md": "def n := 1\n-- old\n",
        "settings.txt": "set(a 1)\n# old\n",
        "tests/fixtures/semgrep/rule.py": "x = 1\n# ruleid: x\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(source)
    git("add", ".")
    git("commit", "-q", "-m", "base")
    for old, new in moves.items():
        source = (tmp_path / old).read_text()
        (tmp_path / new).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / new).write_text(source + added)
        if removed:
            (tmp_path / old).unlink()
    git("add", "-A")
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == bool(refused), result.stderr
    assert [line.partition(": remove code comment")[0] for line in result.stderr.splitlines() if ": remove code comment" in line] == refused


def test_justfile_shebang_recipe_is_not_a_comment(tmp_path: Path) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    path = tmp_path / "justfile"
    recipe = 'build:\n    #!/usr/bin/env bash\n    set -euo pipefail\n    echo "#"\n'
    for source, expected in [(recipe, 0), (recipe + "    # note\n", 1)]:
        path.write_text(source)
        subprocess.run(["git", "add", "-f", "--", "justfile"], cwd=tmp_path, check=True)
        result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == expected, result.stderr
        if expected:
            assert "justfile:5: remove code comment" in result.stderr


def test_pep723_inline_script_metadata_is_not_a_comment(tmp_path: Path) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    path = tmp_path / "docs_query.py"
    script = (
        "#!/usr/bin/env -S uv run --script\n"
        "# /// script\n"
        '# requires-python = ">=3.12"\n'
        '# dependencies = ["networkx>=3.4"]\n'
        "# ///\n"
        "import networkx\n"
        "graph = networkx.DiGraph()\n"
    )
    for source, expected in [(script, 0), (script + "# note\n", 1)]:
        path.write_text(source)
        subprocess.run(["git", "add", "-f", "--", "docs_query.py"], cwd=tmp_path, check=True)
        result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == expected, result.stderr
        if expected:
            assert "docs_query.py:8: remove code comment" in result.stderr


def test_semgrep_rule_fixture_annotations_are_not_code_comments(tmp_path: Path) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    source = "# ruleid: py-no-type-ignore\nx: int = f()  # type: ignore\n"
    for relative, expected in [("tests/fixtures/semgrep/a.py", 0), ("tests/fixtures/other/a.py", 1)]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True)
        path.write_text(source)
        subprocess.run(["git", "add", "-f", "--", relative], cwd=tmp_path, check=True)
        result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == expected, result.stderr


def test_justfile_doc_attribute_with_hash_after_colon_is_not_a_comment(tmp_path: Path) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "justfile").write_text('[doc("Build the project: see issue #1.")]\nbuild:\n    echo build\n')
    subprocess.run(["git", "add", "-f", "--", "justfile"], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_markdown_fenced_code_is_not_source(tmp_path: Path) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "conversation.md").write_text("## assistant\n\n```python\nx = 1\n# recorded note\n```\n")
    subprocess.run(["git", "add", "-f", "--", "conversation.md"], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("suffix", [".bib", ".BIB"])
def test_bibliography_export_is_data_not_source(tmp_path: Path, suffix: str) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    bibliography = tmp_path / "bib" / f"references{suffix}"
    bibliography.parent.mkdir()
    bibliography.write_text(
        "% Better BibTeX export\n"
        "% Quality report for example:\n"
        "% ? Title capitalization\n"
        "@article{example,\n  title = {An example},\n  year = {2026}\n}\n"
    )
    subprocess.run(["git", "add", "--", bibliography.relative_to(tmp_path)], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

    (tmp_path / "article.tex").write_text("% ordinary source comment\n")
    subprocess.run(["git", "add", "--", "article.tex"], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1, result.stderr
    assert "article.tex:1: remove code comment" in result.stderr
    assert bibliography.name not in result.stderr


@pytest.fixture
def lfs_staged_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "lfs", "install", "--local", "--skip-repo"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "lfs", "track", "*.jsonl", "*.py", "*.lean"], cwd=tmp_path, check=True, capture_output=True)
    return tmp_path


def stage_lfs_source(repo: Path, filename: str, source: str) -> bytes:
    path = repo / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    subprocess.run(["git", "add", "-f", "--", ".gitattributes", filename], cwd=repo, check=True)
    pointer = subprocess.check_output(["git", "show", f":{filename}"], cwd=repo)
    subprocess.run(["git", "lfs", "pointer", "--check", "--strict", "--stdin"], cwd=repo, input=pointer, check=True)
    return pointer


@pytest.mark.parametrize(("filename", "code", "comment"), [
    ("timing/computations.jsonl", '{"source":"https://example.invalid/source"}\n', "// note\n"),
    ("module.py", 'value = "#"\n', "# note\n"),
    ("module.lean", 'def value := "/-"\n', "/- note -/\n"),
])
def test_lfs_comments_use_the_staged_payload(lfs_staged_repo: Path, filename: str, code: str, comment: str) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    for staged, unstaged, expected in [(code, code + comment, 0), (code + comment, code, 1)]:
        stage_lfs_source(lfs_staged_repo, filename, staged)
        (lfs_staged_repo / filename).write_text(unstaged)
        result = subprocess.run([sys.executable, checker], cwd=lfs_staged_repo, capture_output=True, text=True)
        assert result.returncode == expected, result.stderr
        if expected:
            assert f"{filename}:2: remove code comment" in result.stderr


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_lfs_comments_require_the_exact_local_payload(lfs_staged_repo: Path, damage: str) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    storage = lfs_staged_repo / "custom-lfs-storage"
    subprocess.run(["git", "config", "lfs.storage", str(storage)], cwd=lfs_staged_repo, check=True)
    pointer = stage_lfs_source(lfs_staged_repo, "module.py", "value = 1\n# note\n")
    oid = dict(line.split(b" ", 1) for line in pointer.splitlines())[b"oid"].removeprefix(b"sha256:").decode()
    payload = storage / "objects" / oid[:2] / oid[2:4] / oid
    if damage == "missing":
        payload.unlink()
    else:
        payload.write_bytes(payload.read_bytes().replace(b"#", b" "))
    (lfs_staged_repo / "module.py").write_text("value = 1\n")
    result = subprocess.run([sys.executable, checker], cwd=lfs_staged_repo, capture_output=True, text=True)
    assert result.returncode == 1
    assert "module.py: cannot inspect staged LFS payload" in result.stderr


def test_lfs_comments_inspect_the_extension_decoded_source(lfs_staged_repo: Path) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    for key, value in [("clean", "base64"), ("smudge", "base64 --decode"), ("priority", "0")]:
        subprocess.run(["git", "config", f"lfs.extension.base64.{key}", value], cwd=lfs_staged_repo, check=True)
    pointer = stage_lfs_source(lfs_staged_repo, "module.py", "value = 1\n# note\n")
    assert b"ext-0-base64 " in pointer
    (lfs_staged_repo / "module.py").write_text("value = 1\n")
    result = subprocess.run([sys.executable, checker], cwd=lfs_staged_repo, capture_output=True, text=True)
    assert result.returncode == 1
    assert "module.py:2: remove code comment" in result.stderr


def test_pointer_shaped_source_is_not_exempt_from_comments(lfs_staged_repo: Path) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    pointer = stage_lfs_source(lfs_staged_repo, "module.py", "value = 1\n")
    (lfs_staged_repo / ".gitattributes").write_text("")
    (lfs_staged_repo / "module.py").write_bytes(pointer + b"# note\n")
    subprocess.run(["git", "add", "-f", "--", ".gitattributes", "module.py"], cwd=lfs_staged_repo, check=True)
    result = subprocess.run([sys.executable, checker], cwd=lfs_staged_repo, capture_output=True, text=True)
    assert result.returncode == 1
    assert "module.py:4: remove code comment" in result.stderr
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_script_metadata_passes_pre_commit_but_staged_explanatory_comment_fails(
    tmp_path: Path, newline: str
) -> None:
    root = Path(__file__).resolve().parents[1]
    hook = root / "repo-hooks/pre-commit"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=tmp_path, check=True)
    write_open_run(tmp_path)
    (tmp_path / "justfile").write_text(
        f'test-commit:\n    @just -f "{root / "justfiles/python.just"}" -d . test-commit\n'
    )
    script = tmp_path / "query.py"
    source = newline.join([
        "#!/usr/bin/env -S uv run --script",
        "# /// script",
        '# requires-python = ">=3.12"',
        "# dependencies = [",
        '#   "torch",',
        "# ]",
        "#",
        "# [tool.uv.sources]",
        '# torch = { index = "pytorch-cpu" }',
        "# [[tool.uv.index]]",
        '# name = "pytorch-cpu"',
        '# url = "https://download.pytorch.org/whl/cpu"',
        "# explicit = true",
        "# ///",
        "print(42)",
        "",
    ])
    script.write_bytes(source.encode())
    script.chmod(0o755)
    subprocess.run(["git", "add", "--", script.name], cwd=tmp_path, check=True)

    script.write_bytes((source + "# explanation" + newline).encode())
    accepted = subprocess.run([hook], cwd=tmp_path, capture_output=True, text=True)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr

    subprocess.run(["git", "add", "--", script.name], cwd=tmp_path, check=True)
    rejected = subprocess.run([hook], cwd=tmp_path, capture_output=True, text=True)
    assert rejected.returncode == 1, rejected.stdout + rejected.stderr
    assert f"{script.name}:16: remove code comment" in rejected.stderr


@pytest.mark.parametrize(("filename", "source", "line"), [
    ("a.py", '# /// script\n# dependencies = []\nprint(42)\n', 1),
    ("a.py", '# /// script\n# not TOML\n# ///\nprint(42)\n', 1),
    ("a.py", '# /// script\n# dependencies = 42\n# ///\nprint(42)\n', 1),
    ("a.py", '# /// script\n# dependencies = ["not a dependency?"]\n# ///\nprint(42)\n', 1),
    ("a.py", '# /// script\n# requires-python = "not a version specifier"\n# ///\nprint(42)\n', 1),
    ("a.py", '# /// script\n# dependencies = [""]\n# ///\nprint(42)\n', 1),
    ("a.py", '# /// script\n# dependencies = ["numpy; invalid_marker == \'x\'"]\n# ///\nprint(42)\n', 1),
    ("a.py", '# /// custom\n# dependencies = []\n# ///\nprint(42)\n', 1),
    ("a.py", '# /// script\n# dependencies = []\n# ///\n# ordinary comment\nprint(42)\n', 4),
    ("a.py", '# /// script\n# dependencies = []\n# ///\n\n# /// script\n# dependencies = []\n# ///\nprint(42)\n', 1),
    ("a.py", '# /// script\n#dependencies = []\n# ///\nprint(42)\n', 1),
    ("a.py", 'if True:\n    # /// script\n    # dependencies = []\n    # ///\n    print(42)\n', 2),
    ("a.py", 'text = """\n# /// script\n# ///\n"""\n# ordinary comment\n', 5),
    ("a.py", "text = \"\"\"\n# /// script\n# [tool]\n# text = '''\n# \"\"\"\n# ordinary comment\n# '''\n# ///\n", 6),
    ("a.sh", '# /// script\n# dependencies = []\n# ///\necho 42\n', 1),
    ("a.sage", '# /// script\n# dependencies = []\n# ///\nprint(42)\n', 1),
])
def test_metadata_like_comments_are_not_exempt(
    tmp_path: Path, filename: str, source: str, line: int
) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / filename).write_text(source)
    subprocess.run(["git", "add", "--", filename], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"{filename}:{line}: remove code comment" in result.stderr


@pytest.mark.parametrize(("source", "expected", "line"), [
    ("{-# LANGUAGE ScopedTypeVariables, CPP #-}\n{-# OPTIONS_GHC -Wall #-}\nmodule A where\n{-# INLINE x #-}\nx = 1\n", 0, 0),
    ("{-# LANGUAGE\n  ScopedTypeVariables, CPP\n#-}\nmodule A where\nx = 1\n", 0, 0),
    ("{-# LANGUAGE CPP #-}{- ordinary -}\nmodule A where\n", 1, 1),
    ("{-# LANGUAGE CPP #-}\n-- ordinary\nmodule A where\n", 1, 2),
    ("{- ordinary {-# LANGUAGE CPP #-} -}\nmodule A where\n", 1, 1),
    ("{-# ordinary explanation #-}\nmodule A where\n", 1, 1),
    ("{-# LANGUAGE not a pragma #-}\nmodule A where\n", 1, 1),
    ("{-# LANGUAGE CPP -}\nmodule A where\n", 1, 1),
    ("module A where\nx = \"{-# LANGUAGE CPP #-}\"\n-- ordinary\n", 1, 3),
])
def test_haskell_compiler_pragmas(tmp_path: Path, source: str, expected: int, line: int) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "A.hs").write_text(source)
    subprocess.run(["git", "add", "A.hs"], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == expected, result.stderr
    if expected:
        assert f"A.hs:{line}: remove code comment" in result.stderr


@pytest.mark.parametrize(("module", "copyright", "description"), [
    ("Text.Pandoc.Readers.Markdown", "Copyright (C) 2006-2024 John MacFarlane", "Conversion of markdown-formatted plain text to 'Pandoc' document."),
    ("Tests.Readers.Markdown", "© 2006-2024 John MacFarlane", "Tests for the Markdown reader."),
])
def test_haskell_upstream_legal_header_and_ordinary_commit(
    tmp_path: Path, module: str, copyright: str, description: str,
) -> None:
    root = Path(__file__).resolve().parents[1]
    checker = root / "scripts/check_staged_comments.py"

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.org", *args], cwd=tmp_path, capture_output=True, text=True)

    assert git("init", "-q").returncode == 0
    assert git("config", "core.hooksPath", "/dev/null").returncode == 0
    source = (
        "{-# LANGUAGE ScopedTypeVariables #-}\n"
        "{- |\n"
        f"   Module      : {module}\n"
        f"   Copyright   : {copyright}\n"
        "   License     : GNU GPL, version 2 or above\n\n"
        "   Maintainer  : John MacFarlane <jgm@berkeley.edu>\n"
        "   Stability   : alpha\n"
        "   Portability : portable\n\n"
        f"{description}\n-}}\n"
        f"module {module} where\nx = 1\n"
    )
    path = tmp_path / "Markdown.hs"
    path.write_text(source)
    legacy = tmp_path / "Legacy.hs"
    legacy.write_text(source + "-- inherited ordinary comment\n")
    assert git("add", "Markdown.hs", "Legacy.hs").returncode == 0
    base = git("commit", "-qm", "upstream fixture")
    assert base.returncode == 0, base.stderr
    (tmp_path / "justfile").write_text(f'test-commit:\n    @just -f "{root / "justfiles/python.just"}" -d . test-commit\n')
    assert git("config", "core.hooksPath", str(root / "repo-hooks")).returncode == 0
    write_open_run(tmp_path)
    repaired = source.replace("x = 1", "x = 2")
    path.write_text(repaired)
    assert git("add", "Markdown.hs").returncode == 0
    path.write_text(repaired + "-- unstaged ordinary comment\n")
    checked = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert checked.returncode == 0, checked.stderr
    accepted = git("commit", "-qm", "repair code without changing header")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert git("show", "HEAD:Markdown.hs").stdout == repaired
    assert git("add", "Markdown.hs").returncode == 0
    rejected = git("commit", "-qm", "add ordinary comment")
    assert rejected.returncode != 0
    assert f"Markdown.hs:{len(repaired.splitlines()) + 1}: remove code comment" in rejected.stderr
    path.write_text(repaired.replace(description, description + "\nordinary explanatory prose"))
    assert git("add", "Markdown.hs").returncode == 0
    changed_header = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert changed_header.returncode == 1
    assert "Markdown.hs:2: remove code comment" in changed_header.stderr

    path.write_text(repaired)
    legacy.write_text(repaired + "-- inherited ordinary comment\n")
    assert git("add", "Markdown.hs", "Legacy.hs").returncode == 0
    inherited = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert inherited.returncode == 1
    assert f"Legacy.hs:{len(repaired.splitlines()) + 1}: remove code comment" in inherited.stderr
    assert git("restore", "--staged", "--", "Legacy.hs").returncode == 0
    (tmp_path / "New.hs").write_text(repaired)
    assert git("add", "New.hs").returncode == 0
    new_header = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert new_header.returncode == 1
    assert "New.hs:2: remove code comment" in new_header.stderr


def test_python_unchanged_gpl_notice_and_ordinary_commit(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    checker = root / "scripts/check_staged_comments.py"

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.org", *args], cwd=tmp_path, capture_output=True, text=True)

    assert git("init", "-q").returncode == 0
    assert git("config", "core.hooksPath", "/dev/null").returncode == 0
    notice = (
        "# ****************************************************************************\n"
        "# This program is free software: you can redistribute it and/or modify\n"
        "# it under the terms of the GNU General Public License as published by\n"
        "# the Free Software Foundation, either version 2 of the License, or\n"
        "# (at your option) any later version.\n"
        "#                  https://www.gnu.org/licenses/\n"
        "# ****************************************************************************\n"
    )
    source = '"""Matrix Spaces."""\n\nimport operator\n\n' + notice + "x = 1\n"
    path = tmp_path / "matrix_space.py"
    legacy = tmp_path / "legacy.py"
    path.write_text(source)
    legacy.write_text(source + "# inherited ordinary note\n")
    string_legacy = tmp_path / "string_legacy.py"
    string_legacy.write_text(source.replace(notice, '"""\n' + notice + '"""\n'))
    assert git("add", "matrix_space.py", "legacy.py", "string_legacy.py").returncode == 0
    base = git("commit", "-qm", "upstream fixture")
    assert base.returncode == 0, base.stderr
    (tmp_path / "justfile").write_text(f'test-commit:\n    @just -f "{root / "justfiles/python.just"}" -d . test-commit\n')
    assert git("config", "core.hooksPath", str(root / "repo-hooks")).returncode == 0
    write_open_run(tmp_path)

    repaired = source.replace("x = 1", "x = 2")
    path.write_text(repaired)
    assert git("add", "matrix_space.py").returncode == 0
    path.write_text(repaired + "# unstaged note\n")
    checked = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert checked.returncode == 0, checked.stderr
    accepted = git("commit", "-qm", "repair code without changing license")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert git("show", "HEAD:matrix_space.py").stdout == repaired
    assert git("add", "matrix_space.py").returncode == 0
    rejected = git("commit", "-qm", "add ordinary comment")
    assert rejected.returncode != 0
    assert f"matrix_space.py:{len(repaired.splitlines()) + 1}: remove code comment" in rejected.stderr

    path.write_text(repaired.replace("# (at your option) any later version.", "# (at your option) any later version.\n# ordinary explanation"))
    assert git("add", "matrix_space.py").returncode == 0
    changed = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert changed.returncode == 1
    assert "matrix_space.py:5: remove code comment" in changed.stderr

    path.write_text(repaired)
    legacy.write_text(repaired + "# inherited ordinary note\n")
    assert git("add", "matrix_space.py", "legacy.py").returncode == 0
    inherited = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert inherited.returncode == 1
    assert f"legacy.py:{len(repaired.splitlines()) + 1}: remove code comment" in inherited.stderr
    assert git("restore", "--staged", "--", "legacy.py").returncode == 0

    (tmp_path / "new.py").write_text(repaired)
    assert git("add", "new.py").returncode == 0
    new_header = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert new_header.returncode == 1
    assert "new.py:5: remove code comment" in new_header.stderr
    assert git("restore", "--staged", "--", "new.py").returncode == 0

    path.write_text(repaired.replace(notice, '"""\n' + notice + '"""\n') + "# ordinary note\n")
    assert git("add", "matrix_space.py").returncode == 0
    string = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert string.returncode == 1
    assert f"matrix_space.py:{len(path.read_text().splitlines())}: remove code comment" in string.stderr
    path.write_text(repaired)
    string_legacy.write_text(repaired)
    assert git("add", "matrix_space.py", "string_legacy.py").returncode == 0
    string_to_comment = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert string_to_comment.returncode == 1
    assert "string_legacy.py:5: remove code comment" in string_to_comment.stderr


@pytest.mark.parametrize(("filename", "source", "rejected_line"), [
    ("native.pyx", "# distutils: libraries = gmp NTL_LIBRARIES\n# distutils: extra_compile_args = NTL_CFLAGS\n# distutils: include_dirs = NTL_INCDIR\n# distutils: library_dirs = NTL_LIBDIR\n# distutils: extra_link_args = NTL_LIBEXTRA\n# distutils: language = c++\ncdef int x\n", 0),
    ("native.pxd", "\n# distutils: libraries = [gmp, ntl]\ncdef int x\n", 0),
    ("native.pyx", "#!/usr/bin/env cython\n# distutils: libraries = gmp\ncdef int x\n", 0),
    ("native.pxd", "# ordinary header\n# distutils: libraries = gmp\ncdef int x\n", 1),
    ("native.pyx", "# distutils: libraries = gmp\n# explanation\ncdef int x\n", 2),
    ("native.pyx", "# distutils: explanation = arbitrary prose\ncdef int x\n", 1),
    ("native.pyx", "# distutils: libraries\ncdef int x\n", 1),
    ("native.pyx", "# distutils: np_pythran = True\ncdef int x\n", 0),
    ("native.pyx", "# distutils: np_pythran = off\ncdef int x\n", 0),
    ("native.pyx", "# distutils: np_pythran = arbitrary prose\ncdef int x\n", 1),
    ("native.pyx", "cdef int x\n# distutils: libraries = gmp\n", 2),
    ("native.py", "# distutils: libraries = gmp\nx = 1\n", 1),
])
def test_cython_distutils_build_directives(tmp_path: Path, filename: str, source: str, rejected_line: int) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / filename).write_text(source)
    subprocess.run(["git", "add", "-f", "--", filename], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == int(rejected_line != 0), result.stderr
    if rejected_line:
        assert f"{filename}:{rejected_line}: remove code comment" in result.stderr


@pytest.mark.parametrize(("source", "expected", "line"), [
    ("/-! Module documentation -/\ndef value := 1\n", 0, 0),
    ("/-! Outer /- nested -/ end -/\ndef value := 1\n", 0, 0),
    ("/-! First -/\ndef x := 1\n/-! Second -/\ndef y := 2\n", 0, 0),
    ("/-! Documentation -/ /- ordinary -/\ndef value := 1\n", 1, 1),
    ("/-! Documentation -/\n-- ordinary\ndef value := 1\n", 1, 2),
    ("/- ordinary /-! nested documentation-looking text -/ -/\ndef value := 1\n", 1, 1),
    ("/-! Unclosed /- nested -/\ndef value := 1\n", 1, 1),
    ('def value := "/-! not documentation -/"\n-- ordinary\n', 1, 2),
    ('/-- Declaration documentation -/\ndef value := 1\n', 0, 0),
])
def test_lean_module_documentation(tmp_path: Path, source: str, expected: int, line: int) -> None:
    checker = Path(__file__).resolve().parents[1] / "scripts/check_staged_comments.py"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "Module.lean").write_text(source)
    subprocess.run(["git", "add", "Module.lean"], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == expected, result.stderr
    if expected:
        assert f"Module.lean:{line}: remove code comment" in result.stderr


def test_lean_unchanged_apache_notice_and_ordinary_commit(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    checker = root / "scripts/check_staged_comments.py"

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.org", *args],
            cwd=tmp_path, capture_output=True, text=True,
        )

    assert git("init", "-q").returncode == 0
    assert git("config", "core.hooksPath", "/dev/null").returncode == 0
    notice = (
        "/-\n"
        "Copyright (c) 2026 Dzack Garza. All rights reserved.\n"
        "Released under Apache 2.0 license as described in the file LICENSE.\n"
        "-/\n"
    )
    source = notice + "/-! Module documentation -/\ndef value := 1\n"
    path = tmp_path / "Module.lean"
    legacy = tmp_path / "Legacy.lean"
    spoof = tmp_path / "Spoof.lean"
    path.write_text(source)
    legacy.write_text(source + "-- inherited ordinary comment\n")
    spoof.write_text(source.replace("All rights reserved.", "All rights reserved. extra prose"))
    assert git("add", "Module.lean", "Legacy.lean", "Spoof.lean").returncode == 0
    baseline = git("commit", "-qm", "upstream fixture")
    assert baseline.returncode == 0, baseline.stderr
    (tmp_path / "justfile").write_text(
        f'test-commit:\n    @just -f "{root / "justfiles/lean.just"}" -d . test-commit\n'
    )
    assert git("config", "core.hooksPath", str(root / "repo-hooks")).returncode == 0
    write_open_run(tmp_path)

    repaired = source.replace(":= 1", ":= 2")
    path.write_text(repaired)
    assert git("add", "Module.lean").returncode == 0
    path.write_text(repaired + "-- unstaged ordinary comment\n")
    accepted = git("commit", "-qm", "repair code without changing header")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert git("show", "HEAD:Module.lean").stdout == repaired

    assert git("add", "Module.lean").returncode == 0
    rejected = git("commit", "-qm", "add ordinary comment")
    assert rejected.returncode != 0
    assert "Module.lean:7: remove code comment" in rejected.stderr
    path.write_text(repaired.replace("2026", "2027"))
    assert git("add", "Module.lean").returncode == 0
    changed = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert changed.returncode == 1
    assert "Module.lean:1: remove code comment" in changed.stderr

    path.write_text(repaired)
    legacy.write_text(repaired + "-- inherited ordinary comment\n")
    spoof.write_text(repaired.replace("All rights reserved.", "All rights reserved. extra prose"))
    (tmp_path / "New.lean").write_text(repaired)
    assert git("add", "Module.lean", "Legacy.lean", "Spoof.lean", "New.lean").returncode == 0
    rejected = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert rejected.returncode == 1
    assert "Legacy.lean:7: remove code comment" in rejected.stderr
    assert "Spoof.lean:1: remove code comment" in rejected.stderr
    assert "New.lean:1: remove code comment" in rejected.stderr


def test_typescript_unchanged_cvm_notice_and_ordinary_commit(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    checker = root / "scripts/check_staged_comments.py"

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.org", *args],
            cwd=tmp_path, capture_output=True, text=True,
        )

    notice = (
        "/**\n"
        " * @ignore\n"
        " * BEGIN HEADER\n"
        " *\n"
        " * Contains: workspace references against closed files and unsaved text\n"
        " * CVM-Role: Test\n"
        " * Maintainer: D. Zack Garza\n"
        " * License: GNU GPL v3\n"
        " *\n"
        " * Description: The references of the workspace come from the files on disk\n"
        " *              and from the text of each open document, saved or not.\n"
        " *\n"
        " * END HEADER\n"
        " */\n"
    )
    assert git("init", "-q").returncode == 0
    assert git("config", "core.hooksPath", "/dev/null").returncode == 0
    source = notice + "const count = 1;\n"
    path = tmp_path / "reference.spec.ts"
    legacy = tmp_path / "legacy.ts"
    spoof = tmp_path / "spoof.ts"
    malformed = tmp_path / "malformed.ts"
    displaced = tmp_path / "displaced.ts"
    path.write_text(source)
    legacy.write_text(source + "// inherited ordinary comment\n")
    spoof.write_text(source.replace("License: GNU GPL v3", "License: ordinary prose"))
    malformed.write_text(source.replace("Contains:", "Contains: */"))
    displaced.write_text("\n" + source)
    assert git("add", "reference.spec.ts", "legacy.ts", "spoof.ts", "malformed.ts", "displaced.ts").returncode == 0
    baseline = git("commit", "-qm", "upstream fixture")
    assert baseline.returncode == 0, baseline.stderr
    (tmp_path / "justfile").write_text(
        f'test-commit:\n    @just -f "{root / "justfiles/bun.just"}" -d . test-commit\n'
    )
    assert git("config", "core.hooksPath", str(root / "repo-hooks")).returncode == 0
    write_open_run(tmp_path)

    repaired = source.replace("= 1", "= 2")
    path.write_text(repaired)
    assert git("add", "reference.spec.ts").returncode == 0
    path.write_text(repaired + "// unstaged ordinary comment\n")
    checked = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert checked.returncode == 0, checked.stderr
    accepted = git("commit", "-qm", "repair code without changing license")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert git("show", "HEAD:reference.spec.ts").stdout == repaired

    assert git("add", "reference.spec.ts").returncode == 0
    rejected = git("commit", "-qm", "add ordinary comment")
    assert rejected.returncode != 0
    assert "reference.spec.ts:16: remove code comment" in rejected.stderr
    path.write_text(repaired.replace("Maintainer: D. Zack Garza", "Maintainer: Someone Else"))
    assert git("add", "reference.spec.ts").returncode == 0
    changed = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert changed.returncode == 1
    assert "reference.spec.ts:1: remove code comment" in changed.stderr

    path.write_text(repaired)
    legacy.write_text(repaired + "// inherited ordinary comment\n")
    spoof.write_text(repaired.replace("License: GNU GPL v3", "License: ordinary prose"))
    malformed.write_text(repaired.replace("Contains:", "Contains: */"))
    displaced.write_text("\n" + repaired)
    (tmp_path / "new.ts").write_text(repaired)
    assert git("add", "reference.spec.ts", "legacy.ts", "spoof.ts", "malformed.ts", "displaced.ts", "new.ts").returncode == 0
    rejected = subprocess.run([sys.executable, checker], cwd=tmp_path, capture_output=True, text=True)
    assert rejected.returncode == 1
    assert "legacy.ts:16: remove code comment" in rejected.stderr
    assert "spoof.ts:1: remove code comment" in rejected.stderr
    assert "new.ts:1: remove code comment" in rejected.stderr
    assert "malformed.ts:1: remove code comment" in rejected.stderr
    assert "displaced.ts:2: remove code comment" in rejected.stderr
