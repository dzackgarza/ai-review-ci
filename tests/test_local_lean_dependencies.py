"""Where the commit and push checks look for the locked Lean dependencies."""

import json
from pathlib import Path

import pytest

from ai_review_ci.local_lean import Unavailable, pinned_toolchain, require_dependencies
from tests.test_local_feedback import published


def test_dependency_that_only_the_launcher_holds_is_read_through_the_launcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One launcher provides elan and lake into a container. The checkout is a link that only the container resolves."""
    held = tmp_path / "inside/dependency"
    held.mkdir(parents=True)
    published(held, {"Dependency.lean": "def seven : Nat := 7\n"})
    revision = (held / ".git/refs/heads/main").read_text().strip()
    package = tmp_path / "package"
    (package / ".lake/packages").mkdir(parents=True)
    (package / ".lake/packages/dependency").symlink_to("/only-the-launcher-holds/dependency")
    (package / "lean-toolchain").write_text("leanprover/lean4:v4.99.0\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    launcher = tmp_path / "launcher"
    launcher.write_text(
        "#!/bin/sh\n"
        'if [ "${0##*/} $*" = "elan toolchain list" ]; then echo "leanprover/lean4:v4.99.0 (default)"; exit 0; fi\n'
        '[ "${0##*/} $1 $2" = "elan run leanprover/lean4:v4.99.0" ] || exit 2\n'
        f"shift 2\ncd {held.parent}\n"
        'exec "$@"\n'
    )
    launcher.chmod(0o755)
    for name in ("elan", "lake"):
        (tools / name).symlink_to(launcher)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    monkeypatch.setenv("ELAN_HOME", str(tmp_path / "elan"))

    def lock(rev: str) -> None:
        (package / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "dependency", "type": "git", "rev": rev}]}))

    lock(revision)
    require_dependencies(tmp_path, "package")
    lock("0" * 40)
    with pytest.raises(Unavailable, match="dependency is not checked out at the locked revision"):
        require_dependencies(tmp_path, "package")


def test_launcher_that_holds_the_release_comes_before_the_release_in_the_home_of_elan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The host builds through the launcher. A release that a stray run left in the home of Elan cannot see what the launcher prepared."""
    tools = tmp_path / "bin"
    tools.mkdir()
    launcher = tmp_path / "launcher"
    launcher.write_text('#!/bin/sh\n[ "${0##*/} $*" = "elan toolchain list" ] && echo "leanprover/lean4:v4.99.0 (default)"\n')
    launcher.chmod(0o755)
    for name in ("elan", "lake"):
        (tools / name).symlink_to(launcher)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    monkeypatch.setenv("ELAN_HOME", str(tmp_path / "elan"))
    for release in ("v4.99.0", "v4.98.0"):
        programs = tmp_path / f"elan/toolchains/leanprover--lean4---{release}/bin"
        programs.mkdir(parents=True)
        (programs / "lake").write_text("")
    package = tmp_path / "package"
    (package / ".lake/packages").mkdir(parents=True)
    (package / "lean-toolchain").write_text("leanprover/lean4:v4.99.0\n")
    assert pinned_toolchain(package) == str(tools)
    (package / "lean-toolchain").write_text("leanprover/lean4:v4.98.0\n")
    assert pinned_toolchain(package) == str(tmp_path / "elan/toolchains/leanprover--lean4---v4.98.0/bin")
    (package / ".lake/packages/dependency").symlink_to("/only-the-launcher-holds/dependency")
    (package / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "dependency", "type": "git", "rev": "1" * 40}]}))
    with pytest.raises(Unavailable, match="dependency is not checked out at the locked revision"):
        require_dependencies(tmp_path, "package")
