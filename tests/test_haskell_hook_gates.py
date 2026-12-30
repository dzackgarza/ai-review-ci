"""Prove the actual central hook recipes fail closed against a target repository."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest


JUSTFILE = Path(__file__).resolve().parents[1] / 'justfiles/haskell.just'


@pytest.mark.parametrize('tier', ['test-commit', 'test-push'])
def test_haskell_hook_gate_blocks_missing_toolchain(tmp_path: Path, tier: str) -> None:
    (tmp_path / 'stack.yaml').write_text('resolver: lts-22.44\n')
    (tmp_path / '.git').mkdir()
    fake = tmp_path / 'bin'
    fake.mkdir()
    checker = fake / 'python3'
    checker.write_text('#!/bin/sh\necho "required Haskell tool missing: hlint" >&2\nexit 17\n')
    checker.chmod(0o755)
    env = {**os.environ, 'PATH': str(fake) + os.pathsep + os.environ['PATH']}
    result = subprocess.run(['just', '-f', str(JUSTFILE), '-d', str(tmp_path), tier],
                            env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert 'required Haskell tool missing: hlint' in result.stderr
    assert 'shared.just' not in result.stderr
