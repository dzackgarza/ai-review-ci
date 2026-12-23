#!/usr/bin/env python3
"""Gate aislop diagnostics, optionally against a PR base revision."""

from __future__ import annotations

import argparse
import ast
import collections
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

import tomli_w
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from aislop_build_bridge import MAX_MESSAGE, bridge_available, build_environment, exchange, hook_variable, runtime_identity, validate_build_environment
from aislop_build_snapshot import CapturedInput, EXCLUDED_DIRECTORIES as _PROBE_EXCLUDED_DIRECTORIES, content_digest, disposable_copy, package_artifact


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


def _active_custom_hook_paths(manifest: Path, metadata: dict[str, Any]) -> set[Path]:
    if os.environ.get("HATCH_BUILD_NO_HOOKS") in {"1", "true"}:
        return set()
    configuration = metadata.get("tool", {}).get("hatch", {}).copy()
    hatch_file = manifest.parent / "hatch.toml"
    if hatch_file.is_file():
        configuration.update(tomllib.loads(hatch_file.read_text(encoding="utf-8")))
    build = configuration.get("build", {})
    global_hook = build.get("hooks", {}).get("custom")
    override = any(os.environ.get(name) in {"1", "true"} for name in ("HATCH_BUILD_HOOKS_ENABLE", "HATCH_BUILD_HOOK_ENABLE_CUSTOM"))
    paths = set()
    for target in ("wheel", "sdist"):
        custom = build.get("targets", {}).get(target, {}).get("hooks", {}).get("custom", global_hook)
        if custom is None or not (override or custom.get("enable-by-default", True)):
            continue
        script = custom.get("path", "hatch_build.py")
        if isinstance(script, str) and script:
            paths.add((manifest.parent / script).resolve())
    return paths


def _custom_hook_manifests(root: Path) -> dict[Path, list[Path]]:
    owners: dict[Path, list[Path]] = collections.defaultdict(list)
    for directory, children, files in os.walk(root):
        children[:] = sorted(set(children) - _PROBE_EXCLUDED_DIRECTORIES)
        if "pyproject.toml" not in files:
            continue
        manifest = Path(directory) / "pyproject.toml"
        if not manifest.resolve().is_relative_to(root):
            continue
        try:
            metadata = tomllib.loads(manifest.read_text(encoding="utf-8"))
            if metadata.get("build-system", {}).get("build-backend") != "hatchling.build":
                continue
            paths = _active_custom_hook_paths(manifest, metadata)
        except (OSError, UnicodeError, tomllib.TOMLDecodeError):
            continue
        for path in paths:
            if path.is_relative_to(root):
                owners[path].append(manifest)
    return owners


def _active_requirements(declared: list[str] | tuple[str, ...]) -> list[Requirement]:
    return [requirement for value in declared if (requirement := Requirement(value)).marker is None or requirement.marker.evaluate()]


_HATCH_BUILD_ENVIRONMENTS = """\
import json
import os
import sys
from pathlib import Path
from hatchling.builders.sdist import SdistBuilder
from hatchling.builders.wheel import WheelBuilder

root = Path(sys.argv[1])
path = Path(sys.argv[2])
output = Path(sys.argv[3])
os.chdir(root)
environments = []
for builder_type in (WheelBuilder, SdistBuilder):
    builder = builder_type(str(root))
    custom = builder.config.hook_config.get("custom")
    if custom is not None and (root / custom.get("path", "hatch_build.py")).resolve() == path:
        environments.append(builder.config.dependencies)
output.write_text(json.dumps(environments), encoding="utf-8")
"""


