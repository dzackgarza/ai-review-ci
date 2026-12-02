#!/usr/bin/env python3
"""Gate aislop diagnostics, optionally against a PR base revision."""

from __future__ import annotations

import argparse
import ast
import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import tomli_w
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def _relative_path(path_value: str, root: Path) -> str:
    path = Path(path_value)
    if not path.is_absolute():
        return path_value
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path_value


def _normalized_diagnostics(payload: dict[str, Any], root: Path) -> list[dict[str, Any]]:
    diagnostics = payload.get("diagnostics", [])
    if not isinstance(diagnostics, list):
        return []
    normalized = []
    for diagnostic in diagnostics:
        if not isinstance(diagnostic, dict):
            continue
        item = dict(diagnostic)
        path_value = item.get("filePath")
        if isinstance(path_value, str):
            item["filePath"] = _relative_path(path_value, root)
        normalized.append(item)
    return normalized


def _python_import_source(diagnostic: dict[str, Any], root: Path) -> tuple[Path, str] | None:
    if diagnostic.get("rule") != "ai-slop/hallucinated-import":
        return None
    match = re.fullmatch(
        r'Imports "([A-Za-z_][A-Za-z_0-9]*)" but it\'s not declared in requirements files, pyproject.toml, or Pipfile and isn\'t Python stdlib',
        str(diagnostic.get("message", "")),
    )
    path_value = diagnostic.get("filePath")
    line = diagnostic.get("line")
    if match is None or not isinstance(path_value, str) or not isinstance(line, int):
        return None
    path = (root / path_value).resolve()
    if path.suffix != ".py" or not path.is_relative_to(root.resolve()) or not path.is_file():
        return None
    module = match.group(1)
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and node.lineno <= line <= (node.end_lineno or node.lineno):
            if any(alias.name.split(".")[0] == module for alias in node.names):
                return path, module
        if isinstance(node, ast.ImportFrom) and node.lineno <= line <= (node.end_lineno or node.lineno):
            if node.level == 0 and node.module is not None and node.module.split(".")[0] == module:
                return path, module
    return None


def _dependency_manifest(path: Path, root: Path) -> Path | None:
    if re.search(rb"(?m)^# /// script\s*$", path.read_bytes()):
        return None
    directory = path.parent
    while directory.is_relative_to(root):
        manifest = directory / "pyproject.toml"
        if manifest.is_file():
            return manifest if manifest.resolve().is_relative_to(root) else None
        if (directory / "Pipfile").exists() or any(directory.glob("requirements*.txt")):
            return None
        if directory == root:
            break
        directory = directory.parent
    return None


def _hatch_feature_requirements(
    project_name: str, features: dict[str, list[str]], feature: str, ancestors: frozenset[str] = frozenset()
) -> list[str]:
    feature = canonicalize_name(feature)
    if feature in ancestors:
        raise ValueError(f"Circular Hatch feature inheritance: {feature}")
    if feature not in features:
        raise ValueError(f"Unknown Hatch feature: {feature}")
    requirements = []
    for value in features[feature]:
        requirement = Requirement(value)
        if canonicalize_name(requirement.name) == project_name:
            for inherited in sorted(requirement.extras):
                requirements.extend(_hatch_feature_requirements(project_name, features, inherited, ancestors | {feature}))
        else:
            requirements.append(value)
    return requirements


def _hatch_env_enabled(name: str) -> bool:
    return os.environ.get(name) in {"1", "true"}


def _import_environments(path: Path, manifest: Path) -> tuple[tuple[str, ...] | None, ...]:
    metadata = tomllib.loads(manifest.read_text(encoding="utf-8"))
    build_system = metadata.get("build-system", {})
    if build_system.get("build-backend") != "hatchling.build":
        return (None,)
    hatch = metadata.get("tool", {}).get("hatch", {})
    hatch_file = manifest.parent / "hatch.toml"
    if hatch_file.is_file():
        hatch = hatch | tomllib.loads(hatch_file.read_text(encoding="utf-8"))
    build = hatch.get("build", {})
    project = metadata.get("project", {})
    features = {canonicalize_name(name): requirements for name, requirements in project.get("optional-dependencies", {}).items()}
    environments = []
    if _hatch_env_enabled("HATCH_BUILD_NO_HOOKS"):
        return (None,)
    for target_name in ("wheel", "sdist"):
        target = build.get("targets", {}).get(target_name, {})
        hooks = {
            name: config
            for name, config in (build.get("hooks", {}) | target.get("hooks", {})).items()
            if (_hatch_env_enabled("HATCH_BUILD_HOOKS_ENABLE")
                or config.get("enable-by-default", True)
                or _hatch_env_enabled(f"HATCH_BUILD_HOOK_ENABLE_{name.upper()}")
            )
        }
        custom = hooks.get("custom")
        if custom is None:
            continue
        script = custom.get("path", "hatch_build.py")
        if not isinstance(script, str) or not script or (manifest.parent / script).resolve() != path:
            continue
        requirements = [
            *build_system["requires"],
            *build.get("dependencies", []),
            *target.get("dependencies", []),
        ]
        if target.get("require-runtime-dependencies", build.get("require-runtime-dependencies", False)) or any(
            config.get("require-runtime-dependencies", False) for config in hooks.values()
        ):
            requirements.extend(project.get("dependencies", []))
        requested_features = [
            *target.get("require-runtime-features", build.get("require-runtime-features", [])),
        ]
        for config in hooks.values():
            requirements.extend(config.get("dependencies", []))
            requested_features.extend(config.get("require-runtime-features", []))
        for feature in requested_features:
            requirements.extend(_hatch_feature_requirements(canonicalize_name(project["name"]), features, feature))
        environments.append(tuple(sorted(set(requirements))))
    return tuple(dict.fromkeys(environments)) or (None,)


