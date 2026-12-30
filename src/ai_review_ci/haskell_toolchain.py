"""Enforce the central Haskell development toolchain contract."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

REQUIRED = {
    "stack": ("--version",),
    "ghc": ("--numeric-version",),
    "ghc-pkg": ("check",),
    "hlint": ("--version",),
    "ormolu": ("--version",),
    "haskell-language-server-wrapper": ("--version",),
    "ghcid": ("--version",),
    "ctags": ("--version",),
}


def check_command(name: str, argv: tuple[str, ...], timeout: float = 15) -> str:
    executable = shutil.which(name)
    if executable is None:
        raise RuntimeError(f"required Haskell tool missing: {name}")
    try:
        result = subprocess.run([executable, *argv], capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"{name} could not run: {error}") from error
    if result.returncode:
        raise RuntimeError(f"{name} exited {result.returncode}: {(result.stderr or result.stdout)[-1200:]}")
    return (result.stdout + result.stderr).strip()


def check_stack_resolver(root: Path) -> None:
    stack_yaml = root / "stack.yaml"
    if not stack_yaml.is_file():
        raise RuntimeError("Haskell projects must provide a pinned stack.yaml")
    content = stack_yaml.read_text(encoding="utf-8")
    declarations = re.findall(r"(?m)^resolver:[^\n]*$", content)
    pinned = re.fullmatch(
        r"resolver:[ \t]*(?:lts-[0-9]+\.[0-9]+|nightly-[0-9]{4}-[0-9]{2}-[0-9]{2}|ghc-[0-9]+\.[0-9]+\.[0-9]+)[ \t]*",
        declarations[0],
    ) if len(declarations) == 1 else None
    if pinned is None:
        raise RuntimeError("stack.yaml must pin exactly one explicit resolver, not a floating alias")


def check_toolchain(root: Path) -> dict[str, str]:
    check_stack_resolver(root)
    versions: dict[str, str] = {}
    failures: list[str] = []
    for name, args in REQUIRED.items():
        try:
            versions[name] = check_command(name, args)
        except RuntimeError as error:
            failures.append(str(error))
    if "ctags" in versions and "Universal Ctags" not in versions["ctags"]:
        failures.append("ctags must be Universal Ctags, not Exuberant Ctags")
    if not failures:
        try:
            check_command("ghc", ("-e", "(1 + 1 :: Int)"))
            check_command("ghc-pkg", ("field", "base", "import-dirs"))
        except RuntimeError as error:
            failures.append(str(error))
    if failures:
        raise RuntimeError("Haskell toolchain contract failed:\n" + "\n".join(failures))
    return versions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        versions = check_toolchain(args.root)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    for name, version in versions.items():
        print(f"{name}: {version.splitlines()[0] if version else 'ok'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
