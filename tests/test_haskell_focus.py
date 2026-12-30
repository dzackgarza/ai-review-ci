from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from ai_review_ci.haskell_focus import SelectionError, select_tests, tasty_literal

MODULE_ROOT = str(Path(__file__).resolve().parents[1] / "src")


def test_exact_tasty_selection() -> None:
    names = ["PlanSpec.default", "PlanSpec.explicit", "Other.default"]
    assert select_tests(names, "PlanSpec", None) == names[:2]
    assert select_tests(names, "PlanSpec", "default") == ["PlanSpec.default"]
    with pytest.raises(SelectionError):
        select_tests(names, "PlanSpec", "missing")
    with pytest.raises(SelectionError):
        select_tests(["PlanSpec.duplicate", "PlanSpec.duplicate"], "PlanSpec", None)
    assert tasty_literal('A."quoted"') == '$0 == "A.\\"quoted\\""'


def test_focus_runs_one_case_and_rejects_zero(tmp_path: Path) -> None:
    (tmp_path / "stack.yaml").write_text("resolver: lts-22.0\n")
    source = tmp_path / "test" / "PlanSpec.hs"
    source.parent.mkdir()
    source.write_text("module PlanSpec where\n")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    stack = fake_bin / "stack"
    stack.write_text("""#!/usr/bin/env python3
import pathlib, sys
if '--no-install-ghc' not in sys.argv:
    print('unexpected compiler installation permission', file=sys.stderr)
    sys.exit(41)
if 'path' in sys.argv:
    print('.stack-work/dist/test')
elif '--no-run-tests' in sys.argv:
    executable = pathlib.Path('.stack-work/dist/test/build/spec/spec')
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text('''#!/usr/bin/env python3
import sys
if '--list-tests' in sys.argv:
    print('PlanSpec.default')
    print('PlanSpec.explicit')
    print('Other.ignored')
else:
    print('executed', repr(sys.argv[1:]))
    print('All 1 tests passed')
''')
    executable.chmod(0o755)
""")
    stack.chmod(0o755)
    env = {**os.environ, "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"], "PYTHONPATH": MODULE_ROOT + os.pathsep + os.environ.get("PYTHONPATH", "")}
    command = [sys.executable, "-m", "ai_review_ci.haskell_focus", "--file", "test/PlanSpec.hs"]
    good = subprocess.run(command + ["--case", "default"], cwd=tmp_path, env=env, text=True, capture_output=True)
    assert good.returncode == 0, good.stderr
    assert "1 exact Tasty case(s) passed" in good.stdout
    assert '\'$0 == "PlanSpec.default"\'' in good.stdout
    bad = subprocess.run(command + ["--case", "absent"], cwd=tmp_path, env=env, text=True, capture_output=True)
    assert bad.returncode != 0
    assert "no tests matched" in bad.stderr


def test_focus_rejects_invalid_suite_before_invoking_stack(tmp_path: Path) -> None:
    source = tmp_path / "test" / "PlanSpec.hs"
    source.parent.mkdir()
    source.write_text("module PlanSpec where\n")
    (tmp_path / "stack.yaml").write_text("resolver: lts-22.44\n")
    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.haskell_focus", "--file", "test/PlanSpec.hs", "--suite", "../other"],
        cwd=tmp_path, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": MODULE_ROOT},
    )
    assert result.returncode != 0
    assert "suite must be a single Stack test component" in result.stderr


def test_focus_rejects_non_file_selector(tmp_path: Path) -> None:
    (tmp_path / "stack.yaml").write_text("resolver: lts-22.0\n")
    command = [sys.executable, "-m", "ai_review_ci.haskell_focus", "--file", "test/../src/Main.hs"]
    result = subprocess.run(command, cwd=tmp_path, text=True, capture_output=True, env={**os.environ, "PYTHONPATH": MODULE_ROOT})
    assert result.returncode != 0
    assert "one relative Haskell test source" in result.stderr


def test_focused_lock_respects_timeout(tmp_path: Path) -> None:
    import fcntl
    import time

    (tmp_path / "stack.yaml").write_text("resolver: lts-22.44\n")
    test = tmp_path / "test" / "PlanSpec.hs"
    test.parent.mkdir()
    test.write_text("module PlanSpec where\n")
    state = tmp_path / ".ai-review-ci" / "haskell"
    state.mkdir(parents=True)
    with (state / "focused.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, "-m", "ai_review_ci.haskell_focus", "--file", "test/PlanSpec.hs", "--timeout", "0.2"],
            cwd=tmp_path, text=True, capture_output=True, timeout=2,
            env={**os.environ, "PYTHONPATH": MODULE_ROOT},
        )
        assert result.returncode != 0
        assert "budget exhausted" in result.stderr
        assert time.monotonic() - started < 2


def test_focus_rejects_symlink_outside_test_tree(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "stack.yaml").write_text("resolver: lts-22.44\n")
    tests = root / "test"
    tests.mkdir()
    external = tmp_path / "PlanSpec.hs"
    external.write_text("module PlanSpec where\n")
    (tests / "PlanSpec.hs").symlink_to(external)
    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.haskell_focus", "--file", "test/PlanSpec.hs", "--timeout", "0.5"],
        cwd=root, capture_output=True, text=True, timeout=2,
        env={**os.environ, "PYTHONPATH": MODULE_ROOT, "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode != 0
    assert "one relative Haskell test source" in result.stderr


def test_focus_missing_stack_reports_controlled_failure(tmp_path: Path) -> None:
    (tmp_path / "stack.yaml").write_text("resolver: lts-22.44\n")
    test = tmp_path / "test" / "PlanSpec.hs"
    test.parent.mkdir()
    test.write_text("module PlanSpec where\n")
    result = subprocess.run(
        [sys.executable, "-m", "ai_review_ci.haskell_focus", "--file", "test/PlanSpec.hs"],
        cwd=tmp_path, capture_output=True, text=True, timeout=3,
        env={**os.environ, "PYTHONPATH": MODULE_ROOT, "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 1
    assert "Haskell focused test failed:" in result.stderr
    assert "Traceback" not in result.stderr