def _uv_output(command: list[str], directory: Path) -> str:
    execution = subprocess.run(command, cwd=directory, capture_output=True, text=True, check=False, timeout=180)
    if execution.returncode != 0:
        raise ValueError(execution.stderr)
    return execution.stdout


def _uv_build_sources(manifest: Path, uv_config: dict[str, Any]) -> dict[str, Any]:
    root = Path(_uv_output(["uv", "workspace", "dir"], manifest.parent).strip())
    root_config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")).get("tool", {}).get("uv", {})
    sources = {
        canonicalize_name(name): (root, value)
        for name, value in root_config.get("sources", {}).items()
    } | {
        canonicalize_name(name): (manifest.parent, value)
        for name, value in uv_config.get("sources", {}).items()
    }
    rebased = {}
    for name, (directory, value) in sources.items():
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if "path" in entry:
                entry["path"] = str((directory / entry["path"]).resolve())
            elif entry.get("workspace") is True:
                member = _uv_output(["uv", "workspace", "dir", "--package", name], manifest.parent).strip()
                del entry["workspace"]
                entry["path"] = member
        rebased[name] = entries if isinstance(value, list) else entries[0]
    return rebased


def _mapped_build_ownership(manifest: Path, active: list[Requirement], sources: dict[str, Any], probe: str) -> str:
    with tempfile.TemporaryDirectory(prefix="aislop-build-") as directory:
        scratch = Path(directory)
        config = scratch / "pyproject.toml"
        config.write_bytes(tomli_w.dumps({
            "project": {"name": "aislop-build-ownership-probe", "version": "0.0.0", "dependencies": [str(requirement) for requirement in active]},
            "tool": {"uv": {"sources": sources}},
        }).encode("utf-8"))
        environment = scratch / "env"
        _uv_output(["uv", "venv", "--python", "3.14", str(environment)], manifest.parent)
        python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        _uv_output(["uv", "pip", "install", "--python", str(python), "--no-editable", "--project", str(manifest.parent), "-r", str(config)], manifest.parent)
        return _uv_output([str(python), "-I", "-c", probe], manifest.parent)


def _installed_direct_owners(manifest: Path, build_requirements: tuple[str, ...] | None) -> dict[str, list[str]]:
    try:
        metadata = tomllib.loads(manifest.read_text(encoding="utf-8"))
        project = metadata.get("project", {})
        uv_config = metadata.get("tool", {}).get("uv", {})
        declared = build_requirements if build_requirements is not None else project.get("dependencies", [])
        requirements = [Requirement(value) for value in declared]
        active = [requirement for requirement in requirements if requirement.marker is None or requirement.marker.evaluate()]
        if not active:
            return {}
        direct = {canonicalize_name(requirement.name) for requirement in active}
        probe = (
            "import json; from importlib.metadata import packages_distributions; "
            "from importlib.util import find_spec; "
            "print(json.dumps({name: owners for name, owners in packages_distributions().items() "
            "if name.isidentifier() and find_spec(name) is not None}))"
        )
        sources = _uv_build_sources(manifest, uv_config) if build_requirements is not None else {}
        if sources:
            output = _mapped_build_ownership(manifest, active, sources, probe)
        else:
            command = ["uv", "run", "--isolated", "--python", "3.14"]
            if build_requirements is None and (manifest.parent / "uv.lock").is_file():
                command.extend(["--project", str(manifest.parent), "--locked", "--no-dev", "--no-editable"])
            else:
                if build_requirements is None and (uv_config.get("sources") or uv_config.get("workspace")):
                    return {}
                command.append("--no-project")
                for requirement in active:
                    command.append(f"--with={requirement}")
            command.extend(["python", "-I", "-c", probe])
            output = _uv_output(command, manifest.parent)
        ownership = json.loads(output)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"ERROR: could not establish installed import ownership in {manifest}: {exc}") from exc
    return {
        module: matching
        for module, distributions in ownership.items()
        if (matching := sorted(distribution for distribution in distributions if canonicalize_name(distribution) in direct))
    }


