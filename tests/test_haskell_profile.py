from pathlib import Path

from ai_review_ci.gates import PROJECT_PROFILES
from ai_review_ci.install import _scaffold_text


def test_haskell_profile_has_a_distinct_stack_project_marker() -> None:
    profile = PROJECT_PROFILES['haskell']
    assert profile.required_paths == ('stack.yaml',)
    assert profile.justfile_names == ('haskell.just',)


def test_haskell_scaffold_delegates_all_tiers() -> None:
    source = _scaffold_text('haskell', 'justfile')
    assert 'ai_review_ci_profile := "haskell"' in source
    for tier in ('test-commit', 'test-push', 'test-ci'):
        assert f'justfiles/haskell.just {tier}' in source


def test_haskell_qc_declares_real_compiler_and_lint_checks() -> None:
    source = (Path(__file__).resolve().parents[1] / 'justfiles/haskell.just').read_text()
    for command in ('stack test', 'stack build', 'hlint', 'ormolu'):
        assert command in source


def test_haskell_ci_skips_unsupported_shared_scanners_by_declared_profile() -> None:
    from importlib.util import module_from_spec, spec_from_file_location
    import sys

    script = Path(__file__).resolve().parents[1] / "scripts/ci-triage.py"
    spec = spec_from_file_location("haskell_ci_triage", script)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    haskell = {check.id for check in module.ci_checks("haskell")}
    python = {check.id for check in module.ci_checks("python")}
    assert {"haskell-tests", "haskell-typecheck", "haskell-hlint", "haskell-format"} <= haskell
    assert {"semgrep", "shared-ast-rules"} <= haskell
    assert {"vibecheck", "ai-slop", "prose-slop", "rust-build-cleanup"}.isdisjoint(haskell)
    assert {"vibecheck", "ai-slop"} <= python
    assert len(module.ci_checks("haskell")) == len(haskell)
