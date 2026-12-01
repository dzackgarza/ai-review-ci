from pathlib import Path
import shutil

import pytest

from ai_review_ci.focused_test import junit_counts
from tests.test_red_commit import _git, _red_commit, _stage_test, repo


FIXTURES = Path(__file__).parent / "fixtures/vitest-native"


@pytest.mark.parametrize(("name", "expected"), [
    ("collection", (0, 0, True)),
    ("assertion", (1, 1, False)),
])
def test_native_vitest_reports_identify_actual_test_cases(name: str, expected: tuple[int, int, bool]) -> None:
    assert junit_counts(FIXTURES / f"{name}.xml") == expected


def test_vitest_report_requires_its_native_companion(tmp_path: Path) -> None:
    report = tmp_path / "report.xml"
    shutil.copyfile(FIXTURES / "assertion.xml", report)
    with pytest.raises(OSError):
        junit_counts(report)


def test_stale_native_companion_cannot_authorize_a_commit(repo: Path) -> None:
    _stage_test(repo)
    shutil.copyfile(FIXTURES / "assertion.xml.json", repo / "red-proof.xml.json")
    _git(repo, "add", "red-proof.xml.json")
    before = _git(repo, "rev-parse", "HEAD").stdout
    staged = _git(repo, "write-tree").stdout
    result = _red_commit(repo, "--issue", "222", "-m", "stale native companion")
    assert result.returncode == 1, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == before
    assert _git(repo, "write-tree").stdout == staged
