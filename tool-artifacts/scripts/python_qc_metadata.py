from __future__ import annotations

import json
import sys
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import cast


def _load_pyproject(project_root: Path) -> dict[str, object]:
    pyproject_path = project_root / "pyproject.toml"
    if not pyproject_path.is_file():
        raise SystemExit(
            f"ERROR: no pyproject.toml at {pyproject_path.resolve()} — QC reads project metadata from it.\n"
            "       Create a minimal one:\n"
            "         [project]\n"
            '         name = "<project-name>"\n'
            '         version = "0.0.1"\n'
            '         requires-python = ">=3.14"\n'
        )
    raw_config = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    return cast("dict[str, object]", raw_config)


def _optional_table(
    parent: dict[str, object],
    key: str,
    qualified_name: str,
) -> dict[str, object]:
    value = parent.get(key)
    if value is None:
        return {}
    assert isinstance(value, dict), f"{qualified_name} must be a TOML table"
    return cast("dict[str, object]", value)


def _required_list(
    parent: dict[str, object],
    key: str,
    qualified_name: str,
) -> list[object]:
    value = parent[key]
    assert isinstance(value, list), f"{qualified_name} must be a TOML array"
    return value


def _string_list(value: object, qualified_name: str) -> list[str]:
    assert isinstance(value, list), f"{qualified_name} must be a TOML array"
    strings: list[str] = []
    for index, item in enumerate(value):
        assert isinstance(item, str) and item, f"{qualified_name}[{index}] must be a non-empty string"
        strings.append(item)
    return strings


def _source_modules(source_root: Path) -> list[str]:
    if not source_root.exists():
        return []

    modules: list[str] = []
    for child in sorted(source_root.iterdir()):
        if child.name.startswith("."):
            continue
        if child.is_dir() and any(child.rglob("*.py")):
            modules.append(child.name)
        elif child.is_file() and child.suffix == ".py" and child.stem != "__init__":
            modules.append(child.stem)
    return modules


def _hatch_wheel_packages(pyproject: dict[str, object]) -> list[str]:
    tool = _optional_table(pyproject, "tool", "tool")
    hatch = _optional_table(tool, "hatch", "tool.hatch")
    build = _optional_table(hatch, "build", "tool.hatch.build")
    targets = _optional_table(build, "targets", "tool.hatch.build.targets")
    wheel = _optional_table(targets, "wheel", "tool.hatch.build.targets.wheel")
    packages = wheel.get("packages")
    if packages is None:
        return []

    package_paths = _string_list(packages, "tool.hatch.build.targets.wheel.packages")
    return [Path(package_path).name for package_path in package_paths]


def _setuptools_explicit_packages(pyproject: dict[str, object]) -> list[str]:
    """Collapse explicitly declared dotted setuptools package names to their roots."""
    tool = _optional_table(pyproject, "tool", "tool")
    setuptools = _optional_table(tool, "setuptools", "tool.setuptools")
    packages = setuptools.get("packages")
    if not isinstance(packages, list):
        return []
    names = _string_list(packages, "tool.setuptools.packages")
    return [name.split(".")[0] for name in names]


def _setuptools_package_roots(project_root: Path, pyproject: dict[str, object]) -> list[Path]:
    """Resolve source roots; explicit package lists declare names, not roots."""
    tool = _optional_table(pyproject, "tool", "tool")
    setuptools = _optional_table(tool, "setuptools", "tool.setuptools")
    mapping = _optional_table(setuptools, "package-dir", "tool.setuptools.package-dir")
    roots = []
    if "" in mapping:
        root = mapping[""]
        assert isinstance(root, str) and root, "package-dir root must be a non-empty path"
        roots.append(project_root / root)
    if isinstance(setuptools.get("packages"), list):
        return roots
    packages = _optional_table(setuptools, "packages", "tool.setuptools.packages")
    find = _optional_table(packages, "find", "tool.setuptools.packages.find")
    where = find.get("where")
    if where is not None:
        roots.extend(project_root / path for path in _string_list(where, "tool.setuptools.packages.find.where"))
    return roots


