"""The local gates tell the agent about defects that the change introduces, within their budget."""

import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ai_review_ci.push_proof import RECORDS, Contents
from tests.test_development_tiers import LOCAL_COMMIT, LOCAL_PUSH, git

IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "core.hooksPath=/dev/null")
TEST_FILE_RECIPE = "test-file file:\n    @python3 {{file}}\n"
NAMED_CASE_RECIPE = f"test-file file case='':\n    @{sys.executable} -m pytest -q -p no:cacheprovider {{{{file}}}}{{{{if case == '' {{ '' }} else {{ '::' + case }}}}}}\n"


def put(repo: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        git(repo, "add", "--", name)


def commit(repo: Path, files: dict[str, str]) -> None:
    put(repo, files)
    git(repo, *IDENTITY, "commit", "-qm", "change")


def published(repo: Path, files: dict[str, str]) -> None:
    git(repo, "init", "-q", "-b", "main")
    commit(repo, files)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")


def gate(repo: Path, command: list[str]) -> tuple[int, str]:
    result = subprocess.run(command, cwd=repo, capture_output=True, text=True)
    return result.returncode, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("name", "source", "code"),
    [
        ("total.py", "def total(items):\n    return sum(itms)\n", "F821"),
        ("load.py", "def load(path):\n    try:\n        return open(path)\n    except Exception:\n        pass\n", "S110"),
        ("view.ts", "export const x: =\n", "parse"),
        ("limit.ts", "const limit = 1;\nlimit = 2;\nexport { limit };\n", "noConstAssign"),
    ],
)
def test_commit_refuses_an_introduced_defect(tmp_path: Path, name: str, source: str, code: str) -> None:
    git(tmp_path, "init", "-q")
    put(tmp_path, {name: source})
    status, output = gate(tmp_path, LOCAL_COMMIT)
    assert status == 1, output
    assert code in output
    assert name in output


@pytest.mark.parametrize("command", [LOCAL_COMMIT, LOCAL_PUSH])
def test_extensionless_python_is_linted_at_original_path(tmp_path: Path, command: list[str]) -> None:
    git(tmp_path, "init", "-q")
    put(tmp_path, {"scripts/runner": "#!/usr/bin/env python3\nprint(undefined_name)\n"})
    if command == LOCAL_PUSH:
        git(tmp_path, *IDENTITY, "commit", "-qm", "candidate")
    status, output = gate(tmp_path, command)
    assert status == 1, output
    assert "scripts/runner:2: F821" in output
    assert "scripts/runner.py" not in output


@pytest.mark.parametrize("command", [LOCAL_COMMIT, LOCAL_PUSH])
def test_extensionless_python_preserves_existing_findings(tmp_path: Path, command: list[str]) -> None:
    published(tmp_path, {"scripts/runner": "#!/usr/bin/env python3\nprint(undefined_name)\n"})
    put(tmp_path, {"scripts/runner": "#!/usr/bin/env python3\n# new comment\nprint(undefined_name)\n"})
    if command == LOCAL_PUSH:
        git(tmp_path, *IDENTITY, "commit", "-qm", "candidate")
    status, output = gate(tmp_path, command)
    assert status == 0, output
    assert "0 defect(s)" in output


