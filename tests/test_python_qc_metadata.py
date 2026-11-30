"""Behavioral tests for the standalone `python_qc_metadata` QC helper script.

#49 replaced a bespoke ordered-unique accumulator with the standard
`dict.fromkeys` idiom. These tests pin the behavior that mattered — order
preservation with duplicate removal — through the real public functions, so
the idiom swap is proven equivalent rather than asserted.

The script is stdlib-only (no `ai_review_ci` package import), so it loads and
runs directly here.
"""

import importlib.util
import pathlib
import subprocess
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
_SCRIPT = ROOT / "tool-artifacts" / "scripts" / "python_qc_metadata.py"


def _load_module() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("python_qc_metadata", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MOD = _load_module()


def test_first_party_modules_dedupes_preserving_order(tmp_path: pathlib.Path) -> None:
    """The hatch wheel declaration repeats src/alpha; it must be collected only once."""
    (tmp_path / "src" / "alpha").mkdir(parents=True)
    (tmp_path / "src" / "alpha" / "__init__.py").write_text("")
    (tmp_path / "src" / "beta.py").write_text("")
    (tmp_path / "pyproject.toml").write_text(
        "\n".join(
            [
                "[tool.hatch.build.targets.wheel]",
                'packages = ["src/alpha"]',
                "",
            ]
        )
    )

    result = _MOD.first_party_modules(tmp_path)

    assert result == ["alpha", "beta"], result


def test_first_party_modules_accepts_explicit_setuptools_packages_list(tmp_path: pathlib.Path) -> None:
    """Setuptools explicit dotted package names collapse to first-party roots."""
    (tmp_path / "pyproject.toml").write_text(
        "\n".join(
            [
                "[tool.setuptools]",
                'package-dir = { "spam" = "." }',
                'packages = ["spam", "spam.algebra", "spam.forms"]',
                "",
            ]
        )
    )

    result = _MOD.first_party_modules(tmp_path)

    assert result == ["spam"], result


def test_package_source_roots_include_setuptools_package_dir(tmp_path: pathlib.Path) -> None:
    (tmp_path / "lib").mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "\n".join(
            [
                "[tool.setuptools]",
                'package-dir = {"" = "lib"}',
                'packages = ["alpha", "beta"]',
                "",
            ]
        )
    )

    result = _MOD.package_source_roots(tmp_path)

    assert result == [tmp_path.resolve(), (tmp_path / "lib").resolve()]


def test_dependency_group_requirements_dedupes_preserving_order(tmp_path: pathlib.Path) -> None:
    """Included dependency groups preserve first-seen order while deduplicating."""
    (tmp_path / "pyproject.toml").write_text(
        "\n".join(
            [
                "[dependency-groups]",
                'base = ["pytest", "ruff"]',
                'dev = ["pytest", {include-group = "base"}]',
                "",
            ]
        )
    )

    result = _MOD.dependency_group_requirements(tmp_path)

    assert result == ["pytest", "ruff"], result


def test_dependency_group_requirements_resolves_workspace_sources(tmp_path: pathlib.Path) -> None:
    member = tmp_path / "native" / "homotopy-python"
    member.mkdir(parents=True)
    (member / "pyproject.toml").write_text(
        "[project]\nname = \"sage-categories-homotopy\"\nversion = \"0.1.0\"\n"
    )
    (tmp_path / "pyproject.toml").write_text(
        "\n".join(
            [
                "[dependency-groups]",
                'platform = ["sage-categories-homotopy", "juliacall"]',
                "",
                "[tool.uv.sources]",
                'sage-categories-homotopy = { workspace = true }',
                "",
                "[tool.uv.workspace]",
                'members = ["native/homotopy-python"]',
                "",
            ]
        )
    )

    result = _MOD.dependency_group_requirements(tmp_path)

    assert result == [
        f"sage-categories-homotopy @ {member.resolve().as_uri()}",
        "juliacall",
    ]


