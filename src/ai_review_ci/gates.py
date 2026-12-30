"""Deterministic gates that do not depend on reviewer judgment."""

import io
import re
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

from pydantic import BaseModel, ConfigDict
from unidiff import PatchSet

_TS_JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
_NON_CODE_SUFFIXES = (
    ".md", ".markdown", ".mdx", ".json", ".jsonc", ".jsonl", ".ndjson",
    ".csv", ".tsv", ".yaml", ".yml", ".xml", ".sql", ".toml", ".ini", ".cfg",
    ".txt", ".log",
)


class DiffRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    rule_id: str
    policy_code: str
    signal_keys: tuple[str, ...]
    pattern: re.Pattern[str]
    suffixes: tuple[str, ...]
    excluded_suffixes: tuple[str, ...] = ()
    exclude_config_paths: bool = False


class ProjectProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    justfile_names: tuple[str, ...]
    required_paths: tuple[str, ...]
    requires_bun_lock: bool = False
    requires_cargo_manifest: bool = False
    requires_sage_file: bool = False
    requires_app_boot: bool = False
    has_ambient_audit: bool = True


PROJECT_PROFILES = {
    "python": ProjectProfile(name="python", justfile_names=("python.just",), required_paths=("pyproject.toml",)),
    "bun": ProjectProfile(name="bun", justfile_names=("bun.just",), required_paths=("package.json",), requires_bun_lock=True),
    "bun-playwright": ProjectProfile(
        name="bun-playwright",
        justfile_names=("bun.just",),
        required_paths=("package.json", "playwright.config.ts"),
        requires_bun_lock=True,
        requires_app_boot=True,
    ),
    "bun-python": ProjectProfile(
        name="bun-python",
        justfile_names=("bun-python.just",),
        required_paths=("pyproject.toml", "package.json"),
        requires_bun_lock=True,
    ),
    "docs-and-configs": ProjectProfile(name="docs-and-configs", justfile_names=("docs-and-configs.just",), required_paths=(), has_ambient_audit=False),
    "haskell": ProjectProfile(name="haskell", justfile_names=("haskell.just",), required_paths=("stack.yaml",), has_ambient_audit=False),
    "rust": ProjectProfile(name="rust", justfile_names=("rust.just",), required_paths=(), requires_cargo_manifest=True),
    "sage": ProjectProfile(name="sage", justfile_names=("sage.just",), required_paths=("pyproject.toml",), requires_sage_file=True),
}

SUPPORTED_PROFILES = tuple(PROJECT_PROFILES)


LEXICAL_DIFF_RULES = (
    DiffRule(
        rule_id="no-coverage-pragma",
        policy_code="POLICY.NO_QC_SILENCING",
        signal_keys=("no-coverage-pragma",),
        pattern=re.compile(r"# pragma: no cov" + "er"),
        suffixes=(),
        excluded_suffixes=_NON_CODE_SUFFIXES,
    ),
    DiffRule(
        rule_id="no-istanbul-ignore",
        policy_code="POLICY.NO_QC_SILENCING",
        signal_keys=("no-istanbul-ignore",),
        pattern=re.compile(r"// istanbul ign" + "ore"),
        suffixes=(),
        excluded_suffixes=_NON_CODE_SUFFIXES,
    ),
    DiffRule(
        rule_id="no-noqa",
        policy_code="POLICY.NO_QC_SILENCING",
        signal_keys=("no-noqa",),
        pattern=re.compile(r"# no" + "qa"),
        suffixes=(),
        excluded_suffixes=_NON_CODE_SUFFIXES,
    ),
    DiffRule(
        rule_id="no-type-ignore",
        policy_code="POLICY.NO_QC_SILENCING",
        signal_keys=("no-type-ignore",),
        pattern=re.compile(r"# type: ign" + "ore"),
        suffixes=(),
        excluded_suffixes=_NON_CODE_SUFFIXES,
    ),
    DiffRule(
        rule_id="no-double-cast",
        policy_code="POLICY.NO_TYPE_ESCAPE",
        signal_keys=("no-double-cast",),
        pattern=re.compile(r"\bas\s+(?:unknown|any|never)\s+as\s+"),
        suffixes=(),
        excluded_suffixes=_NON_CODE_SUFFIXES,
    ),
    DiffRule(
        rule_id="no-ts-ignore",
        policy_code="POLICY.NO_QC_SILENCING",
        signal_keys=("no-ts-ignore",),
        pattern=re.compile(r"@ts-ign" + "ore"),
        suffixes=(),
        excluded_suffixes=_NON_CODE_SUFFIXES,
    ),
    DiffRule(
        rule_id="no-unjustified-ts-expect-error",
        policy_code="POLICY.NO_QC_SILENCING",
        signal_keys=("no-unjustified-ts-expect-error",),
        pattern=re.compile(r"@ts-expect-err" + r"or[ \t]*$"),
        suffixes=(),
        excluded_suffixes=_NON_CODE_SUFFIXES,
    ),
    DiffRule(
        rule_id="no-eslint-disable",
        policy_code="POLICY.NO_QC_SILENCING",
        signal_keys=("no-eslint-disable",),
        pattern=re.compile(r"// eslint-dis" + "able"),
        suffixes=(),
        excluded_suffixes=_NON_CODE_SUFFIXES,
    ),
)