def package_source_roots(project_root: Path) -> list[Path]:
    project_root = project_root.resolve()
    metadata = _load_pyproject(project_root)
    tool = _optional_table(metadata, "tool", "tool")
    hatch = _optional_table(tool, "hatch", "tool.hatch")
    build = _optional_table(hatch, "build", "tool.hatch.build")
    targets = _optional_table(build, "targets", "tool.hatch.build.targets")
    wheel = _optional_table(targets, "wheel", "tool.hatch.build.targets.wheel")
    roots = [project_root]
    if (project_root / "src").is_dir():
        roots.append(project_root / "src")
    roots.extend(_setuptools_package_roots(project_root, metadata))
    if "packages" in wheel:
        roots.extend(project_root / Path(path).parent for path in _string_list(wheel["packages"], "tool.hatch.build.targets.wheel.packages"))
    resolved = list(dict.fromkeys(root.resolve() for root in roots))
    for root in resolved:
        assert root.is_relative_to(project_root) and root.is_dir(), f"invalid package source root: {root}"
    return resolved


def named_package_directories(project_root: Path) -> dict[Path, Path]:
    project_root = project_root.resolve()
    tool = _optional_table(_load_pyproject(project_root), "tool", "tool")
    setuptools = _optional_table(tool, "setuptools", "tool.setuptools")
    mapping = _optional_table(setuptools, "package-dir", "tool.setuptools.package-dir")
    result: dict[Path, Path] = {}
    for name, value in mapping.items():
        if not name:
            continue
        assert all(part.isidentifier() for part in name.split(".")), f"invalid package name: {name}"
        assert isinstance(value, str) and value, f"invalid package directory for {name}"
        source = (project_root / value).resolve()
        assert source.is_relative_to(project_root) and source.is_dir(), f"invalid package directory: {source}"
        relative = source.relative_to(project_root)
        assert relative not in result, f"multiple packages use {source}"
        result[relative] = Path(*name.split("."))
    return result


def relocate_named_packages(project_root: Path, snapshot: Path, targets: list[str]) -> list[str]:
    mapping = named_package_directories(project_root)
    if not mapping:
        return targets
    logical_root = Path(".qc-package-dirs")
    assert not (snapshot / logical_root).exists(), "package staging directory collides with project"
    roots = sorted(mapping, key=lambda root: len(root.parts), reverse=True)

    def destination(path: Path) -> Path:
        for root in roots:
            if path.is_relative_to(root):
                return logical_root / mapping[root] / path.relative_to(root)
        return path

    files = [path for path in snapshot.rglob("*") if path.is_file() and path.suffix in (".py", ".pyi")]
    (snapshot / logical_root).mkdir()
    for source in files:
        relative = source.relative_to(snapshot)
        target = snapshot / destination(relative)
        if target != source:
            assert not target.exists(), f"package module collision: {target}"
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
    return [str(destination(Path(target))) for target in targets]


def _setuptools_py_modules(pyproject: dict[str, object]) -> list[str]:
    tool = _optional_table(pyproject, "tool", "tool")
    setuptools = _optional_table(tool, "setuptools", "tool.setuptools")
    py_modules = setuptools.get("py-modules")
    if py_modules is None:
        return []
    return _string_list(py_modules, "tool.setuptools.py-modules")


def first_party_modules(project_root: Path) -> list[str]:
    pyproject = _load_pyproject(project_root)
    modules: list[str] = []
    modules.extend(_source_modules(project_root / "src"))
    for package_root in _setuptools_package_roots(project_root, pyproject):
        modules.extend(_source_modules(package_root))
    modules.extend(_setuptools_explicit_packages(pyproject))
    modules.extend(_hatch_wheel_packages(pyproject))
    modules.extend(_setuptools_py_modules(pyproject))
    return list(dict.fromkeys(modules))


def _candidate_source_roots(project_root: Path, pyproject: dict[str, object]) -> list[Path]:
    roots = [
        project_root / "src",
        *_setuptools_package_roots(project_root, pyproject),
        project_root,
    ]
    return list(dict.fromkeys(roots))


