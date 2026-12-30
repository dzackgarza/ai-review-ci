"""Copy a justfile into a fixture together with the justfiles that it imports."""

import re
import shutil
from pathlib import Path


def copy_with_imports(source: Path, target: Path) -> None:
    """An import path is relative to the file that names it, in the original and in the copy."""
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    for name in re.findall(r'^import "([^"]+)"', source.read_text(), flags=re.MULTILINE):
        copy_with_imports(source.parent / name, target.parent / name)