def _fail(message: str) -> NoReturn:
    print(f"FATAL: {message}", file=sys.stderr)
    sys.exit(1)


def _profile(profile: str) -> ProjectProfile:
    try:
        return PROJECT_PROFILES[profile]
    except KeyError:
        _fail(f"unsupported project profile {profile!r}; expected one of: {', '.join(SUPPORTED_PROFILES)}")


def _has_sage_file(target: Path) -> bool:
    return any(path.suffix == ".sage" and ".git" not in path.parts for path in target.rglob("*.sage"))


def check_profile(target: Path, profile: str) -> None:
    """Fail if the target repository does not match its curated project profile."""
    target = target.resolve()
    project_profile = _profile(profile)
    missing = [path for path in project_profile.required_paths if not (target / path).exists()]
    if project_profile.requires_bun_lock and not ((target / "bun.lock").exists() or (target / "bun.lockb").exists()):
        missing.append("bun.lock or bun.lockb")
    if project_profile.requires_sage_file and not _has_sage_file(target):
        missing.append("at least one .sage file")
    if missing:
        _fail(f"{target} does not satisfy {profile} profile; missing: {', '.join(missing)}")
    print(f"Project profile {profile} passed for {target}.")


def _is_config_path(path: str) -> bool:
    name = Path(path).name
    return "config" in path or name.endswith(".d.ts")


def _rule_applies(path: str, rule: DiffRule) -> bool:
    if rule.exclude_config_paths and _is_config_path(path):
        return False
    if path.lower().endswith(rule.excluded_suffixes):
        return False
    if not rule.suffixes:
        return True
    return Path(path).name.lower() == "justfile" or path.endswith(rule.suffixes)


def lexical_diff_findings(diff_text: str) -> list[str]:
    """Return added-line findings for lexical suppression markers.

    Regex is intentionally limited to source-text markers that syntax-tree tools
    discard. Semantic code shapes are owned by Semgrep or ast-grep.
    Git patch records use LF; other line separators belong to the changed text.
    """
    findings: list[str] = []
    for patched_file in PatchSet(io.StringIO(diff_text)):
        if patched_file.is_removed_file:
            continue
        file_path = str(patched_file.path)
        for hunk in patched_file:
            for line in hunk:
                if not line.is_added:
                    continue
                if line.target_line_no is None:
                    _fail(f"missing target line number in diff for {file_path}")
                text = line.value.rstrip("\n")
                for rule in LEXICAL_DIFF_RULES:
                    if _rule_applies(file_path, rule) and rule.pattern.search(text):
                        findings.append(f"{file_path}:{line.target_line_no}: {rule.rule_id}: {rule.policy_code}")
    return findings


def check_staged_bypass() -> None:
    """Fail if staged added lines introduce validator or type-system bypasses.

    Preserve original patch bytes: text capture would normalize CR and corrupt
    hunk lengths before parsing.
    """
    result = subprocess.run(
        ["git", "diff", "--cached", "--unified=0", "--diff-filter=ACM"],
        capture_output=True,
    )
    if result.returncode != 0:
        _fail(f"git diff --cached failed: {result.stderr.decode('utf-8', errors='backslashreplace').strip()}")
    findings = lexical_diff_findings(result.stdout.decode("utf-8", errors="surrogateescape"))
    if findings:
        print("Staged bypass gate found introduced violations:", file=sys.stderr)
        for finding in findings:
            print(f"- {finding}", file=sys.stderr)
        sys.exit(1)
    print("No bypass comments detected in staged files.")


def delegates_to_installed_local_check(output: str, recipe: str) -> bool:
    """Recognize the canonical local command without accepting a shell bypass."""
    return (recipe, output.strip()) in (
        ("test-commit", "ai-review-ci local-check --scope staged"),
        ("test-push", "ai-review-ci local-check --scope push"),
    )


def delegates_to_global_qc(output: str, project_profile: ProjectProfile, recipe: str) -> bool:
    """Recognize installed local checks or the profile's shared recipes.

    Reject Lean compilation and axiom auditing outside the CI tier.
    """
    if delegates_to_installed_local_check(output, recipe):
        return True
    observed = set(re.findall(r"ai-review-ci/justfiles/([a-z-]+\.just)", output))
    expected = set(project_profile.justfile_names)
    allowed = expected | ({"lean.just", "rust.just"} if recipe in {"test-push", "test-ci"} else set())
    if recipe != "test-ci" and re.search(r"\blake\s+(?:build|exe)\b|\blean-axiom-audit\b|\blean\.just\b.*\btest-ci\b", output):
        return False
    command_lines = output.splitlines()
    delegations = [line for line in command_lines if "ai-review-ci/justfiles/" in line]
    if recipe in {"test-commit", "test-push"} and not all(re.search(rf"(?<![\w-]){recipe}(?![\w-])", line) for line in delegations):
        return False
    return expected <= observed <= allowed and all(
        any(f"ai-review-ci/justfiles/{justfile_name}" in line and re.search(r"(?:-d|--working-directory)\s+\.", line) is not None for line in command_lines)
        for justfile_name in observed
    )
