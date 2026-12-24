"""The timing script derives the push budget by its rule, records one row per run and refuses an unprepared project."""

import importlib.util
import os
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_local_feedback import TEST_FILE_RECIPE, commit, published

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "measure_lean_tiers.py"
SPEC = importlib.util.spec_from_file_location("measure_lean_tiers", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
measure = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(measure)


@pytest.mark.parametrize(("median", "budget"), [(12, 60), (41, 90), (400, 600)])
def test_the_push_budget_follows_the_rule(median: float, budget: int) -> None:
    assert measure.push_budget(median) == budget


def test_the_summary_counts_the_runs_once() -> None:
    assert measure.summary(3, 3.71, 3.14) == "3 runs: commit tier median 3.7 s, push tier median 3.1 s; push budget 60 s"
    assert measure.summary(1, 56.2, 85.8) == "1 run: commit tier median 56.2 s, push tier median 85.8 s; push budget 180 s"


def test_a_run_is_one_row_with_the_seven_columns() -> None:
    line = measure.row("2026-12-24", "mathlib-project", "07fe60d", "commit", 2, 12.345, "result")
    assert line == "2026-12-24\tmathlib-project\t07fe60d\tcommit\t2\t12.3\tresult"
    assert len(line.split("\t")) == len(measure.COLUMNS) == 7


def test_a_no_result_line_is_no_result_whatever_the_exit_status() -> None:
    output = "Lean: Lake compiled 1 file\nNo result: Lean: the time budget ended before Lake compiled 2 files\n"
    assert measure.classify(0, output) == "no-result"
    assert measure.classify(1, output) == "no-result"
    assert measure.classify(1, "MathlibProbe/Leaf.lean:3: error: unknown identifier\n") == "failed"
    assert measure.classify(0, "Lean: Lake compiled 2 files in 4 s\n") == "result"


def test_the_probe_is_an_exported_theorem_inside_the_closing_namespace() -> None:
    text = "module\n\nnamespace Probe\n\npublic theorem a : True := trivial\n\nend Probe\n"
    changed = measure.append_probe(text, 3)
    assert changed.endswith("public theorem timingProbe3 : True := trivial\n\nend Probe\n")
    assert measure.append_probe("module\n", 1) == "module\n\npublic theorem timingProbe1 : True := trivial\n"


def test_an_unprepared_project_is_refused_with_the_preparation_command(tmp_path: Path) -> None:
    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 2
    assert "lake exe cache get" in result.stderr


def test_the_push_tier_exports_the_budget_that_the_records_give(tmp_path: Path) -> None:
    rows = [line.split("\t") for line in measure.RECORD.read_text().splitlines()[1:]]
    latest = {project: revision for _, project, revision, *_ in rows}
    budgets = [
        measure.push_budget(statistics.median(float(row[5]) for row in rows if row[1:4] == [project, revision, "push"]))
        for project, revision in latest.items()
    ]
    published(tmp_path, {"justfile": TEST_FILE_RECIPE})
    commit(tmp_path, {"tests/test_budget.py": "import os\nfrom pathlib import Path\nPath('budget').write_text(os.environ['AI_REVIEW_CI_LOCAL_BUDGET'])\n"})
    push = ["just", "-f", str(SCRIPT.parents[1] / "justfiles" / "lean.just"), "-d", ".", "test-push"]
    unset = {name: value for name, value in os.environ.items() if name != "AI_REVIEW_CI_LOCAL_BUDGET"}
    result = subprocess.run(push, cwd=tmp_path, env=unset, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "budget").read_text() == str(max(budgets))
    result = subprocess.run(push, cwd=tmp_path, env={**unset, "AI_REVIEW_CI_LOCAL_BUDGET": "7"}, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "budget").read_text() == "7"