def _snapshot_git_context(root: Path, snapshot: Path) -> None:
    if not (root / ".git").exists():
        return
    environment = {"PATH": os.defpath, "HOME": str(snapshot.parent), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    metadata = snapshot.parent / "git-context"
    git_dir = _command_output(["git", "-c", f"safe.directory={root}", "rev-parse", "--absolute-git-dir"], root, env=environment).rstrip("\n")
    with tempfile.TemporaryDirectory(prefix="git-trust-", dir=snapshot.parent) as directory:
        config = Path(directory) / "gitconfig"
        for path in (str(root), git_dir):
            _command_output(["git", "config", "--file", str(config), "--add", "safe.directory", path], snapshot.parent, env=environment)
        _command_output(["git", "clone", "--quiet", "--no-local", "--no-checkout", "--template=", "--", str(root), str(metadata)], root, env=environment | {"GIT_CONFIG_GLOBAL": str(config)})
    shutil.move(metadata / ".git", snapshot / ".git")
    metadata.rmdir()
    _command_output(["git", "config", "--local", "--remove-section", "remote.origin"], snapshot, env=environment)
    head = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=snapshot, env=environment, capture_output=True, check=False, timeout=180)
    if head.returncode == 0:
        _command_output(["git", "read-tree", "HEAD"], snapshot, env=environment)


def _import_environments(path: Path, manifest: Path, root: Path) -> tuple[tuple[str, ...] | None, ...]:
    metadata = tomllib.loads(manifest.read_text(encoding="utf-8"))
    build_system = metadata.get("build-system", {})
    declared = build_system["requires"]
    active = _active_requirements(declared)
    uv_config = metadata.get("tool", {}).get("uv", {})
    sources = _uv_build_sources(manifest, uv_config)
    try:
        environments = json.loads(_build_probe(manifest, active, sources, "environments", source=(root, path)))
    except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"ERROR: could not establish Hatch build requirements in {manifest}: {exc}") from exc
    return tuple(dict.fromkeys(tuple(sorted(set(declared) | set(requirements))) for requirements in environments)) or (None,)


def _command_output(command: list[str], directory: Path, *, env: dict[str, str] | None = None) -> str:
    execution = subprocess.run(command, cwd=directory, env=env, capture_output=True, text=True, check=False, timeout=180)
    if execution.returncode != 0:
        raise ValueError(execution.stderr)
    return execution.stdout


def _uv_build_sources(manifest: Path, uv_config: dict[str, Any]) -> dict[str, Any]:
    root = Path(_command_output(["uv", "workspace", "dir"], manifest.parent).strip())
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
                member = _command_output(["uv", "workspace", "dir", "--package", name], manifest.parent).strip()
                del entry["workspace"]
                entry["path"] = member
        rebased[name] = entries if isinstance(value, list) else entries[0]
    return rebased


