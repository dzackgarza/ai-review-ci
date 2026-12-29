"""Exercise selected-file execution, native evidence and process ownership."""

import fcntl
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts/test-focus.py"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_selected.py").write_text(
        "from pathlib import Path\nimport pytest\n"
        "@pytest.mark.parametrize('value', [5], ids=['a|b.*'])\n"
        "def test_selected(value):\n"
        "    Path('executed').write_text('selected')\n"
        "    assert value == 5\n"
        "def test_unselected():\n"
        "    Path('executed').write_text('unselected')\n"
        "    assert False\n"
    )
    (tmp_path / "tests/unrelated.test.ts").write_text('throw new Error("unrelated file ran");\n')
    return tmp_path


def focus(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, RUNNER, *args], cwd=project, text=True, capture_output=True, timeout=15)


@pytest.mark.parametrize("status", [0, 7])
def test_command_releases_its_temporary_files_but_retains_output(tmp_path: Path, status: int) -> None:
    from ai_review_ci.focused_test import run_logged

    log = tmp_path / "output.log"
    program = (
        "from pathlib import Path; import tempfile; "
        "p = Path(tempfile.mkdtemp()) / 'payload'; p.write_text('scratch'); "
        "Path('record').write_text(str(p)); print('result'); "
        f"raise SystemExit({status})"
    )
    assert run_logged([sys.executable, "-c", program], tmp_path, 30, log) == status
    assert "result" in log.read_text()
    assert not Path((tmp_path / "record").read_text()).exists()


