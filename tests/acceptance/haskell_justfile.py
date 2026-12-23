"""Private Haskell acceptance: run real Cabal and HLint on a caller."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
JUSTFILE = ROOT / "justfiles" / "haskell.just"
FIXTURE = ROOT / "tests" / "fixtures" / "haskell-qc"


def run_recipe(caller: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["just", "-f", str(JUSTFILE), "-d", ".", *args],
        cwd=caller,
        capture_output=True,
        text=True,
        check=False,
    )


def test_haskell_ci_checks_compilation_and_the_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    caller = tmp_path / "caller with spaces"
    shutil.copytree(FIXTURE, caller)
    config = tmp_path / "cabal.config"
    config.write_text("store-dir: " + str(tmp_path / "store") + "\n")
    monkeypatch.setenv("CABAL_CONFIG", str(config))

    result = run_recipe(caller, "test-ci")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "executable-contract: PASS" in result.stdout

    main = caller / "app" / "Main.hs"
    original = main.read_text()
    main.write_text(original.replace('putStrLn "fixture output"', "putStrLn (1 :: Int)"))
    result = run_recipe(caller, "_cabal-build", "exe:qc-haskell-fixture")
    assert result.returncode != 0
    assert "Couldn't match" in result.stdout + result.stderr

    main.write_text(original.replace("fixture output", "wrong output"))
    result = run_recipe(caller, "test-ci")
    assert result.returncode != 0
    assert "unexpected executable output" in result.stdout + result.stderr


def test_haskell_lint_checks_selected_file_without_caller_config(tmp_path: Path) -> None:
    (tmp_path / ".hlint.yaml").write_text('- ignore: {name: "Use null"}\n')
    path = tmp_path / "Lint Example.hs"
    path.write_text("module LintExample where\nempty :: [Int] -> Bool\nempty xs = xs == []\n")
    syntax_only = run_recipe(tmp_path, "check-file", path.name)
    assert syntax_only.returncode == 0, syntax_only.stdout + syntax_only.stderr
    result = run_recipe(tmp_path, "_hlint", path.name)
    assert result.returncode != 0
    assert "Lint Example.hs" in result.stdout
    assert "Use null" in result.stdout

    path.write_text("module LintExample where\nempty :: [Int] -> Bool\nempty = null\n")
    result = run_recipe(tmp_path, "_hlint", path.name)
    assert result.returncode == 0, result.stdout + result.stderr

    path.write_text("module LintExample where\nempty = )\n")
    broken = run_recipe(tmp_path, "check-file", path.name)
    assert broken.returncode == 1
    assert "Lint Example.hs:2:9: Parse error:" in broken.stderr

    for targets in ((".",), ("Missing.hs",), (path.name, path.name)):
        result = run_recipe(tmp_path, "check-file", *targets)
        assert result.returncode != 0