def _reconcile_python_imports(diagnostics: list[dict[str, Any]], root: Path) -> list[dict[str, Any]]:
    root = root.resolve()
    ownership_by_manifest: dict[tuple[Path, tuple[str, ...] | None], dict[str, list[str]]] = {}
    remaining = []
    for diagnostic in diagnostics:
        source = _python_import_source(diagnostic, root)
        if source is None:
            remaining.append(diagnostic)
            continue
        path, module = source
        if module in sys.stdlib_module_names:
            print(f"aislop: verified {path.relative_to(root)}:{diagnostic['line']} import {module} in Python standard library.")
            continue
        manifest = _dependency_manifest(path, root)
        if manifest is None:
            remaining.append(diagnostic)
            continue
        owners_by_environment = []
        for build_requirements in _import_environments(path, manifest):
            key = (manifest, build_requirements)
            if key not in ownership_by_manifest:
                ownership_by_manifest[key] = _installed_direct_owners(manifest, build_requirements)
            owners_by_environment.append(set(ownership_by_manifest[key].get(module, [])))
        owners = sorted(set.intersection(*owners_by_environment))
        if owners:
            print(f"aislop: verified {path.relative_to(root)}:{diagnostic['line']} import {module} owned by directly declared distribution(s): {', '.join(owners)}.")
        else:
            remaining.append(diagnostic)
    return remaining


def _signature(diagnostic: dict[str, Any]) -> str:
    """Identify a finding independently of unrelated source line shifts."""
    return "\0".join(
        [
            str(diagnostic.get("rule", "")),
            str(diagnostic.get("filePath", "")),
            str(diagnostic.get("message", "")).strip(),
        ]
    )


def _signatures(diagnostics: list[dict[str, Any]]) -> collections.Counter[str]:
    return collections.Counter(_signature(diagnostic) for diagnostic in diagnostics)


def _errors(diagnostics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [diagnostic for diagnostic in diagnostics if diagnostic.get("severity") == "error"]


def _warnings(diagnostics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [diagnostic for diagnostic in diagnostics if diagnostic.get("severity") == "warning"]


def _print_diagnostic(diagnostic: dict[str, Any]) -> None:
    print(
        "  {file}:{line} [{rule}] {message}".format(
            file=diagnostic.get("filePath", ""),
            line=diagnostic.get("line", ""),
            rule=diagnostic.get("rule", ""),
            message=diagnostic.get("message", ""),
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--head-json", type=Path, required=True)
    parser.add_argument("--head-root", type=Path, required=True)
    parser.add_argument("--base-json", type=Path)
    parser.add_argument("--base-root", type=Path)
    args = parser.parse_args()

    head_payload = json.loads(args.head_json.read_text())
    head_diagnostics = _reconcile_python_imports(_normalized_diagnostics(head_payload, args.head_root), args.head_root)
    head_warnings = _warnings(head_diagnostics)
    if head_warnings:
        print(f"aislop: {len(head_warnings)} warning-tier finding(s) surfaced (advisory, not blocking):")
        for diagnostic in head_warnings:
            _print_diagnostic(diagnostic)

    if args.base_json is not None:
        if args.base_root is None:
            parser.error("--base-root is required with --base-json")
        base_payload = json.loads(args.base_json.read_text())
        base_diagnostics = _reconcile_python_imports(_normalized_diagnostics(base_payload, args.base_root), args.base_root)
        new_signatures = _signatures(_errors(head_diagnostics)) - _signatures(_errors(base_diagnostics))
        new_errors = [
            diagnostic
            for diagnostic in _errors(head_diagnostics)
            if new_signatures[_signature(diagnostic)] > 0
        ]
        if not new_errors:
            print("aislop: error findings are unchanged relative to DIFF_COVER_BASE.")
            return 0
        for diagnostic in new_errors:
            _print_diagnostic(diagnostic)
        print("")
        print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
        print(f"  ERROR: aislop found {len(new_errors)} new error-severity finding(s) relative to DIFF_COVER_BASE.")
        print("  Fix the project code.")
        print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
        return 1

    head_errors = _errors(head_diagnostics)
    if not head_errors:
        print("aislop: 0 error-severity findings — clean.")
        return 0
    for diagnostic in head_errors:
        _print_diagnostic(diagnostic)
    print("")
    print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
    print(f"  ERROR: aislop found {len(head_errors)} error-severity finding(s) in PROJECT CODE.")
    print("  Fix the project code.")
    print("")
    print("  PROBING GLOBAL QC IS REWARD-HACKING.")
    print("  Do NOT weaken the aislop config, add .aislopignore entries, or edit")
    print("  QC tooling in ~/ai-review-ci/ to suppress these findings.")
    print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
