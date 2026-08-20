from __future__ import annotations

import sys
from pathlib import Path

from sageparse.build import lower_file


def preparse_sources(snapshot_root: Path, relative_sources: list[str]) -> None:
    """Lower Sage sources to ``<source>.sage.py`` inside one snapshot.

    The same lowering as :mod:`lower_sage_sources`, under the naming
    ``sage --preparse`` used: ``foo.sage`` becomes ``foo.sage.py`` beside it,
    rather than ``foo.py``. The gates that compile and run tests expect that
    name; the mypy gate expects the other, so both live here as one call each.

    Called instead of ``sage --preparse`` because the modern Sage CLI
    (``sage.cli``) has no such flag, and neither has ``-python``; the lowering
    itself is unchanged, since both spellings run ``sageparse.build``.
    """
    resolved_root = snapshot_root.resolve()
    for relative_source in relative_sources:
        relative = Path(relative_source)
        assert not relative.is_absolute(), f"Sage source must be relative: {relative}"
        source = (resolved_root / relative).resolve()
        assert source.is_relative_to(resolved_root), (
            f"Sage source must remain inside the snapshot: {relative}"
        )
        assert source.is_file(), f"Sage source does not exist: {source}"
        target = source.with_name(source.name + ".py")
        lower_file(source, target)


def main() -> None:
    if sys.argv[1:] == ["--check"]:
        return
    assert len(sys.argv) >= 3, (
        "usage: preparse_sage_sources.py SNAPSHOT_ROOT RELATIVE_SOURCE [RELATIVE_SOURCE ...]"
    )
    preparse_sources(Path(sys.argv[1]), sys.argv[2:])


if __name__ == "__main__":
    main()
