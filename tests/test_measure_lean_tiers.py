"""The timing script derives the push budget by its rule, records one row per run and refuses an unprepared project."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "measure_lean_tiers.py"
SPEC = importlib.util.spec_from_file_location("measure_lean_tiers", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
measure = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(measure)


@pytest.mark.parametrize(("median", "budget"), [(12, 60), (41, 90), (400, 600)])
def test_the_push_budget_follows_the_rule(median: float, budget: int) -> None:
    assert measure.push_budget(median) == budget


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


def test_the_default_leaf_is_the_file_with_the_most_importers(tmp_path: Path) -> None:
    for name, text in {
        "P/Leaf.lean": "module\npublic import Mathlib.Logic.Basic\n",
        "P/Mid.lean": "module\npublic import P.Leaf\n",
        "P/Top.lean": "module\npublic import P.Mid\n",
        "P.lean": "module\npublic import P.Top\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    counts = measure.importers(tmp_path)
    assert max(counts, key=counts.__getitem__) == tmp_path / "P" / "Leaf.lean"
    assert counts[tmp_path / "P" / "Leaf.lean"] == 3


def test_an_unprepared_project_is_refused_with_the_preparation_command(tmp_path: Path) -> None:
    result = subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 2
    assert "lake exe cache get" in result.stderr