def _build_sandbox_base() -> list[str]:
    sandbox = shutil.which("bwrap")
    if sandbox is None:
        raise ValueError("Native Hatch dependency discovery requires bubblewrap (bwrap)")
    return [sandbox, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8"]


def _build_sandbox(python: Path, *, mount_venv: bool = True) -> list[str]:
    command = _build_sandbox_base()
    mounts = [Path(name) for name in ("/usr", "/bin", "/lib", "/lib64", "/etc/ld.so.cache") if Path(name).exists()]
    venv = python.parent.parent
    home = next(line.split("=", 1)[1].strip() for line in (venv / "pyvenv.cfg").read_text(encoding="utf-8").splitlines() if line.startswith("home ="))
    for directory in (Path(home).parent, python.resolve().parent.parent, *([venv] if mount_venv else [])):
        if not any(directory.is_relative_to(mount) for mount in mounts):
            mounts.append(directory)
    for path in mounts:
        command.extend(["--ro-bind", str(path), str(path)])
    return command


def _isolated_build_python(python: Path, probe: str, arguments: list[str], source: tuple[Path, Path] | None, environment: dict[str, str], *, sandbox: list[str] | None = None) -> list[str]:
    command = _build_sandbox(python) if sandbox is None else list(sandbox)
    for name, value in environment.items():
        if hook_variable(name):
            command.extend(["--setenv", name, value])
    if source is not None:
        root, snapshot = source
        scratch = snapshot.parent
        command.extend(["--bind", str(scratch), str(scratch), "--bind", str(snapshot), str(root), "--chdir", str(root)])
    else:
        if sandbox is not None:
            scratch = python.parent.parent.parent
            command.extend(["--ro-bind", str(scratch), str(scratch)])
        command.extend(["--chdir", "/tmp"])
    return [*command, str(python), "-I", "-c", probe, *arguments]


def _local_build_path(value: str, directory: Path, *, resolve: bool = True) -> Path | None:
    parsed = urlparse(value)
    if parsed.scheme == "file" and not parsed.netloc:
        path = Path(unquote(parsed.path))
    elif not parsed.scheme:
        path = directory / value
    else:
        return None
    return path.resolve() if resolve else path.absolute()


def _build_install_inputs(
    manifest: Path, workspace: Path, active: list[Requirement], sources: dict[str, Any]
) -> tuple[dict[Path, str], dict[Path, Path]]:
    paths = {}
    constraint_aliases = {}
    for requirement in active:
        if requirement.url is not None:
            path = _local_build_path(requirement.url, manifest.parent)
            if path is not None:
                paths[path] = "package"
    for value in sources.values():
        for entry in value if isinstance(value, list) else [value]:
            if "path" in entry:
                paths[Path(entry["path"])] = "package"
    for directory in {workspace, manifest.parent}:
        config = tomllib.loads((directory / "pyproject.toml").read_text(encoding="utf-8"))
        uv_config = config.get("tool", {}).get("uv", {})
        for index in uv_config.get("index", []):
            path = _local_build_path(index["url"], directory)
            if path is not None:
                paths[path] = "index"
        for value in uv_config.get("find-links", []):
            path = _local_build_path(value, directory)
            if path is not None:
                paths[path] = "index"
    for name in ("UV_FIND_LINKS", "UV_BUILD_CONSTRAINT"):
        for value in shlex.split(os.environ.get(name, "")):
            logical = _local_build_path(value, manifest.parent, resolve=False)
            if logical is not None:
                path = logical.resolve()
                paths[path] = "constraint" if name == "UV_BUILD_CONSTRAINT" else "index"
                if name == "UV_BUILD_CONSTRAINT" and logical != path and not logical.is_relative_to(workspace):
                    constraint_aliases[logical] = path
    return {path: kind for path, kind in paths.items() if not path.is_relative_to(workspace)}, constraint_aliases


def _git_context_identity(root: Path) -> str:
    if not (root / ".git").exists():
        return "no-git"
    environment = {"PATH": os.defpath, "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    git = ["git", "-c", f"safe.directory={root}"]
    refs = _command_output([*git, "for-each-ref", "--format=%(refname) %(objectname)"], root, env=environment)
    head = _command_output([*git, "rev-parse", "--verify", "HEAD"], root, env=environment)
    return head + refs


def _capture_build_input(path: Path, kind: str, snapshot: Path, workspace: Path) -> CapturedInput:
    if path in {Path("/"), Path.home()} or snapshot.is_relative_to(path):
        raise ValueError(f"Build input would expose an ambient directory: {path}")
    if path.is_file():
        if kind != "constraint" and not package_artifact(path) and not (kind == "index" and path.suffix == ".html"):
            raise ValueError(f"Build input is not a package artifact: {path}")
    elif not path.is_dir() or kind == "constraint":
        raise ValueError(f"Invalid local build input: {path}")
    elif kind != "index" and (not (path / "pyproject.toml").is_file() or workspace.is_relative_to(path)):
        raise ValueError(f"Local build source is not a separate package: {path}")
    return CapturedInput.capture(path, snapshot, kind, _snapshot_git_context, _git_context_identity)


def _isolated_build_install(
    python: Path, uv: Path, scratch: Path, manifest: Path,
    inputs: list[tuple[Path, Path, Path]], constraint_aliases: dict[Path, Path], install: list[str],
    environment: dict[str, str], *, image_sandbox: list[str] | None = None,
    image_network: dict[Path, Path] | None = None,
) -> list[str]:
    command = _build_sandbox(python) if image_sandbox is None else list(image_sandbox)
    command.append("--share-net")
    network_files = [Path("/etc/resolv.conf"), Path("/etc/hosts")]
    if image_sandbox is None:
        if not uv.is_file():
            raise ValueError("Native Hatch dependency installation requires uv")
        network_files.extend([Path("/etc/ssl/certs"), Path("/etc/pki"), uv])
    for path in network_files:
        source = (image_network or {}).get(path, path)
        if source.exists():
            command.extend(["--ro-bind", str(source.resolve()), str(path)])
    for origin, snapshot, target in inputs:
        disposable_copy(snapshot, target)
        command.extend(["--bind" if target.is_dir() else "--ro-bind", str(target), str(origin)])
    command.extend(["--bind", str(scratch), str(scratch)])
    for alias, target in sorted(constraint_aliases.items()):
        command.extend(["--symlink", str(target), str(alias)])
    validate_build_environment(environment)
    for name, value in environment.items():
        command.extend(["--setenv", name, value])
    command.extend([
        "--setenv", "UV_CACHE_DIR", str(scratch / "cache"),
        "--setenv", "UV_PYTHON_DOWNLOADS", "never",
        "--setenv", "GIT_CONFIG_NOSYSTEM", "1",
        "--setenv", "GIT_CONFIG_GLOBAL", "/dev/null",
        "--setenv", "GIT_TERMINAL_PROMPT", "0",
        "--chdir", str(manifest.parent),
    ])
    return [*command, str(uv), *install]


_INSTALLED_OWNERS = (
    "import json; from importlib.metadata import packages_distributions; "
    "from importlib.util import find_spec; "
    "print(json.dumps({name: owners for name, owners in packages_distributions().items() "
    "if name.isidentifier() and find_spec(name) is not None}))"
)


def _execute_build_probe(
    request: dict[str, Any], frozen: Path, scratch: Path, python: Path, uv: Path,
    verify: Callable[[], None], *, host_boundary: bool = False, image_sandbox: list[str] | None = None,
    image_network: dict[Path, Path] | None = None,
) -> str:
    """Execute only the fixed install and offline discovery; all mounts are copied inputs."""
    workspace, manifest = Path(request["workspace"]), Path(request["manifest"])
    roots = [workspace, *map(Path, request["external"])]
    source = request["source"]
    aliases = {Path(alias): Path(target) for alias, target in request["aliases"].items()}
    sandbox = image_sandbox if image_sandbox is not None else (_build_sandbox(python, mount_venv=False) if host_boundary else None)
    if sandbox is not None:
        protected = [Path(sandbox[index + 2]) for index, flag in enumerate(sandbox) if flag == "--ro-bind"]
        protected.extend([uv, scratch, frozen, Path("/proc"), Path("/dev"), Path("/run/ai-review-ci"),
                          Path("/etc/resolv.conf"), Path("/etc/hosts"), Path("/etc/ssl/certs"), Path("/etc/pki")])
        destinations = [*roots, *aliases, *([Path(source[0])] if source else [])]
        for destination in destinations:
            if destination in {Path("/"), Path("/tmp"), Path("/run")} or any(
                destination.is_relative_to(path) or path.is_relative_to(destination) for path in protected
            ):
                raise ValueError("Native build namespace destination overlaps executor resources")
        if any(a.is_relative_to(b) or b.is_relative_to(a) for index, a in enumerate(roots) for b in roots[index + 1:]):
            raise ValueError("Overlapping native build mount destinations")
    indexes = {}
    selected = {
        entry["index"]
        for value in request["sources"].values()
        for entry in (value if isinstance(value, list) else [value])
        if "index" in entry
    }
    for directory in dict.fromkeys((workspace, manifest.parent)):
        metadata = tomllib.loads((frozen / "workspace" / directory.relative_to(workspace) / "pyproject.toml").read_text(encoding="utf-8"))
        for index in metadata.get("tool", {}).get("uv", {}).get("index", []):
            name = index.get("name")
            if name not in selected:
                continue
            path = _local_build_path(index["url"], directory, resolve=False)
            if path is not None:
                index["url"] = path.as_uri()
            indexes[name] = index
    config = scratch / "pyproject.toml"
    config.write_text(tomli_w.dumps({
        "project": {"name": "aislop-build-ownership-probe", "version": "0.0.0", "dependencies": request["requirements"]},
        "tool": {"uv": {"sources": request["sources"], "index": list(indexes.values())}},
    }), encoding="utf-8")
    mounts = [(origin, frozen / name, scratch / name) for origin, name in zip(roots, ["workspace", *(f"input-{index}" for index in range(len(roots) - 1))], strict=True)]
    install = ["pip", "install", "--python", str(python), "--no-editable", "--project", str(manifest.parent), "-r", str(config)]
    for constraint in request["constraints"]:
        install.extend(["--constraints", constraint, "--build-constraints", constraint])
    if request["manifest_constraints"]:
        constraints_file = scratch / "build-constraints.txt"
        constraints_file.write_text("\n".join(request["manifest_constraints"]) + "\n", encoding="utf-8")
        install.extend(["--constraints", str(constraints_file)])
    verify()
    _command_output(_isolated_build_install(python, uv, scratch, manifest, mounts, aliases, install, request["environment"], image_sandbox=image_sandbox, image_network=image_network), scratch)
    verify()
    if source is not None:
        root, hook = map(Path, source)
        discovery = scratch / "discovery"
        disposable_copy(frozen / ("workspace" if root == workspace else "source"), discovery)
        output = scratch / "environments.json"
        _command_output(_isolated_build_python(python, _HATCH_BUILD_ENVIRONMENTS, [str(manifest.parent), str(hook), str(output)], (root, discovery), request["environment"], sandbox=sandbox), scratch)
        if output.is_symlink() or not output.is_file() or output.stat().st_size > MAX_MESSAGE:
            raise ValueError("Native build discovery did not produce a bounded regular result file")
        result = output.read_text(encoding="utf-8")
    else:
        result = _command_output(_isolated_build_python(python, _INSTALLED_OWNERS, [], None, request["environment"], sandbox=sandbox), scratch)
    verify()
    return result


def _build_probe(
    manifest: Path, active: list[Requirement], sources: dict[str, Any], operation: str, *, source: tuple[Path, Path] | None = None
) -> str:
    if (operation, source is not None) not in {("environments", True), ("owners", False)}:
        raise ValueError("Unknown native build probe operation")
    workspace = Path(_command_output(["uv", "workspace", "dir"], manifest.parent).strip())
    external, constraint_aliases = _build_install_inputs(manifest, workspace, active, sources)
    constraint_paths = shlex.split(os.environ.get("UV_BUILD_CONSTRAINT", ""))
    alias_identity = {alias: (os.readlink(alias), target) for alias, target in constraint_aliases.items() if alias.is_symlink()}
    roots = [workspace, *external, *([source[0]] if source else [])]
    scratch_parent = Path(tempfile.gettempdir()).resolve()
    if any(scratch_parent.is_relative_to(root) for root in roots):
        scratch_parent = Path("/tmp")
    if any(scratch_parent.is_relative_to(root) for root in roots):
        raise ValueError("Native build scratch would be inside a captured input")
    with tempfile.TemporaryDirectory(prefix="aislop-inputs-", dir=scratch_parent) as input_directory, tempfile.TemporaryDirectory(prefix="aislop-build-", dir=scratch_parent) as directory:
        frozen = Path(input_directory)
        scratch = Path(directory)
        workspace_input = CapturedInput.capture(workspace, frozen / "workspace", "package", _snapshot_git_context, _git_context_identity)
        captured_inputs = [workspace_input]
        for index, (path, kind) in enumerate(sorted(external.items())):
            captured = _capture_build_input(path, kind, frozen / f"input-{index}", workspace)
            captured_inputs.append(captured)
        source_input = None
        if source is not None:
            root, hook = source
            source_input = workspace_input if root == workspace else CapturedInput.capture(root, frozen / "source", "package", _snapshot_git_context, _git_context_identity)
            if source_input is not workspace_input:
                captured_inputs.append(source_input)
        uv_config = tomllib.loads((workspace_input.snapshot / "pyproject.toml").read_text(encoding="utf-8")).get("tool", {}).get("uv", {})
        configured_constraints = uv_config.get("build-constraint-dependencies", [])
        frozen_digest = content_digest(frozen)

        def verify_inputs() -> None:
            for captured in captured_inputs:
                captured.verify(_git_context_identity)
            if content_digest(frozen) != frozen_digest:
                raise ValueError("Build inputs changed in the operation snapshot")
            for alias, (link, target) in alias_identity.items():
                if not alias.is_symlink() or os.readlink(alias) != link or alias.resolve() != target:
                    raise ValueError(f"Build inputs changed: {alias}")
            current_uv_config = tomllib.loads(manifest.read_text(encoding="utf-8")).get("tool", {}).get("uv", {})
            if _uv_build_sources(manifest, current_uv_config) != sources or _build_install_inputs(manifest, workspace, active, sources) != (external, constraint_aliases):
                raise ValueError("Build inputs changed in source selection")

        verify_inputs()
        environment = scratch / "env"
        _command_output(["uv", "venv", "--python", "3.14", str(environment)], manifest.parent)
        python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        uv = Path(shutil.which("uv") or "").resolve()
        use_bridge = bridge_available()
        request = {
            "operation": operation, "workspace": str(workspace), "manifest": str(manifest),
            "external": [str(path) for path in sorted(external)],
            "source": [str(path) for path in source] if source else None,
            "requirements": [str(requirement) for requirement in active],
            "sources": sources, "constraints": constraint_paths,
            "manifest_constraints": configured_constraints,
            "aliases": {str(alias): str(target) for alias, target in constraint_aliases.items()},
            "alias_identity": {str(alias): link for alias, (link, _) in alias_identity.items()},
            "environment": build_environment(),
            "runtime": runtime_identity(python, uv) if use_bridge else {},
            "snapshot": frozen_digest,
        }
        if use_bridge:
            result = exchange(request, frozen, scratch)
            if runtime_identity(python, uv) != request["runtime"]:
                raise ValueError("Native build runtime identity changed during the operation")
        else:
            result = _execute_build_probe(request, frozen, scratch, python, uv, verify_inputs)
        verify_inputs()
        payload = json.loads(result)
        if operation == "environments":
            valid = isinstance(payload, list) and all(isinstance(group, list) and all(isinstance(requirement, str) for requirement in group) for group in payload)
        else:
            valid = isinstance(payload, dict) and all(isinstance(module, str) and module.isidentifier() and isinstance(owners, list) and all(isinstance(owner, str) for owner in owners) for module, owners in payload.items())
        if not valid:
            raise ValueError(f"Malformed native build {operation} result")
        return result


def _installed_direct_owners(manifest: Path, build_requirements: tuple[str, ...] | None) -> dict[str, list[str]]:
    try:
        metadata = tomllib.loads(manifest.read_text(encoding="utf-8"))
        project = metadata.get("project", {})
        uv_config = metadata.get("tool", {}).get("uv", {})
        declared = build_requirements if build_requirements is not None else project.get("dependencies", [])
        active = _active_requirements(declared)
        if not active:
            return {}
        direct = {canonicalize_name(requirement.name) for requirement in active}
        probe = _INSTALLED_OWNERS
        if build_requirements is not None:
            output = _build_probe(manifest, active, _uv_build_sources(manifest, uv_config), "owners")
        else:
            command = ["uv", "run", "--isolated", "--python", "3.14"]
            if (manifest.parent / "uv.lock").is_file():
                command.extend(["--project", str(manifest.parent), "--locked", "--no-dev", "--no-editable"])
            else:
                if uv_config.get("sources") or uv_config.get("workspace"):
                    return {}
                command.append("--no-project")
                for requirement in active:
                    command.append(f"--with={requirement}")
            command.extend(["python", "-I", "-c", probe])
            output = _command_output(command, manifest.parent)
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
    environments_by_path: dict[Path, list[tuple[Path, tuple[str, ...] | None]]] = {}
    hook_manifests: dict[Path, list[Path]] | None = None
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
        if path not in environments_by_path:
            if hook_manifests is None:
                hook_manifests = _custom_hook_manifests(root)
            environments = [
                (manifest, requirements)
                for manifest in hook_manifests.get(path, [])
                for requirements in _import_environments(path, manifest, root)
                if requirements is not None
            ]
            if not environments and (manifest := _dependency_manifest(path, root)) is not None:
                environments = [(manifest, None)]
            environments_by_path[path] = environments
        owners_by_environment = []
        for manifest, build_requirements in environments_by_path[path]:
            key = (manifest, build_requirements)
            if key not in ownership_by_manifest:
                ownership_by_manifest[key] = _installed_direct_owners(manifest, build_requirements)
            owners_by_environment.append(set(ownership_by_manifest[key].get(module, [])))
        owners = sorted(set.union(*owners_by_environment)) if owners_by_environment and all(owners_by_environment) else []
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