def test_commit_accepts_correct_script_code(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    put(tmp_path, {
        "app.ts": "import { defineConfig } from 'electron-vite';\nimport { size } from './size';\n"
        "chrome.runtime.connect();\nBun.serve({ fetch: () => new Response(String(size)) });\nexport default defineConfig({});\n",
        "grammar.js": "module.exports = grammar({ name: 'x', rules: { a: ($) => prec(1, $.b) } });\n",
        "a.test.ts": "import { test } from 'bun:test';\nconst name = 'x';\ntest.describe(name, () => { for (const i of [1]) test(name + i, () => {}); });\n",
    })
    status, output = gate(tmp_path, LOCAL_COMMIT)
    assert status == 0, output
    assert "0 defect(s)" in output


def test_commit_prints_policy_advice_and_does_not_block(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    put(tmp_path, {
        "mode.py": "def render(text, plain: bool):\n    return text\n",
        "serve.py": "def serve(job):\n    try:\n        return job()\n    except Exception as error:\n        return str(error)\n",
    })
    status, output = gate(tmp_path, LOCAL_COMMIT)
    assert status == 0, output
    assert "advice: mode.py:1: no-boolean-param" in output
    assert "advice: serve.py:4: BLE001" in output


def test_commit_accepts_correct_code_without_types_or_formatting(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    put(tmp_path, {"a.py": "import os\ndef f( x ) :\n  return x\n", "b.ts": "export const f = (x: any) => x\n"})
    started = time.monotonic()
    status, output = gate(tmp_path, LOCAL_COMMIT)
    assert status == 0, output
    assert time.monotonic() - started < 15


def test_commit_does_not_report_defects_that_were_there_before(tmp_path: Path) -> None:
    old = "def total(items):\n    return sum(itms)\n"
    published(tmp_path, {"old.py": old, "moved.py": old.replace("total", "count")})
    git(tmp_path, "mv", "moved.py", "renamed.py")
    put(tmp_path, {"old.py": "VALUE = 1\n\n\n" + old})
    status, output = gate(tmp_path, LOCAL_COMMIT)
    assert status == 0, output


def test_commit_reports_a_name_that_loses_its_import(tmp_path: Path) -> None:
    published(tmp_path, {"a.py": "import json\n\n\ndef dump(x):\n    return json.dumps(x)\n"})
    put(tmp_path, {"a.py": "def dump(x):\n    return json.dumps(x)\n"})
    status, output = gate(tmp_path, LOCAL_COMMIT)
    assert status == 1, output
    assert "json" in output


def test_push_runs_the_tests_that_use_the_changed_source(tmp_path: Path) -> None:
    published(tmp_path, {
        "justfile": TEST_FILE_RECIPE,
        "area.py": "def area(a, b):\n    return a * b\n",
        "tests/test_area.py": "import sys\nsys.path.insert(0, '.')\nfrom area import area\nassert area(2, 3) == 6, 'area is wrong'\n",
        "tests/test_other.py": "raise SystemExit('unrelated test ran')\n",
    })
    commit(tmp_path, {"area.py": "def area(a, b):\n    return a + b\n"})
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert status == 1, output
    assert "area is wrong" in output
    assert "unrelated test ran" not in output
    commit(tmp_path, {"area.py": "def area(a, b):\n    product = b * a\n    return product\n"})
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert status == 0, output
    assert "Test passed: tests/test_area.py" in output


@pytest.mark.parametrize("record", [{}, {"records/timing/20261224T000000Z-0.jsonl": '{"run": "published with the reproduction"}\n'}])
def test_push_publishes_a_failing_test_that_comes_before_its_fix(tmp_path: Path, record: dict[str, str]) -> None:
    published(tmp_path, {"justfile": TEST_FILE_RECIPE})
    commit(tmp_path, {"tests/test_bug.py": "raise SystemExit('the defect')\n", **record})
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert status == 0, output
    assert "the defect" in output
    assert "This push changes only tests" in output


@pytest.mark.parametrize("name", ["records/timing/collect.py", "docs/records/timing/20261224T000000Z-0.jsonl"])
def test_push_refuses_a_failing_test_with_a_file_that_is_not_a_published_timing_record(tmp_path: Path, name: str) -> None:
    published(tmp_path, {"justfile": TEST_FILE_RECIPE})
    commit(tmp_path, {"tests/test_bug.py": "raise SystemExit('the defect')\n", name: "VALUE = 1\n"})
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert status == 1, output
    assert "the defect" in output
    assert "This push changes only tests" not in output


def test_push_refuses_a_test_that_does_not_finish_and_names_the_test_that_it_did_not_start(tmp_path: Path) -> None:
    published(tmp_path, {"justfile": TEST_FILE_RECIPE, "slow.py": "VALUE = 1\n"})
    commit(tmp_path, {
        "slow.py": "VALUE = 2\n",
        "tests/test_slow.py": "import time\ntime.sleep(30)\n",
        "tests/test_unreached.py": "VALUE = 1\n",
    })
    started = time.monotonic()
    result = subprocess.run(["env", "AI_REVIEW_CI_LOCAL_BUDGET=5", *LOCAL_PUSH], cwd=tmp_path, capture_output=True, text=True)
    assert time.monotonic() - started < 20
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "No result: tests/test_slow.py" in output
    assert "Not run: tests/test_unreached.py: the time of this push's tests ended" in output
    assert "1 check(s) without a result" in output


@pytest.mark.parametrize(("recipe", "status"), [
    (NAMED_CASE_RECIPE, 5),
    ("test-file file:\n    @exit 75\n", 75),
    ("test-file file:\n    @absent-interpreter {{file}}\n", 127),
])
def test_push_refuses_a_change_whose_test_did_not_run(tmp_path: Path, recipe: str, status: int) -> None:
    published(tmp_path, {
        "justfile": recipe,
        "pytest.ini": '[pytest]\nmarkers = lake: needs Lake\naddopts = -m "not lake"\n',
        "shapes.py": "def area(a, b):\n    return a * b\n",
        "tests/test_shapes.py": "import pytest\n\npytestmark = pytest.mark.lake\n\n\ndef test_command():\n    assert 1\n",
    })
    commit(tmp_path, {"shapes.py": "def area(a, b):\n    return a + b\n"})
    refused, output = gate(tmp_path, LOCAL_PUSH)
    assert refused == 1, output
    assert f"No result: tests/test_shapes.py: exit {status}" in output
    assert "1 check(s) without a result" in output


INPUTS_RECIPE = "test-inputs file:\n    @echo area.py\n"


@pytest.mark.parametrize(("recipe", "changed", "again"), [
    ("", {}, False),
    ("", {"notes.md": "other text\n"}, True),
    (INPUTS_RECIPE, {"notes.md": "other text\n"}, False),
    (INPUTS_RECIPE, {"area.py": "def area(a, b):\n    return a - b\n"}, True),
])
def test_push_runs_a_test_again_only_when_something_that_it_reads_changed(tmp_path: Path, recipe: str, changed: dict[str, str], again: bool) -> None:
    published(tmp_path, {
        "justfile": TEST_FILE_RECIPE + "\n" + recipe,
        "area.py": "def area(a, b):\n    return a * b\n",
        "notes.md": "text\n",
        "tests/test_area.py": "import sys\nsys.path.insert(0, '.')\nsys.dont_write_bytecode = True\nfrom area import area\nassert area(2, 3) == 6, 'area is wrong'\n",
    })
    commit(tmp_path, {"area.py": "def area(a, b):\n    return b * a\n"})
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert status == 0, output
    assert "Test passed: tests/test_area.py" in output
    if changed:
        commit(tmp_path, changed)
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert ("Test passed earlier: tests/test_area.py" in output) is not again, output
    assert status == ("area.py" in changed), output


def test_push_keeps_no_result_of_a_test_that_read_uncommitted_text(tmp_path: Path) -> None:
    published(tmp_path, {
        "justfile": TEST_FILE_RECIPE,
        "area.py": "VALUE = 1\n",
        "tests/test_area.py": "assert 'VALUE' in open('area.py').read()\n",
    })
    commit(tmp_path, {"area.py": "VALUE = 2\n"})
    (tmp_path / "loose.txt").write_text("not committed\n")
    for _ in range(2):
        status, output = gate(tmp_path, LOCAL_PUSH)
        assert status == 0, output
        assert "Test passed: tests/test_area.py" in output


def test_a_budget_that_ends_names_the_elapsed_and_the_limit(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    put(tmp_path, {"total.py": "def total(items):\n    return sum(items)\n"})
    result = subprocess.run(["env", "AI_REVIEW_CI_LOCAL_BUDGET=0", *LOCAL_COMMIT], cwd=tmp_path, capture_output=True, text=True)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert re.search(r"No result: .*: the time budget ended \(0\.0 s of 0 s\)", output), output


def test_the_elapsed_time_of_a_push_is_that_of_the_test_file_that_stopped(tmp_path: Path) -> None:
    published(tmp_path, {"justfile": TEST_FILE_RECIPE, "shared.py": "VALUE = 1\n"})
    commit(tmp_path, {
        "shared.py": "VALUE = 2\n",
        "tests/test_a_quick.py": "import time\nVALUE = 1\ntime.sleep(1)\n",
        "tests/test_b_slow.py": "import time\ntime.sleep(30)\n",
    })
    result = subprocess.run(["env", "AI_REVIEW_CI_LOCAL_BUDGET=2", *LOCAL_PUSH], cwd=tmp_path, capture_output=True, text=True)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "Test passed: tests/test_a_quick.py" in result.stdout, output
    found = re.search(r"No result: tests/test_b_slow\.py: the time budget ended \((\d+\.\d) s of 2 s\)", result.stderr)
    assert found is not None, output
    assert 2.0 <= float(found.group(1)) < 2.9, output


IMPORT_SHAPES = "import sys\nsys.path.insert(0, '.')\nimport shapes\n"


def test_push_runs_one_test_for_each_changed_name_and_names_the_rest(tmp_path: Path) -> None:
    shapes = "def area(a, b):\n    return a * b\n\n\ndef length(a):\n    return a\n\n\ndef angle(a):\n    return a\n"
    published(tmp_path, {
        "justfile": TEST_FILE_RECIPE,
        "shapes.py": shapes,
        "tests/test_shapes.py": IMPORT_SHAPES + "assert shapes.area(2, 3) == 6\n",
        "tests/test_other_area.py": IMPORT_SHAPES + "assert shapes.area(1, 3) == 3\n",
        "tests/test_other_length.py": IMPORT_SHAPES + "assert shapes.length(3) == 3, 'length is wrong'\n",
        "tests/test_angle.py": IMPORT_SHAPES + "assert shapes.angle(3) == 3\n",
    })
    commit(tmp_path, {"shapes.py": shapes.replace("return a * b", "return b * a").replace("def length(a):\n    return a", "def length(a):\n    return -a")})
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert status == 1, output
    assert "Test passed: tests/test_shapes.py" in output
    assert "length is wrong" in output
    assert "Not run: tests/test_other_area.py" in output
    assert "Not run: tests/test_angle.py" in output
    assert "2 test(s) ran, from 2 of 4 related test files" in output


def test_push_runs_only_the_changed_cases_of_a_test_file(tmp_path: Path) -> None:
    before = "LIMIT = 4\n\n\ndef helper():\n    return LIMIT\n\n\ndef test_slow():\n    raise SystemExit(1)\n\n\ndef test_reaches():\n    assert helper()\n\n\ndef test_edited():\n    assert 1\n"
    published(tmp_path, {"justfile": NAMED_CASE_RECIPE, "tests/test_cases.py": before})
    commit(tmp_path, {"tests/test_cases.py": before.replace("LIMIT = 4", "LIMIT = 5").replace("assert 1", "assert 2")})
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert status == 0, output
    assert "Test passed: tests/test_cases.py: test_reaches" in output
    assert "Test passed: tests/test_cases.py: test_edited" in output
    assert "Not run: tests/test_cases.py: 1 other case(s)" in output


@pytest.mark.parametrize(("source", "cases"), [
    (
        'const port = 4;\nconst open = () => port;\ndescribe("a server", () => {\n  test("answers", async () => {\n    open();\n  });\n\n  describe("that stops", () => {\n'
        '    it(\n      `closes`,\n      () => {},\n    );\n  });\n});\ntest.each([1, 2])("rows %s", (row) => {\n  port + row;\n});\n',
        {"a server answers": "const port = 4;", "a server that stops closes": "`closes`,"},
    ),
    ("@fixture\ndef store():\n    return 1\n\nclass TestStore:\n    def test_opens(self, store):\n        assert store\n", {"TestStore::test_opens": "@fixture"}),
    ("import unittest\n\n\nclass StoreTest(unittest.TestCase):\n    def test_opens(self):\n        self.assertTrue(1)\n", {"StoreTest::test_opens": "self.assertTrue(1)"}),
])
def test_a_case_has_its_native_name_and_the_lines_that_it_reaches(source: str, cases: dict[str, str]) -> None:
    read = Contents.read("a.test.ts" if "const" in source else "test_a.py", source)
    assert set(read.lines) == {"", *cases}
    for case, line in cases.items():
        assert line in read.lines[case]
        assert not any("rows" in text for text in read.lines[case])


def test_push_runs_a_moved_or_repeated_test_line_once(tmp_path: Path) -> None:
    cases = [f"assert {number} + 1 == {number + 1}\n" for number in range(4)]
    published(tmp_path, {"justfile": TEST_FILE_RECIPE, "tests/test_all.py": "".join(cases)})
    commit(tmp_path, {f"tests/test_part_{number}.py": case + "LIMIT = 3\n" for number, case in enumerate(cases)} | {"tests/test_all.py": "NEW = 1\n"})
    status, output = gate(tmp_path, LOCAL_PUSH)
    assert status == 0, output
    assert "Test passed: tests/test_all.py" in output
    assert "Test passed: tests/test_part_0.py" in output
    assert output.count("Not run: tests/test_part_") == 3, output


@pytest.mark.parametrize("base", ["unittest.TestCase", "StoreFixture"])
def test_a_helper_method_of_a_test_class_belongs_to_the_cases_that_call_it(base: str) -> None:
    source = (
        "import unittest\nfrom fixtures import StoreFixture\n\n\n"
        f"class StoreTest({base}):\n"
        "    def opened(self):\n        return len('helper line')\n\n"
        "    def test_opens(self):\n        self.opened()\n\n"
        "    def test_other(self):\n        assert True\n"
    )
    read = Contents.read("test_a.py", source)
    assert "return len('helper line')" in read.lines["StoreTest::test_opens"]
    assert "return len('helper line')" not in read.lines["StoreTest::test_other"]
