import subprocess
import sys
from pathlib import Path

import pytest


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