def test_pep723_requirements_dedupes_preserving_order(tmp_path: pathlib.Path) -> None:
    one = tmp_path / "one.py"
    two = tmp_path / "two.py"
    one.write_text('# /// script\n# dependencies = ["rich", "httpx"]\n# ///\n')
    two.write_text('# /// script\n# dependencies = ["httpx", "typer"]\n# ///\n')

    result = _MOD.pep723_requirements([str(one), str(two)])

    assert result == ["rich", "httpx", "typer"], result


def test_import_linter_config_skips_single_module_projects(tmp_path: pathlib.Path) -> None:
    """Import-linter rejects a module as a root package; package independence is vacuous."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "score.py").write_text("")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')

    assert _MOD.import_linter_config(tmp_path) is None


def test_import_linter_config_skips_single_package(tmp_path: pathlib.Path) -> None:
    (tmp_path / "src" / "alpha").mkdir(parents=True)
    (tmp_path / "src" / "alpha" / "__init__.py").write_text("")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')

    assert _MOD.import_linter_config(tmp_path) is None


def test_import_linter_config_lints_packages_only(tmp_path: pathlib.Path) -> None:
    """Two packages give a nonvacuous contract; the single-file module must be excluded."""
    (tmp_path / "src" / "alpha").mkdir(parents=True)
    (tmp_path / "src" / "alpha" / "__init__.py").write_text("")
    (tmp_path / "src" / "gamma").mkdir()
    (tmp_path / "src" / "gamma" / "__init__.py").write_text("")
    (tmp_path / "src" / "beta.py").write_text("")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')

    config = _MOD.import_linter_config(tmp_path)

    assert config is not None
    assert '"alpha"' in config
    assert '"gamma"' in config
    assert 'type = "independence"' in config
    assert "beta" not in config


def test_first_party_source_roots_selects_package_containers(tmp_path: pathlib.Path) -> None:
    source_root = tmp_path / "src"
    (source_root / "alpha").mkdir(parents=True)
    (source_root / "alpha" / "__init__.py").write_text("")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')

    roots = _MOD.first_party_source_roots(tmp_path)

    assert roots == [str(source_root.resolve())]


def test_sage_plugin_package_cli_reads_declared_packages(tmp_path: pathlib.Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.sage-mypy-category-plugin]\npackages = ["alpha", "beta.gamma"]\n'
    )
    result = subprocess.run(
        [sys.executable, str(_SCRIPT), "sage-plugin-packages", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["alpha", "beta.gamma"]


def test_sage_plugin_package_cli_accepts_absent_optional_table(tmp_path: pathlib.Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')
    result = subprocess.run(
        [sys.executable, str(_SCRIPT), "sage-plugin-packages", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


def test_sage_plugin_package_cli_rejects_invalid_declarations(tmp_path: pathlib.Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.sage-mypy-category-plugin]\npackages = ["alpha", 4]\n'
    )
    result = subprocess.run(
        [sys.executable, str(_SCRIPT), "sage-plugin-packages", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "packages[1] must be a non-empty string" in result.stderr


def test_named_package_dirs_relocate_python_and_stub_modules(tmp_path: pathlib.Path) -> None:
    project = tmp_path / "project"
    snapshot = tmp_path / "snapshot"
    for root in (project, snapshot):
        (root / "source/a/nested").mkdir(parents=True)
        (root / "other").mkdir()
    (project / "pyproject.toml").write_text(
        '[tool.setuptools]\npackages = ["alpha", "alpha.child", "beta"]\n'
        'package-dir = {alpha = "source/a", "alpha.child" = "source/a/nested", beta = "other"}\n'
    )
    paths = ["source/a/__init__.py", "source/a/nested/mod.py", "other/typed.pyi"]
    for path in paths:
        (snapshot / path).write_text(path)
    result = _MOD.relocate_named_packages(project, snapshot, paths)
    assert result == [".qc-package-dirs/alpha/__init__.py", ".qc-package-dirs/alpha/child/mod.py", ".qc-package-dirs/beta/typed.pyi"]
    for source, target in zip(paths, result, strict=True):
        assert not (snapshot / source).exists()
        assert (snapshot / target).read_text() == source