def _first_party_packages(project_root: Path, modules: list[str]) -> list[str]:
    """The subset of first-party modules that are packages (have __init__.py).

    import-linter hard-rejects single-file modules in root_packages (#249),
    so only true packages are lintable.
    """
    pyproject = _load_pyproject(project_root)
    roots = _candidate_source_roots(project_root, pyproject)
    return [m for m in modules if any((root / m / "__init__.py").is_file() for root in roots)]


def first_party_source_roots(project_root: Path) -> list[str]:
    pyproject = _load_pyproject(project_root)
    packages = _first_party_packages(project_root, first_party_modules(project_root))
    roots = _candidate_source_roots(project_root, pyproject)
    return [
        str(root.resolve())
        for root in roots
        if any((root / package / "__init__.py").is_file() for package in packages)
    ]


def import_linter_config(project_root: Path) -> str | None:
    """import-linter config over first-party packages; None when layering is vacuous (#249)."""
    modules = first_party_modules(project_root)
    assert modules, "import-linter: no first-party modules discovered"
    packages = _first_party_packages(project_root, modules)
    if len(packages) < 2:
        return None

    return "\n".join(
        [
            "[tool.importlinter]",
            f"root_packages = {json.dumps(packages)}",
            "",
            "[[tool.importlinter.contracts]]",
            'name = "First-party packages are independent"',
            'type = "independence"',
            f"modules = {json.dumps(packages)}",
            "",
        ]
    )


def sage_plugin_packages(project_root: Path) -> list[str]:
    pyproject = _load_pyproject(project_root)
    tool = _optional_table(pyproject, "tool", "tool")
    plugin = _optional_table(tool, "sage-mypy-category-plugin", "tool.sage-mypy-category-plugin")
    return _string_list(plugin.get("packages", []), "tool.sage-mypy-category-plugin.packages")


def dependency_group_requirements(project_root: Path) -> list[str]:
    pyproject = _load_pyproject(project_root)
    tool = pyproject.get("tool", {})
    uv = tool.get("uv", {}) if isinstance(tool, dict) else {}
    sources = uv.get("sources", {}) if isinstance(uv, dict) else {}
    workspace = uv.get("workspace", {}) if isinstance(uv, dict) else {}
    members = workspace.get("members", ()) if isinstance(workspace, dict) else ()
    workspace_projects: dict[str, Path] = {}
    if isinstance(members, list):
        for member in members:
            if not isinstance(member, str):
                continue
            member_root = project_root / member
            member_pyproject = _load_pyproject(member_root)
            project = member_pyproject.get("project", {})
            name = project.get("name") if isinstance(project, dict) else None
            if isinstance(name, str) and name:
                workspace_projects[name.replace("_", "-").lower()] = member_root

    def resolve_workspace_requirement(requirement: str) -> str:
        name = requirement.split(";", 1)[0].strip()
        for separator in (" @ ", "[", "<", ">", "=", "!", "~"):
            if separator in name:
                name = name.split(separator, 1)[0].strip()
        normalized = name.replace("_", "-").lower()
        source = sources.get(name, sources.get(normalized)) if isinstance(sources, dict) else None
        if not (isinstance(source, dict) and source.get("workspace") is True):
            return requirement
        member_root = workspace_projects.get(normalized)
        if member_root is None:
            raise AssertionError(f"workspace source {name!r} has no matching project member")
        return f"{name} @ {member_root.resolve().as_uri()}"

    groups = pyproject.get("dependency-groups")
    if groups is None:
        return []
    assert isinstance(groups, dict), "dependency-groups must be a TOML table"
    dependency_groups = cast("dict[str, object]", groups)

    def collect(group_name: str, stack: tuple[str, ...]) -> list[str]:
        assert group_name not in stack, f"dependency-groups contains an include cycle at {group_name}"
        group = _required_list(
            dependency_groups,
            group_name,
            f"dependency-groups.{group_name}",
        )
        requirements: list[str] = []
        for index, item in enumerate(group):
            if isinstance(item, str):
                assert item, f"dependency-groups.{group_name}[{index}] must be non-empty"
                requirements.append(resolve_workspace_requirement(item))
            elif isinstance(item, dict):
                include = cast("dict[str, object]", item)
                assert set(include) == {"include-group"}, f"dependency-groups.{group_name}[{index}] must be an include-group table"
                include_group = include["include-group"]
                assert isinstance(include_group, str) and include_group, f"dependency-groups.{group_name}[{index}].include-group must be a non-empty string"
                requirements.extend(collect(include_group, (*stack, group_name)))
            else:
                raise AssertionError(f"dependency-groups.{group_name}[{index}] must be a requirement string or include-group table")
        return requirements

    requirements: list[str] = []
    for group_name in sorted(dependency_groups):
        requirements.extend(collect(group_name, ()))
    return list(dict.fromkeys(requirements))