def test_pytest_selects_one_literal_case_and_retains_native_output(project: Path) -> None:
    report = project / "selected.xml"
    result = focus(
        project, "--runner", "pytest", "--python", sys.executable,
        "--file", "tests/test_selected.py", "--case", "test_selected[a|b.*]",
        "--junit-report", str(report),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (project / "executed").read_text() == "selected"
    assert [case.attrib["name"] for case in ET.parse(report).iter("testcase")] == ["test_selected[a|b.*]"]
    logs = list((project / ".git/ai-review-ci/test-focus").glob("*/output.log"))
    assert len(logs) == 1
    assert "1 passed" in logs[0].read_text()
    assert f"Working directory: {project}\nProcess bound: 60s" in logs[0].read_text()
    assert "Exit status: 0\nElapsed seconds:" in logs[0].read_text()


def test_pytest_runs_a_named_file_that_the_default_options_deselect(project: Path) -> None:
    (project / "pytest.ini").write_text('[pytest]\nmarkers = lake: needs Lake\naddopts = -m "not lake"\n')
    marked = project / "tests/test_marked.py"
    marked.write_text("import pytest\npytestmark = pytest.mark.lake\ndef test_marked():\n    assert 1 == 2\n")
    command = ("--runner", "pytest", "--python", sys.executable, "--file", "tests/test_marked.py")
    refuted = focus(project, *command)
    assert refuted.returncode == 1, refuted.stdout + refuted.stderr
    assert "assert 1 == 2" in refuted.stdout
    marked.write_text("LIMIT = 3\n")
    assert focus(project, *command).returncode == 5


def test_bun_selects_literal_name_and_rejects_no_match(project: Path) -> None:
    source = project / "tests/selected.test.ts"
    source.write_text(
        'import {test, expect} from "bun:test";\n'
        'import {writeFileSync} from "node:fs";\n'
        'test("selected (a|b).*", () => {writeFileSync("executed", "selected"); expect(5).toBe(5);});\n'
        'test("selected a123", () => {writeFileSync("executed", "unselected"); expect(5).toBe(6);});\n'
    )
    report = project / "bun.xml"
    result = focus(project, "--runner", "bun", "--file", str(source), "--case", "selected (a|b).*", "--junit-report", str(report))
    assert result.returncode == 0, result.stdout + result.stderr
    assert (project / "executed").read_text() == "selected"
    assert [case.attrib["name"] for case in ET.parse(report).iter("testcase") if case.find("skipped") is None] == ["selected (a|b).*"]
    empty = focus(project, "--runner", "bun", "--file", str(source), "--case", "missing case")
    assert empty.returncode == 5, empty.stdout + empty.stderr
    assert (project / "executed").read_text() == "selected"
    source.write_text('import "./missing";\n' + source.read_text())
    broken = focus(project, "--runner", "bun", "--file", str(source), "--case", "missing case")
    assert broken.returncode == 1, broken.stdout + broken.stderr


def test_bun_selects_a_title_in_every_repeat_of_its_group(project: Path) -> None:
    source = project / "tests/repeated.test.ts"
    source.write_text(
        'import {describe, expect, test} from "bun:test";\n'
        'describe.each(["one", "two"])("kept in %s", () => {\n'
        '  test("opens once", () => expect(1).toBe(1));\n'
        '  test("reopens once", () => expect(1).toBe(2));\n'
        "});\n"
    )
    report = project / "bun.xml"
    result = focus(project, "--runner", "bun", "--file", str(source), "--case", "opens once", "--junit-report", str(report))
    assert result.returncode == 0, result.stdout + result.stderr
    assert [case.attrib["classname"] for case in ET.parse(report).iter("testcase") if case.find("skipped") is None] == ["kept in one", "kept in two"]


def test_runner_preserves_nested_package_working_directory(project: Path) -> None:
    package = project / "packages/viewer"
    (package / "tests").mkdir(parents=True)
    (package / "tests/test_selected.py").write_text((project / "tests/test_selected.py").read_text())
    result = focus(package, "--runner", "pytest", "--python", sys.executable, "--file", "tests/test_selected.py", "--case", "test_selected[a|b.*]")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (package / "executed").read_text() == "selected"


def test_runner_preserves_failure_status_and_rejects_directory(project: Path) -> None:
    result = focus(project, "--runner", "pytest", "--python", sys.executable, "--file", "tests/test_selected.py", "--case", "test_unselected")
    assert result.returncode == 1, result.stdout + result.stderr
    assert (project / "executed").read_text() == "unselected"
    (project / "executed").write_text("before invalid scope")
    invalid = focus(project, "--runner", "pytest", "--python", sys.executable, "--file", "tests")
    assert invalid.returncode == 2
    assert (project / "executed").read_text() == "before invalid scope"


def test_runner_refuses_concurrent_repository_run(project: Path) -> None:
    lock = project / ".git/ai-review-ci/test-focus.lock"
    lock.parent.mkdir()
    with lock.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = focus(project, "--runner", "pytest", "--python", sys.executable, "--file", "tests/test_selected.py")
    assert result.returncode == 75, result.stdout + result.stderr
    assert not (project / "executed").exists()


def test_timeout_terminates_owned_child_process(project: Path) -> None:
    (project / "tests/test_timeout.py").write_text(
        "import subprocess\nimport sys\nfrom pathlib import Path\n"
        "def test_timeout():\n"
        "    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "    Path('child.pid').write_text(str(child.pid))\n"
        "    child.wait()\n"
    )
    result = focus(project, "--runner", "pytest", "--python", sys.executable, "--file", "tests/test_timeout.py", "--timeout", "2")
    assert result.returncode == 124, result.stdout + result.stderr
    pid = int((project / "child.pid").read_text())
    state = Path(f"/proc/{pid}/stat")
    deadline = time.monotonic() + 2
    while state.exists() and state.read_text().split()[2] != "Z" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not state.exists() or state.read_text().split()[2] == "Z"


def test_shared_command_context_native_failure(tmp_path: Path) -> None:
    from ai_review_ci.focused_test import run_logged

    caller = tmp_path / "caller"
    subprocess.run(["git", "init", "-q", str(caller)], check=True)
    (caller / "input.txt").write_text("fixed caller input\n")
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "core.hooksPath=/dev/null"]
    subprocess.run([*git, "add", "input.txt"], cwd=caller, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "Fix the caller input"], cwd=caller, check=True)
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=caller, capture_output=True, text=True, check=True).stdout.strip()
    log = tmp_path / "output.log"

    status = run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, log)

    assert status == 7
    assert "Exit status: 7" in log.read_text()
    history = subprocess.run(
        [sys.executable, str(ROOT / "tool-artifacts/scripts/pytest_history.py"), "records/timing/", "SystemExit(7)"],
        cwd=caller,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert history.returncode == 0, "the native command left no shared timing record: " + history.stderr
    (row,) = [line for line in history.stdout.splitlines() if line.startswith("  ")]
    assert revision[:12] in row and "+dirty" not in row
    assert "exit 7" in row


def test_runner_started_without_the_timing_sdk_package_hands_over_to_the_prepared_interpreter(project: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    bare = tmp_path_factory.mktemp("bare")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(bare)], check=True)
    result = subprocess.run(
        [str(bare / "bin/python"), RUNNER, "--runner", "pytest", "--python", sys.executable,
         "--file", "tests/test_selected.py", "--case", "test_selected[a|b.*]"],
        cwd=project, text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (project / "executed").read_text() == "selected"
