from pathlib import Path
from unittest.mock import patch

import pytest

from ai_review_ci.haskell_toolchain import REQUIRED, check_stack_resolver, check_toolchain


def test_haskell_toolchain_requires_all_standard_tools(tmp_path: Path) -> None:
    (tmp_path / 'stack.yaml').write_text('resolver: lts-22.44\n')
    with patch('ai_review_ci.haskell_toolchain.check_command', return_value='Universal Ctags version') as call:
        assert set(check_toolchain(tmp_path)) == set(REQUIRED)
        invoked = {args.args[0] for args in call.call_args_list}
        assert set(REQUIRED).issubset(invoked)
        assert {'ghc', 'ghc-pkg'}.issubset(invoked)


def test_missing_tool_fails_entire_contract(tmp_path: Path) -> None:
    (tmp_path / 'stack.yaml').write_text('resolver: lts-22.44\n')
    def run(name: str, *args: object) -> str:
        if name == 'ghcid':
            raise RuntimeError('required Haskell tool missing: ghcid')
        return 'Universal Ctags version'
    with patch('ai_review_ci.haskell_toolchain.check_command', side_effect=run):
        with pytest.raises(RuntimeError, match='ghcid'):
            check_toolchain(tmp_path)


@pytest.mark.parametrize('resolver', ['resolver: lts', 'resolver: nightly', 'resolver: ghc-9.6', ''])
def test_floating_resolvers_rejected(tmp_path: Path, resolver: str) -> None:
    (tmp_path / 'stack.yaml').write_text(resolver + '\n')
    with pytest.raises(RuntimeError, match='pin'):
        check_stack_resolver(tmp_path)


def test_pinned_resolver_accepted(tmp_path: Path) -> None:
    (tmp_path / 'stack.yaml').write_text('resolver: lts-22.44\n')
    check_stack_resolver(tmp_path)


def test_exuberant_ctags_is_rejected(tmp_path: Path) -> None:
    (tmp_path / 'stack.yaml').write_text('resolver: lts-22.44\n')
    with patch('ai_review_ci.haskell_toolchain.check_command', return_value='Exuberant Ctags 5.8'):
        with pytest.raises(RuntimeError, match='Universal Ctags'):
            check_toolchain(tmp_path)


def test_duplicate_resolver_declarations_are_rejected(tmp_path: Path) -> None:
    (tmp_path / 'stack.yaml').write_text('resolver: lts-22.44\nresolver: nightly\n')
    with pytest.raises(RuntimeError, match='pin'):
        check_stack_resolver(tmp_path)