def _has_pep723_script_metadata(path: Path) -> bool:
    lines = path.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.strip() != "# /// script":
            continue
        for metadata_line in lines[index + 1 :]:
            if metadata_line.strip() == "# ///":
                return True
        raise AssertionError(f"{path} has an unterminated PEP 723 script metadata block")
    return False


def _pep723_metadata(path: Path) -> dict[str, object] | None:
    lines = path.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.strip() != "# /// script":
            continue
        block: list[str] = []
        for metadata_line in lines[index + 1 :]:
            if metadata_line.strip() == "# ///":
                raw = "\n".join(block)
                return cast("dict[str, object]", tomllib.loads(raw)) if raw else {}
            if not metadata_line.startswith("#"):
                raise AssertionError(f"{path} has a malformed PEP 723 script metadata line")
            block.append(metadata_line[1:].removeprefix(" "))
        raise AssertionError(f"{path} has an unterminated PEP 723 script metadata block")
    return None


def pep723_scripts(paths: list[str]) -> list[str]:
    return [path for path in paths if _has_pep723_script_metadata(Path(path))]


def pep723_requirements(paths: list[str]) -> list[str]:
    requirements: list[str] = []
    for path in paths:
        metadata = _pep723_metadata(Path(path))
        if metadata is None:
            continue
        dependencies: object = []
        if "dependencies" in metadata:
            dependencies = metadata["dependencies"]
        requirements.extend(_string_list(dependencies, f"{path} dependencies"))
    return list(dict.fromkeys(requirements))


def _print_lines(values: Iterable[str]) -> None:
    for value in values:
        print(value)


def main() -> None:
    assert len(sys.argv) >= 3
    command = sys.argv[1]
    if command == "first-party-modules":
        assert len(sys.argv) == 3
        _print_lines(first_party_modules(Path(sys.argv[2])))
    elif command == "package-source-roots":
        assert len(sys.argv) == 3
        project = Path(sys.argv[2]).resolve()
        _print_lines(str(root.relative_to(project)) for root in package_source_roots(project))
    elif command == "relocate-named-packages":
        assert len(sys.argv) >= 4
        _print_lines(relocate_named_packages(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:]))
    elif command == "first-party-source-roots":
        assert len(sys.argv) == 3
        _print_lines(first_party_source_roots(Path(sys.argv[2])))
    elif command == "import-linter-config":
        assert len(sys.argv) == 3
        config = import_linter_config(Path(sys.argv[2]))
        if config is None:
            print(
                "import-linter: fewer than two first-party packages — package independence is vacuous.",
                file=sys.stderr,
            )
            raise SystemExit(3)
        print(config, end="")
    elif command == "sage-plugin-packages":
        assert len(sys.argv) == 3
        _print_lines(sage_plugin_packages(Path(sys.argv[2])))
    elif command == "dependency-group-requirements":
        assert len(sys.argv) == 3
        _print_lines(dependency_group_requirements(Path(sys.argv[2])))
    elif command == "pep723-scripts":
        _print_lines(pep723_scripts(sys.argv[2:]))
    elif command == "pep723-requirements":
        _print_lines(pep723_requirements(sys.argv[2:]))
    else:
        raise AssertionError(f"unknown command: {command}")


if __name__ == "__main__":
    main()
