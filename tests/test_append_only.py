"""The append-only check passes a suite that only grew and names each changed or removed line and sealed file."""

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "append_only.py"
SEALED, EXPECTED, GREEN = "tests/sealed.sha256", "tests/expected.tsv", "tests/green.txt"
ROW_A = "tests/a.cas\tpass\t-\t-"


def git(repository: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-C", str(repository), "-c", "core.hooksPath=/dev/null", "-c", "user.name=append-only", "-c", "user.email=append-only@localhost", *arguments],
        check=True, capture_output=True,
    )


def seal_line(repository: Path, path: str) -> str:
    return subprocess.run(["sha256sum", path], cwd=repository, check=True, capture_output=True, text=True).stdout


def commit(repository: Path, message: str) -> None:
    git(repository, "add", "-A")
    git(repository, "commit", "-qm", message)


@pytest.fixture
def suite(tmp_path: Path) -> Path:
    """A repository whose second commit seals two tests, expects a result of each and lists both as passing."""
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "README.md").write_text("# suite\n")
    commit(tmp_path, "before the suite")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.cas").write_text("1 + 1 = 2\n")
    (tmp_path / "tests" / "b.cas").write_text("2 + 2 = 4\n")
    (tmp_path / SEALED).write_text(seal_line(tmp_path, "tests/a.cas") + seal_line(tmp_path, "tests/b.cas"))
    (tmp_path / EXPECTED).write_text(f"# FILE\tOUTCOME\tLEAVES\tAFTER\n{ROW_A}\ntests/b.cas\tfalse\t-\t-\n")
    (tmp_path / GREEN).write_text("# FILE\tLEAVES\tAFTER\ntests/a.cas\t-\t-\ntests/b.cas\t-\t-\n")
    commit(tmp_path, "seal the suite")
    return tmp_path


def append_only(repository: Path, base: str = "HEAD~1") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), base, "HEAD", "-C", str(repository), "--sealed", SEALED, "--expected", EXPECTED, "--green", GREEN],
        capture_output=True, text=True,
    )


def replace(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_clean_append(suite: Path) -> None:
    (suite / "tests" / "c.cas").write_text("3 + 3 = 6\n")
    with (suite / SEALED).open("a") as seal:
        seal.write(seal_line(suite, "tests/c.cas"))
    with (suite / EXPECTED).open("a") as expected:
        expected.write("tests/c.cas\tpass\t-\t-\n")
    with (suite / GREEN).open("a") as green:
        green.write("tests/c.cas\t-\t-\n")
    commit(suite, "add a test")

    since_the_seal, since_the_empty_repository = append_only(suite), append_only(suite, "HEAD~2")

    for result in (since_the_seal, since_the_empty_repository):
        assert (result.returncode, result.stdout, result.stderr) == (0, "append-only: 3 sealed files, 3 expected rows, 3 green rows\n", "")


def edit_the_file(suite: Path) -> None:
    (suite / "tests" / "a.cas").write_text("1 + 1 = 3\n")


def edit_the_file_and_its_hash(suite: Path) -> None:
    old = seal_line(suite, "tests/a.cas")
    edit_the_file(suite)
    replace(suite / SEALED, old, seal_line(suite, "tests/a.cas"))


def remove_the_seal_line(suite: Path) -> None:
    replace(suite / SEALED, seal_line(suite, "tests/a.cas"), "")


def delete_the_file(suite: Path) -> None:
    (suite / "tests" / "a.cas").unlink()


def remove_the_expected_row(suite: Path) -> None:
    replace(suite / EXPECTED, ROW_A + "\n", "")


def change_the_outcome(suite: Path) -> None:
    replace(suite / EXPECTED, ROW_A, "tests/a.cas\tfalse\t-\t-")


def remove_the_passing_row(suite: Path) -> None:
    replace(suite / GREEN, "tests/a.cas\t-\t-\n", "")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (edit_the_file, "sealed file changed: tests/a.cas"),
        (edit_the_file_and_its_hash, "sealed line changed: tests/a.cas"),
        (remove_the_seal_line, "sealed line removed: tests/a.cas"),
        (delete_the_file, "sealed file missing: tests/a.cas"),
        (remove_the_expected_row, f"expected row removed: {ROW_A}"),
        (change_the_outcome, f"expected row removed: {ROW_A}"),
        (remove_the_passing_row, "green row removed: tests/a.cas\t-\t-"),
    ],
)
def test_a_changed_suite_is_reported(suite: Path, change: Callable[[Path], None], message: str) -> None:
    change(suite)
    commit(suite, "change the suite")

    result = append_only(suite)

    assert (result.returncode, result.stdout, result.stderr) == (1, message + "\n", "")
