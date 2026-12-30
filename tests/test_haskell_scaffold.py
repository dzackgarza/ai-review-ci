from pathlib import Path

from ai_review_ci.install import _scaffold_text


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / 'src/ai_review_ci/scaffolds/haskell'


def test_haskell_scaffold_is_a_complete_tasty_stack_example() -> None:
    assert (TEMPLATE / 'stack.yaml').exists()
    manifest = (TEMPLATE / 'package.yaml').read_text()
    for package in ('tasty', 'tasty-hunit', 'tasty-hedgehog', 'tasty-quickcheck', 'tasty-golden', 'tasty-smallcheck', 'hedgehog', 'QuickCheck'):
        assert package in manifest
    assert 'main: Spec.hs' in manifest
    main = (TEMPLATE / 'test/Spec.hs').read_text()
    assert 'defaultMain' in main
    assert 'PlanSpec.tests' in main
    assert 'testGroup "PlanSpec"' in (TEMPLATE / 'test/PlanSpec.hs').read_text()
    assert 'ai-haskell-focus --file' in _scaffold_text('haskell', 'justfile')


def test_install_haskell_scaffold_creates_tasty_project_without_overwriting(tmp_path: Path) -> None:
    from ai_review_ci.install import _write_scaffold

    target = tmp_path / 'example-haskell'
    target.mkdir()
    (target / '.git').mkdir()
    _write_scaffold(target, 'haskell')
    assert (target / 'test/PlanSpec.hs').is_file()
    assert 'name: example-haskell' in (target / 'package.yaml').read_text()
    assert 'example-haskell' in (target / 'package.yaml').read_text()
    assert (target / 'justfile').is_file()
    import pytest
    with pytest.raises(SystemExit):
        _write_scaffold(target, 'haskell')


def test_invalid_haskell_package_name_leaves_no_partial_scaffold(tmp_path: Path) -> None:
    from ai_review_ci.install import _write_scaffold
    import pytest

    target = tmp_path / '---'
    target.mkdir()
    (target / '.git').mkdir()
    with pytest.raises(SystemExit):
        _write_scaffold(target, 'haskell')
    assert not (target / 'justfile').exists()
    assert not (target / 'stack.yaml').exists()
