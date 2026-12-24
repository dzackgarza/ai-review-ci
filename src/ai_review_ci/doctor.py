"""QC doctor justfile contract parsing and target repository observations."""

import hashlib
import json as jsonlib
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

import yaml
from cyclopts import Parameter
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from ai_review_ci.gates import PROJECT_PROFILES, SUPPORTED_PROFILES, ProjectProfile, delegates_to_global_qc, delegates_to_installed_local_check
from ai_review_ci.graphify import graphify_issue
from ai_review_ci.install import AMBIENT_WORKFLOW, DEVELOPMENT_WORKFLOW
from ai_review_ci.labels import Label, RemoteLabel, compute_label_actions, load_taxonomy
from ai_review_ci.rust_sweep import rust_build_cleanup_violations

SCHEMA_VERSION: Literal[1] = 1
ACCEPTANCE_SUITE = Path("tests") / "acceptance"
ACCEPTANCE_WORKFLOW = "acceptance.yml"
ACCEPTANCE_REUSABLE_WORKFLOW = "dzackgarza/ai-review-ci/.github/workflows/_acceptance.yml"
REUSABLE_WORKFLOW_PREFIX = "dzackgarza/ai-review-ci/.github/workflows/"
REUSABLE_WORKFLOWS = ("_acceptance.yml", "_opencode.yml", "_qc.yml", "suite-guard.yml")
SHARED_HOOKS = ("pre-commit", "pre-push")
SHARED_HOOKS_REPOSITORY = "dzackgarza/ai-review-ci"
QC_SUPPRESSION_FILES = (".semgrepignore", "vulture_whitelist.py", "whitelist.py", "lizard-whitelist.txt", "semgrep-exceptions.toml", "qc-excludes.toml")
QC_FROZEN_PROVENANCE_ROOT = PurePosixPath("archives/provenance")
MISSING_JUSTFILE_NAME = ".ai-review-ci-missing-justfile"
JUSTFILE_CONTRACT_VARIABLES = {
    "schema_version": "ai_review_ci_schema_version",
    "profile": "ai_review_ci_profile",
    "installed_ref": "ai_review_ci_ref",
    "release_channel": "ai_review_ci_release_channel",
    "workflow_template_version": "ai_review_ci_workflow_template_version",
    "local_delegation": "ai_review_ci_local_delegation",
    "default_branch": "ai_review_ci_default_branch",
}

ProfileName = Literal["python", "bun", "bun-playwright", "bun-python", "docs-and-configs", "haskell", "rust", "sage"]
ObservedProfile = Literal["python", "bun", "bun-playwright", "bun-python", "docs-and-configs", "haskell", "rust", "sage", "unknown"]
InstallationState = Literal["compliant", "outdated", "noncompliant", "uninstalled", "unknown", "exempt"]
GlobalStatus = Literal["current", "stale", "misconfigured", "unverifiable"]
FindingSeverity = Literal["error", "warning"]
FindingSurface = Literal[
    "justfile_contract",
    "profile",
    "workflow",
    "workflow_ref",
    "justfile_delegation",
    "justfile_conformance",
    "label_alignment",
    "qc_suppression",
    "hooks",
    "installation",
    "graphify",
]
LabelAlignmentState = Literal["not_applicable", "compliant", "misaligned", "unverifiable"]

ProfileAdapter: TypeAdapter[ProfileName] = TypeAdapter(ProfileName)
UNKNOWN_PROFILE: ObservedProfile = "unknown"


class QcJustfileContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    profile: ProfileName
    installed_ref: str = Field(min_length=1)
    release_channel: str = Field(min_length=1)
    workflow_template_version: Literal[1]
    local_delegation: Literal["global-justfile"]
    default_branch: str = Field(min_length=1)


class MissingJustfileContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: Literal[False]
    reason: str


JustfileContractDeclaration = QcJustfileContract | MissingJustfileContract


class TargetObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root: str
    remote: str
    head: str


class DeclarationObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    sha256: str
    justfile_contract: JustfileContractDeclaration


class ProfileProofObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: ProfileName
    required_paths: tuple[str, ...]
    missing_paths: tuple[str, ...]


class WorkflowRefObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    required_ref: str
    observed_ref: str
    required_gates: tuple[str, ...]
    observed_gates: tuple[str, ...]


class DelegationCommandObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: bool
    command: str
    delegates_to_global_qc: bool
    caller_root_preserved: bool


class DelegationObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    required_justfiles: tuple[str, ...]
    observed: DelegationCommandObservation


class LabelVariant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical: str
    remote_variants: tuple[str, ...]


class LabelAlignmentObservation(BaseModel):
    """How the repo's live GitHub labels compare to the canonical taxonomy.

    ``missing`` / ``drifted`` / ``variants`` are the canonical labels absent, present but
    drifted (color or description), or present only as a case/spelling variant. Extra
    repo-specific labels are not recorded — extras are allowed.
    """

    model_config = ConfigDict(extra="forbid")

    observed_state: LabelAlignmentState
    missing: tuple[str, ...]
    drifted: tuple[str, ...]
    variants: tuple[LabelVariant, ...]
    evidence: str


class DoctorFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: FindingSeverity
    surface: FindingSurface
    evidence: str
    remediation_commands: tuple[str, ...]


class DoctorReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    tool_version: str
    target: TargetObservation
    declaration: DeclarationObservation
    declaration_hash: str
    declared_profile: ObservedProfile
    effective_profile: ObservedProfile
    workflow_refs: dict[str, WorkflowRefObservation]
    justfile_delegation: dict[str, DelegationObservation]
    label_alignment: LabelAlignmentObservation
    profile_proof_requirements: dict[str, ProfileProofObservation]
    findings: tuple[DoctorFinding, ...]
    invalidation_inputs: tuple[str, ...]
    installation_state: InstallationState
    global_status: GlobalStatus
    exemption: str | None


def justfile_contract_variables_text(
    *,
    profile: str,
    installed_ref: str,
    release_channel: str,
    workflow_template_version: int,
    local_delegation: str,
    default_branch: str,
) -> str:
    """Render the repo-owned QC justfile contract variables deterministically."""
    ProfileAdapter.validate_python(profile)
    lines = [
        'ai_review_ci_schema_version := "1"',
        f'ai_review_ci_profile := "{profile}"',
        f'ai_review_ci_ref := "{installed_ref}"',
        f'ai_review_ci_release_channel := "{release_channel}"',
        f'ai_review_ci_workflow_template_version := "{workflow_template_version}"',
        f'ai_review_ci_local_delegation := "{local_delegation}"',
        f'ai_review_ci_default_branch := "{default_branch}"',
    ]
    return "\n".join(lines) + "\n"


def doctor(target: Path, *, json: Annotated[int, Parameter(name="--json", count=True)] = 0) -> None:
    """Check the QC contract and report local Graphify setup problems."""
    report = doctor_report(target, local_graphify=True)
    if json > 0:
        print(report.model_dump_json(indent=2))
    elif report.exemption is not None:
        print(f"exempt: {target.resolve()} ({report.exemption})")
        for finding in report.findings:
            print(f"- {finding.surface}: {finding.evidence}")
    else:
        print(f"{report.global_status}: {target.resolve()}")
        for finding in report.findings:
            print(f"- {finding.surface}: {finding.evidence}")
            if finding.surface == "graphify":
                print(f"  Run: {finding.remediation_commands[0]}")
    if report.global_status != "current":
        sys.exit(1)


def doctor_ci(target: Path, *, json: Annotated[int, Parameter(name="--json", count=True)] = 0) -> None:
    """Evaluate repository-owned QC health without failing on advisory remote-state gaps."""
    report = doctor_report(target)
    if json > 0:
        print(report.model_dump_json(indent=2))
    else:
        print(f"{report.global_status}: {target.resolve()}")
        for finding in report.findings:
            print(f"- {finding.surface}: {finding.evidence}")
    if report.global_status in ("stale", "misconfigured"):
        sys.exit(1)


def doctor_preflight(target: Path) -> None:
    """Validate central justfile/profile initialization before any QC code checks run."""
    target_root = _target_root(target)
    contract = _load_justfile_contract(target_root)
    if not isinstance(contract, QcJustfileContract):
        print(f"FATAL: QC doctor preflight failed: {contract.reason}", file=sys.stderr)
        sys.exit(1)
    missing = _profile_missing_paths(target_root, PROJECT_PROFILES[contract.profile])
    if missing:
        print(
            f"FATAL: QC doctor preflight failed: {target_root} does not satisfy its declared {contract.profile!r} profile; missing: {', '.join(missing)}",
            file=sys.stderr,
        )
        sys.exit(1)
    delegation = _justfile_delegation(target_root, contract.profile)
    failed = [
        recipe
        for recipe, observation in delegation.items()
        if not (observation.observed.present and observation.observed.delegates_to_global_qc and observation.observed.caller_root_preserved)
    ]
    if failed:
        required = ", ".join(f"~/ai-review-ci/justfiles/{name}" for name in PROJECT_PROFILES[contract.profile].justfile_names)
        print(
            f"FATAL: QC doctor preflight failed: {target_root} declares {contract.profile!r}; use {required} with -d . or the matching installed local-check scope for local tiers. Failing recipes: {', '.join(failed)}",
            file=sys.stderr,
        )
        sys.exit(1)
    rust_violations = rust_build_cleanup_violations(target_root, _justfile_path(target_root))
    if rust_violations:
        for violation in rust_violations:
            print(f"FATAL: QC doctor preflight failed: {violation}", file=sys.stderr)
        sys.exit(1)
    print(f"QC doctor preflight passed for {target_root} ({contract.profile}).")


def check_justfile(target: Path) -> None:
    """Fail if the target justfile violates the baseline public justfile contract."""
    report = doctor_report(target)
    findings = [finding for finding in report.findings if finding.surface in ("justfile_conformance", "justfile_delegation")]
    if findings:
        for finding in findings:
            print(f"{finding.surface}: {finding.evidence}", file=sys.stderr)
        sys.exit(1)
    print(f"Justfile conformance passed for {Path(target).resolve()}.")


def doctor_schema() -> None:
    """Print the JSON Schema for the machine-readable doctor payload."""
    print(jsonlib.dumps(DoctorReport.model_json_schema(), indent=2))


def version_command() -> None:
    """Print the installed ai-review-ci package version."""
    print(version("ai-review-ci"))


def doctor_report(target: Path, *, local_graphify: bool = False) -> DoctorReport:
    """Build a machine-readable doctor report for a target repository."""
    target_root = _target_root(target)
    justfile_path = _justfile_path(target_root)
    contract = _load_justfile_contract(target_root)
    declared_profile: ObservedProfile = contract.profile if isinstance(contract, QcJustfileContract) else UNKNOWN_PROFILE
    effective_profile = _effective_profile(target_root, declared_profile)
    report_profile = _report_profile(contract, effective_profile)
    profile_proof = _profile_proofs(target_root)
    workflow_refs = _workflow_refs(target_root, contract, report_profile)
    justfile_delegation = _justfile_delegation(target_root, report_profile)
    exemption = _exemption(target_root)
    if exemption is not None:
        label_alignment = LabelAlignmentObservation(
            observed_state="not_applicable", missing=(), drifted=(), variants=(),
            evidence=f"exempt: {exemption}",
        )
    elif _development_mode(target_root):
        label_alignment = LabelAlignmentObservation(
            observed_state="not_applicable", missing=(), drifted=(), variants=(),
            evidence="development phase does not enforce label alignment",
        )
    else:
        label_alignment = _label_alignment(target_root)
    findings = _findings(
        target_root=target_root,
        contract=contract,
        report_profile=report_profile,
        declared_profile=declared_profile,
        effective_profile=effective_profile,
        workflow_refs=workflow_refs,
        justfile_delegation=justfile_delegation,
        label_alignment=label_alignment,
        profile_proof=profile_proof,
    )
    installation = _installation_findings()
    findings.extend(installation)
    installation_state, global_status = _classify(contract, findings)
    if exemption is not None:
        findings = installation
        installation_state = "exempt"
        global_status = "misconfigured" if installation else "current"
    elif local_graphify:
        issue = graphify_issue(target_root)
        if issue:
            findings.append(DoctorFinding(
                severity="warning", surface="graphify", evidence=issue.evidence,
                remediation_commands=(issue.repair,),
            ))
    declaration_hash = _sha256(justfile_path) if justfile_path.is_file() else ""
    return DoctorReport(
        schema_version=SCHEMA_VERSION,
        tool_version=version("ai-review-ci"),
        target=TargetObservation(
            root=str(target_root),
            remote=_remote(target_root),
            head=_head(target_root),
        ),
        declaration=DeclarationObservation(path=str(justfile_path), sha256=declaration_hash, justfile_contract=contract),
        declaration_hash=declaration_hash,
        declared_profile=declared_profile,
        effective_profile=effective_profile,
        workflow_refs=workflow_refs,
        justfile_delegation=justfile_delegation,
        label_alignment=label_alignment,
        profile_proof_requirements=profile_proof,
        findings=tuple(findings),
        invalidation_inputs=_invalidation_inputs(target_root, declaration_hash),
        installation_state=installation_state,
        global_status=global_status,
        exemption=exemption,
    )


def _exemption(target: Path) -> str | None:
    remote = _remote(target)
    if target.name.endswith(".wiki") or remote.endswith((".wiki", ".wiki.git")):
        return "wiki repository"
    if remote and "dzackgarza/" not in remote:
        return "origin is not under the dzackgarza account"
    return None


def _target_root(target: Path) -> Path:
    result = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "--show-toplevel"],
        text=True,
        capture_output=True,
    )
    if result.returncode == 0:
        return Path(result.stdout.strip()).resolve()
    return target.resolve()


def _load_justfile_contract(target: Path) -> JustfileContractDeclaration:
    justfile = _justfile_path(target)
    if not justfile.is_file():
        return MissingJustfileContract(present=False, reason=f"{target} must contain exactly one justfile or Justfile")
    values: dict[str, str] = {}
    for field, variable in JUSTFILE_CONTRACT_VARIABLES.items():
        result = subprocess.run(
            ["just", "--justfile", str(justfile), "-d", str(target), "--evaluate", variable],
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            return MissingJustfileContract(present=False, reason=f"{justfile} does not define required variable {variable}: {detail}")
        values[field] = result.stdout.strip()
    try:
        data: dict[str, Any] = {
            "schema_version": int(values["schema_version"]),
            "profile": values["profile"],
            "installed_ref": values["installed_ref"],
            "release_channel": values["release_channel"],
            "workflow_template_version": int(values["workflow_template_version"]),
            "local_delegation": values["local_delegation"],
            "default_branch": values["default_branch"],
        }
    except ValueError as exc:
        return MissingJustfileContract(present=False, reason=f"{justfile} has an invalid ai-review-ci numeric contract variable: {exc}")
    try:
        return QcJustfileContract.model_validate(data)
    except ValidationError as exc:
        return MissingJustfileContract(present=False, reason=f"{justfile} has an invalid ai-review-ci justfile contract: {exc}")


def _profile_specificity(profile: ProjectProfile) -> int:
    return len(profile.required_paths) + sum(
        (
            profile.requires_bun_lock,
            profile.requires_cargo_manifest,
            profile.requires_sage_file,
            profile.requires_app_boot,
        )
    )


def _effective_profile(target: Path, declared_profile: ObservedProfile) -> ObservedProfile:
    if declared_profile == "docs-and-configs":
        return declared_profile
    matches = [profile for profile in SUPPORTED_PROFILES if profile != "docs-and-configs" and not _profile_missing_paths(target, PROJECT_PROFILES[profile])]
    if not matches:
        return UNKNOWN_PROFILE
    specificity = {profile: _profile_specificity(PROJECT_PROFILES[profile]) for profile in matches}
    strongest = [profile for profile in matches if specificity[profile] == max(specificity.values())]
    if len(strongest) == 1:
        return ProfileAdapter.validate_python(strongest[0])
    if declared_profile in strongest:
        return ProfileAdapter.validate_python(declared_profile)
    return UNKNOWN_PROFILE


def _report_profile(contract: JustfileContractDeclaration, effective_profile: ObservedProfile) -> ProfileName:
    if effective_profile != UNKNOWN_PROFILE:
        return ProfileAdapter.validate_python(effective_profile)
    if isinstance(contract, QcJustfileContract):
        return contract.profile
    return "python"


def _profiles_compatible(declared: ProfileName, effective: ObservedProfile) -> bool:
    return declared == effective or (declared == "bun" and effective == "bun-playwright")


def _profile_missing_paths(target: Path, project_profile: ProjectProfile) -> tuple[str, ...]:
    missing = [path for path in project_profile.required_paths if not (target / path).exists()]
    if project_profile.requires_bun_lock and not ((target / "bun.lock").exists() or (target / "bun.lockb").exists()):
        missing.append("bun.lock or bun.lockb")
    if project_profile.requires_cargo_manifest and not any(path.name == "Cargo.toml" and ".git" not in path.parts for path in target.rglob("Cargo.toml")):
        missing.append("at least one Cargo.toml file")
    if project_profile.requires_sage_file and not any(path.suffix == ".sage" and ".git" not in path.parts for path in target.rglob("*.sage")):
        missing.append("at least one .sage file")
    return tuple(missing)


def _profile_proofs(target: Path) -> dict[str, ProfileProofObservation]:
    return {
        profile: ProfileProofObservation(
            profile=ProfileAdapter.validate_python(profile),
            required_paths=PROJECT_PROFILES[profile].required_paths,
            missing_paths=_profile_missing_paths(target, PROJECT_PROFILES[profile]),
        )
        for profile in SUPPORTED_PROFILES
    }


def _development_mode(target: Path) -> bool:
    return (target / ".github" / "workflows" / DEVELOPMENT_WORKFLOW).is_file()


def _workflow_refs(target: Path, contract: JustfileContractDeclaration, profile: ProfileName) -> dict[str, WorkflowRefObservation]:
    required_ref = contract.installed_ref if isinstance(contract, QcJustfileContract) else ""
    refs = {DEVELOPMENT_WORKFLOW: _development_workflow_ref(target, required_ref)}
    if PROJECT_PROFILES[profile].has_ambient_audit:
        refs[AMBIENT_WORKFLOW] = _ambient_workflow_ref(target, required_ref)
    if profile == "sage" and (target / ACCEPTANCE_SUITE).is_dir():
        refs[ACCEPTANCE_WORKFLOW] = _acceptance_workflow_ref(target, required_ref)
    return refs


def _acceptance_workflow_ref(target: Path, required_ref: str) -> WorkflowRefObservation:
    path = target / ".github" / "workflows" / ACCEPTANCE_WORKFLOW
    refs: set[str] = set()
    if path.is_file():
        data = _yaml_mapping(path)
        jobs = TypeAdapter(dict[str, dict[str, Any]]).validate_python(data["jobs"] if "jobs" in data else {})
        for job in jobs.values():
            uses = str(job["uses"]) if "uses" in job else ""
            if uses.startswith(f"{ACCEPTANCE_REUSABLE_WORKFLOW}@"):
                refs.add(uses.rsplit("@", 1)[1])
    return WorkflowRefObservation(
        path=str(path),
        required_ref=required_ref,
        observed_ref=next(iter(refs)) if len(refs) == 1 else "",
        required_gates=("acceptance",),
        observed_gates=("acceptance",) if refs else (),
    )


def _ambient_workflow_ref(target: Path, required_ref: str) -> WorkflowRefObservation:
    path = target / ".github" / "workflows" / AMBIENT_WORKFLOW
    refs: set[str] = set()
    gates: set[str] = set()
    if path.is_file():
        data = _yaml_mapping(path)
        jobs = TypeAdapter(dict[str, dict[str, Any]]).validate_python(data["jobs"] if "jobs" in data else {})
        for job in jobs.values():
            uses = str(job["uses"]) if "uses" in job else ""
            if "dzackgarza/ai-review-ci/.github/workflows/_qc.yml@" in uses:
                refs.add(uses.rsplit("@", 1)[1])
                with_block = TypeAdapter(dict[str, Any]).validate_python(job["with"]) if "with" in job else {}
                if with_block.get("tier") == "ambient":
                    gates.add("ambient")
    return WorkflowRefObservation(
        path=str(path),
        required_ref=required_ref,
        observed_ref=next(iter(refs)) if len(refs) == 1 else "",
        required_gates=("ambient",),
        observed_gates=tuple(sorted(gates)),
    )


def _development_workflow_ref(target: Path, required_ref: str) -> WorkflowRefObservation:
    path = target / ".github" / "workflows" / DEVELOPMENT_WORKFLOW
    refs: set[str] = set()
    gates: set[str] = set()
    if path.is_file():
        data = _yaml_mapping(path)
        jobs = TypeAdapter(dict[str, dict[str, Any]]).validate_python(data["jobs"] if "jobs" in data else {})
        for job_name, job in jobs.items():
            uses = str(job["uses"]) if "uses" in job else ""
            if "dzackgarza/ai-review-ci/.github/workflows/" in uses and "@" in uses:
                refs.add(uses.rsplit("@", 1)[1])
            if job_name == "qc-ci" and "dzackgarza/ai-review-ci/.github/workflows/_qc.yml" in uses:
                with_block = TypeAdapter(dict[str, Any]).validate_python(job["with"]) if "with" in job else {}
                if with_block.get("tier") == "test-ci" and with_block.get("enforcement") == "correctness":
                    gates.add(job_name)
    return WorkflowRefObservation(
        path=str(path),
        required_ref=required_ref,
        observed_ref=next(iter(refs)) if len(refs) == 1 else "",
        required_gates=("qc-ci",),
        observed_gates=tuple(sorted(gates)),
    )


def _workflow_files(target: Path) -> list[Path]:
    workflows = target / ".github" / "workflows"
    return sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")])


def _reusable_workflow_inputs(name: str, ref: str) -> dict[str, dict[str, object]]:
    """Read canonical input declarations from the editable source or bundled wheel.

    PyYAML's YAML 1.1 resolver treats an unquoted Actions 'on' key as True.
    """
    if ref == "main":
        resource = files("ai_review_ci") / "reusable_workflows" / name
        if resource.is_file():
            text = resource.read_text(encoding="utf-8")
        else:
            text = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / name).read_text(encoding="utf-8")
    else:
        result = subprocess.run(
            ["gh", "api", "--method", "GET", f"repos/dzackgarza/ai-review-ci/contents/.github/workflows/{name}",
             "-f", f"ref={ref}", "-H", "Accept: application/vnd.github.raw+json"],
            text=True, capture_output=True, timeout=30,
        )
        if result.returncode != 0:
            raise ValueError(result.stderr.strip() or f"gh api exited {result.returncode}")
        text = result.stdout
    data = yaml.safe_load(text)
    event = data["on"] if "on" in data else data[True]
    if event == "workflow_call" or (isinstance(event, list) and "workflow_call" in event):
        return {}
    call = TypeAdapter(dict[str, object]).validate_python(event)["workflow_call"]
    if call is None:
        return {}
    inputs = TypeAdapter(dict[str, object]).validate_python(call).get("inputs", {})
    return TypeAdapter(dict[str, dict[str, object]]).validate_python(inputs)


def _reusable_workflow_findings(target: Path) -> list[DoctorFinding]:
    findings: list[DoctorFinding] = []
    contracts: dict[tuple[str, str], dict[str, dict[str, object]] | str] = {}
    for path in _workflow_files(target):
        jobs = TypeAdapter(dict[str, dict[str, Any]]).validate_python(_yaml_mapping(path)["jobs"])
        for job_name, job in jobs.items():
            uses = str(job["uses"]) if "uses" in job else ""
            if not uses.startswith(REUSABLE_WORKFLOW_PREFIX):
                continue
            name, _, ref = uses.removeprefix(REUSABLE_WORKFLOW_PREFIX).partition("@")
            location = f"{path} job {job_name} calls {uses}"
            if name not in REUSABLE_WORKFLOWS:
                findings.append(
                    DoctorFinding(
                        severity="error",
                        surface="workflow",
                        evidence=f"{location}; ai-review-ci provides no reusable workflow {name}",
                        remediation_commands=(f"delete job {job_name} from {path}, and delete {path} if no job remains",),
                    )
                )
                continue
            key = (name, ref)
            if key not in contracts:
                try:
                    if not ref:
                        raise ValueError("missing workflow ref")
                    contracts[key] = _reusable_workflow_inputs(name, ref)
                except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
                    contracts[key] = str(error)
            contract = contracts[key]
            if isinstance(contract, str):
                findings.append(
                    DoctorFinding(
                        severity="error",
                        surface="workflow",
                        evidence=f"{location}; cannot verify reusable workflow inputs: {contract}",
                        remediation_commands=(f"verify the ref and access to {uses}",),
                    )
                )
                continue
            supplied = TypeAdapter(dict[str, object]).validate_python(job.get("with", {}))
            required = {input_name for input_name, declaration in contract.items() if declaration.get("required") is True}
            missing = sorted(required - supplied.keys())
            undeclared = sorted(supplied.keys() - contract.keys())
            problems = []
            if missing:
                problems.append(f"missing required input(s): {', '.join(missing)}")
            if undeclared:
                problems.append(f"undeclared input(s): {', '.join(undeclared)}")
            if problems:
                findings.append(
                    DoctorFinding(
                        severity="error",
                        surface="workflow",
                        evidence=f"{location}; {'; '.join(problems)}",
                        remediation_commands=(f"edit {path} job {job_name}'s with block to match {uses}",),
                    )
                )
    return findings


def _yaml_mapping(path: Path) -> Mapping[object, object]:
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, Mapping):
        raise ValueError(f"{path} must contain a YAML mapping")
    return data


def _justfile_delegation(target: Path, profile: ProfileName) -> dict[str, DelegationObservation]:
    project_profile = PROJECT_PROFILES[profile]
    recipes = ["test-commit", "test-push", "test-ci"]
    if project_profile.requires_app_boot:
        recipes.append("app-boot")
    if project_profile.has_ambient_audit:
        recipes.append("ambient")
    justfile = _justfile_path(target)
    return {recipe: _recipe_delegation(target, justfile, project_profile, recipe) for recipe in recipes}


def _justfile_path(target: Path) -> Path:
    candidates = [target / "justfile", target / "Justfile"]
    existing = [candidate for candidate in candidates if candidate.exists()]
    if len(existing) == 1:
        return existing[0]
    return target / MISSING_JUSTFILE_NAME


def _recipe_delegation(target: Path, justfile: Path, project_profile: ProjectProfile, recipe: str) -> DelegationObservation:
    if not justfile.is_file():
        return DelegationObservation(
            required_justfiles=project_profile.justfile_names,
            observed=DelegationCommandObservation(
                present=False,
                command="",
                delegates_to_global_qc=False,
                caller_root_preserved=False,
            ),
        )
    result = subprocess.run(
        ["just", "--dry-run", "--justfile", str(justfile), "-d", str(target), recipe],
        text=True,
        capture_output=True,
    )
    command = result.stdout + result.stderr
    return DelegationObservation(
        required_justfiles=project_profile.justfile_names,
        observed=DelegationCommandObservation(
            present=result.returncode == 0,
            command=command,
            delegates_to_global_qc=delegates_to_global_qc(command, project_profile, recipe),
            caller_root_preserved=delegates_to_installed_local_check(command, recipe) or " -d . " in f" {command} ",
        ),
    )


def _github_repo(remote: str) -> str:
    ssh_match = re.fullmatch(r"git@github\.com:([^/]+/[^/]+)(?:\.git)?", remote)
    if ssh_match is not None:
        return ssh_match.group(1).removesuffix(".git")
    https_match = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)(?:\.git)?", remote)
    if https_match is not None:
        return https_match.group(1).removesuffix(".git")
    return ""


def _label_alignment(target: Path) -> LabelAlignmentObservation:
    """Compare the target repo's live GitHub labels against the canonical taxonomy.

    No remote → not applicable; a non-GitHub or
    unreachable remote → unverifiable (advisory); otherwise the live labels are
    reconciled against the canonical set. Uses its own ``gh`` call (not the fail-loud
    installer wrapper) so an inability to read labels is unverifiable, not fatal.
    """
    remote = _remote(target)
    if remote == "":
        return LabelAlignmentObservation(observed_state="not_applicable", missing=(), drifted=(), variants=(), evidence="target repository has no origin remote")
    repo = _github_repo(remote)
    if repo == "":
        return LabelAlignmentObservation(observed_state="unverifiable", missing=(), drifted=(), variants=(), evidence=f"origin remote is not a GitHub repository: {remote}")
    result = subprocess.run(
        ["gh", "label", "list", "--repo", repo, "--limit", "5000", "--json", "name,color,description"],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return LabelAlignmentObservation(observed_state="unverifiable", missing=(), drifted=(), variants=(), evidence=result.stderr.strip())
    raw = jsonlib.loads(result.stdout)
    remote_labels = {label.name: label for label in (RemoteLabel.model_validate(entry) for entry in raw)}
    return _evaluate_label_alignment(remote_labels, load_taxonomy(), evidence=f"compared {repo} live labels against the canonical taxonomy")


def _evaluate_label_alignment(remote: Mapping[str, RemoteLabel], canonical: Sequence[Label], *, evidence: str) -> LabelAlignmentObservation:
    """Pure: reconcile live labels against the canonical set into an observation.

    Reuses the installer's exact-match planner: created==missing, updated==drifted (on
    name+color+description), and misaligned==case/spelling variants. Extras are the
    remote labels the planner leaves untouched, so they never appear here.
    """
    plan = compute_label_actions(remote, canonical)
    missing = tuple(label.name for label in plan.create)
    drifted = tuple(label.name for label in plan.update)
    variants = tuple(LabelVariant(canonical=item.canonical.name, remote_variants=item.remote_variants) for item in plan.misaligned)
    state: LabelAlignmentState = "compliant" if not (missing or drifted or variants) else "misaligned"
    return LabelAlignmentObservation(observed_state=state, missing=missing, drifted=drifted, variants=variants, evidence=evidence)


def _label_alignment_findings(observation: LabelAlignmentObservation) -> list[DoctorFinding]:
    """A real misalignment is a required (error) finding; an inability to read labels is advisory (warning)."""
    if observation.observed_state == "misaligned":
        parts: list[str] = []
        if observation.missing:
            parts.append(f"missing: {', '.join(observation.missing)}")
        if observation.drifted:
            parts.append(f"drifted (color/description): {', '.join(observation.drifted)}")
        if observation.variants:
            variant_text = "; ".join(f"{variant.canonical} present only as {', '.join(variant.remote_variants)}" for variant in observation.variants)
            parts.append(f"case/spelling variant: {variant_text}")
        return [
            DoctorFinding(
                severity="error",
                surface="label_alignment",
                evidence=f"canonical label set misaligned — {'; '.join(parts)}",
                remediation_commands=("ai-review-ci install-labels --repo owner/repo (rename case/spelling variants by hand — they are not auto-renamed)",),
            )
        ]
    if observation.observed_state == "unverifiable":
        return [
            DoctorFinding(
                severity="warning",
                surface="label_alignment",
                evidence=observation.evidence,
                remediation_commands=("run doctor with GitHub label list API access",),
            )
        ]
    return []


def _qc_suppression_findings(target: Path) -> list[DoctorFinding]:
    """Report tracked live suppression files, not preserved source-history evidence."""
    tracked = subprocess.run(
        ["git", "-C", str(target), "ls-files", "-z", *(f"**/{name}" for name in QC_SUPPRESSION_FILES), *QC_SUPPRESSION_FILES],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\0")
    return [
        DoctorFinding(
            severity="error",
            surface="qc_suppression",
            evidence=f"{path} is a per-repo QC suppression surface; all suppression lives in ai-review-ci",
            remediation_commands=(f"trash {path}", "open an ai-review-ci issue with the dispatch evidence if a shared whitelist entry is needed"),
        )
        for path in sorted(set(tracked) - {""})
        if not PurePosixPath(path).is_relative_to(QC_FROZEN_PROVENANCE_ROOT)
    ]


def _findings(
    *,
    target_root: Path,
    contract: JustfileContractDeclaration,
    report_profile: ProfileName,
    declared_profile: ObservedProfile,
    effective_profile: ObservedProfile,
    workflow_refs: dict[str, WorkflowRefObservation],
    justfile_delegation: dict[str, DelegationObservation],
    label_alignment: LabelAlignmentObservation,
    profile_proof: dict[str, ProfileProofObservation],
) -> list[DoctorFinding]:
    findings: list[DoctorFinding] = []
    if not isinstance(contract, QcJustfileContract):
        findings.append(
            DoctorFinding(
                severity="error",
                surface="justfile_contract",
                evidence=contract.reason,
                remediation_commands=(
                    "uvx --from git+https://github.com/dzackgarza/ai-review-ci ai-review-ci install --target <target-repo> --branch main --profile <profile>",
                ),
            )
        )
    if isinstance(contract, QcJustfileContract) and not _profiles_compatible(contract.profile, effective_profile):
        findings.append(
            DoctorFinding(
                severity="error",
                surface="profile",
                evidence=(
                    f"declared profile {contract.profile} does not match observed target shape {effective_profile}; "
                    f"missing for declared profile: {', '.join(profile_proof[contract.profile].missing_paths)}"
                ),
                remediation_commands=(f"just install-qc-scaffold {contract.profile} <target-repo>",),
            )
        )
    for workflow in workflow_refs.values():
        install = (
            (f"add a job to {workflow.path} that uses {ACCEPTANCE_REUSABLE_WORKFLOW}@<ref> (see that workflow's header)",)
            if Path(workflow.path).name == ACCEPTANCE_WORKFLOW
            else ("ai-review-ci install --target <target-repo> --branch main --profile <profile>",)
        )
        if not Path(workflow.path).is_file():
            findings.append(
                DoctorFinding(
                    severity="error",
                    surface="workflow",
                    evidence=f"{workflow.path} is missing",
                    remediation_commands=install,
                )
            )
            continue
        missing_gates = tuple(gate for gate in workflow.required_gates if gate not in workflow.observed_gates)
        if missing_gates:
            findings.append(
                DoctorFinding(
                    severity="error",
                    surface="workflow",
                    evidence=f"{workflow.path} missing gate(s): {', '.join(missing_gates)}",
                    remediation_commands=install,
                )
            )
        if workflow.required_ref != "" and workflow.observed_ref != workflow.required_ref:
            findings.append(
                DoctorFinding(
                    severity="warning",
                    surface="workflow_ref",
                    evidence=f"{workflow.path} uses {workflow.observed_ref}; justfile contract requires {workflow.required_ref}",
                    remediation_commands=(
                        f"edit {workflow.path} to use ai-review-ci reusable workflows at @{workflow.required_ref}",
                    ),
                )
            )
    findings.extend(_reusable_workflow_findings(target_root))
    for recipe, observation in justfile_delegation.items():
        observed = observation.observed
        if not observed.present or not observed.delegates_to_global_qc or not observed.caller_root_preserved:
            findings.append(
                DoctorFinding(
                    severity="error",
                    surface="justfile_delegation",
                    evidence=(f"{recipe} must use the matching installed local-check scope for a local tier, or delegate through {', '.join(f'~/ai-review-ci/justfiles/{name}' for name in observation.required_justfiles)} with -d .; CI requires the full profile"),
                    remediation_commands=(f"just install-qc-scaffold {report_profile} <target-repo>",),
                )
            )
    findings.extend(_justfile_conformance_findings(target_root, report_profile))
    findings.extend(_hook_findings(target_root))
    findings.extend(_label_alignment_findings(label_alignment))
    findings.extend(_qc_suppression_findings(target_root))
    return findings


def _justfile_conformance_findings(target: Path, profile: ProfileName) -> list[DoctorFinding]:
    justfile = _justfile_path(target)
    if not justfile.is_file():
        return [
            DoctorFinding(
                severity="error",
                surface="justfile_conformance",
                evidence=f"{target} must contain exactly one justfile or Justfile",
                remediation_commands=(f"just install-qc-scaffold {profile} <target-repo>",),
            )
        ]
    lines = justfile.read_text(encoding="utf-8").splitlines()
    findings: list[DoctorFinding] = []
    recipes = _justfile_recipes(lines)
    default = recipes.get("default")
    if default is None:
        findings.append(
            DoctorFinding(
                severity="error",
                surface="justfile_conformance",
                evidence=f"{justfile} default-recipe: no default recipe; bare just must list recipes",
                remediation_commands=(f"just install-qc-scaffold {profile} <target-repo>",),
            )
        )
    elif "just --list" not in _recipe_delegation(target, justfile, PROJECT_PROFILES[profile], "default").observed.command:
        findings.append(
            DoctorFinding(
                severity="error",
                surface="justfile_conformance",
                evidence=f"{justfile}:{default} default-recipe: default must resolve to just --list",
                remediation_commands=(f"just install-qc-scaffold {profile} <target-repo>",),
            )
        )
    for recipe, line_no in recipes.items():
        if not _has_private_attribute(lines, line_no) and not _has_doc_attribute(lines, line_no):
            findings.append(
                DoctorFinding(
                    severity="error",
                    surface="justfile_conformance",
                    evidence=f"{justfile}:{line_no} public-recipe-doc: recipe `{recipe}` has no [doc(\"...\")] attribute",
                    remediation_commands=(f"just install-qc-scaffold {profile} <target-repo>",),
                )
            )
    for violation in _public_recipe_selector_violations(justfile):
        findings.append(
            DoctorFinding(
                severity="error",
                surface="justfile_conformance",
                evidence=f"{justfile} public-recipe-selector: {violation}",
                remediation_commands=("mark the recipe [private], or give it a parameter that selects one file or one case",),
            )
        )
    for violation in rust_build_cleanup_violations(target, justfile):
        findings.append(
            DoctorFinding(
                severity="error",
                surface="justfile_conformance",
                evidence=violation,
                remediation_commands=(
                    "invoke `ai-review-ci rust-sweep --target .` or `just -f ~/ai-review-ci/justfiles/rust.just -d . _rust-sweep` / `_rust-build` from every Rust build recipe",
                ),
            )
        )
    return findings


def _hook_findings(target: Path) -> list[DoctorFinding]:
    findings: list[DoctorFinding] = []
    for name in SHARED_HOOKS:
        defect = _hook_defect(target, name)
        if defect is not None:
            findings.append(
                DoctorFinding(
                    severity="error",
                    surface="hooks",
                    evidence=defect,
                    remediation_commands=("GIT_GLOBAL_HOOKS_DIR=~/.config/git/hooks just -f ~/ai-review-ci/justfile install-global-hooks",),
                )
            )
    return findings


def _hook_defect(target: Path, name: str) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "--git-path", f"hooks/{name}"],
        text=True,
        capture_output=True,
    )
    hook = (target / result.stdout.strip()).resolve()
    if not hook.is_file():
        return f"{name} hook {hook} does not exist"
    if hook.name == name and hook.parent.name == "repo-hooks" and _is_shared_hooks_checkout(hook.parent.parent):
        return None
    return f"{name} hook resolves to {hook}, which is not a shared ai-review-ci hook"


def _installation_findings() -> list[DoctorFinding]:
    package = Path(__file__).resolve().parent
    toplevel = subprocess.run(
        ["git", "-C", str(package), "rev-parse", "--show-toplevel"],
        text=True,
        capture_output=True,
    )
    if toplevel.returncode != 0:
        return []
    checkout = Path(toplevel.stdout.strip()).resolve()
    if checkout / "src" / "ai_review_ci" != package:
        return []
    upstream = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main"],
        text=True,
        capture_output=True,
    )
    if upstream.returncode != 0:
        return []
    counts = subprocess.run(
        ["git", "-C", str(checkout), "rev-list", "--left-right", "--count", "HEAD...refs/remotes/origin/main"],
        text=True,
        capture_output=True,
        check=True,
    )
    ahead, behind = counts.stdout.split()
    if behind == "0":
        return []
    return [
        DoctorFinding(
            severity="error",
            surface="installation",
            evidence=f"installed ai-review-ci checkout {checkout} does not contain its fetched origin/main: {ahead} ahead, {behind} behind",
            remediation_commands=(f"git -C {checkout} merge origin/main",),
        )
    ]


def _is_shared_hooks_checkout(directory: Path) -> bool:
    result = subprocess.run(
        ["git", "-C", str(directory), "rev-parse", "--show-toplevel"],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0 or Path(result.stdout.strip()).resolve() != directory:
        return False
    return _github_repo(_remote(directory)) == SHARED_HOOKS_REPOSITORY


def _public_recipe_selector_violations(justfile: Path) -> list[str]:
    result = subprocess.run(
        ["just", "--justfile", str(justfile), "--dump", "--dump-format", "json"],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return [f"just cannot read the recipes: {result.stderr.strip()}"]
    recipes = jsonlib.loads(result.stdout)["recipes"]
    return [
        f"public recipe `{name}` declares no parameter"
        for name, recipe in recipes.items()
        if not recipe["private"] and not recipe["parameters"]
    ]


def _justfile_recipes(lines: list[str]) -> dict[str, int]:
    recipes: dict[str, int] = {}
    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if line.startswith((" ", "\t")) or stripped.startswith(("#", "[")) or ":=" in line:
            continue
        clean_line = re.sub(r'"[^"]*"|\'[^\']*\'', "", line)
        if "=" in clean_line and ":" not in clean_line:
            continue
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*).*:", clean_line)
        if match is not None:
            recipes[match.group(1)] = index
    return recipes


def _has_doc_attribute(lines: list[str], line_no: int) -> bool:
    index = line_no - 2
    while index >= 0 and lines[index].strip().startswith("["):
        if re.match(r"\[(?:[^\]]*,\s*)?doc\(", lines[index].strip()):
            return True
        index -= 1
    return False


def _has_private_attribute(lines: list[str], line_no: int) -> bool:
    index = line_no - 2
    while index >= 0 and lines[index].strip().startswith("["):
        if lines[index].strip() == "[private]":
            return True
        index -= 1
    return False


def _classify(contract: JustfileContractDeclaration, findings: list[DoctorFinding]) -> tuple[InstallationState, GlobalStatus]:
    if not isinstance(contract, QcJustfileContract):
        return "uninstalled", "misconfigured"
    if not findings:
        return "compliant", "current"
    if any(finding.severity == "error" for finding in findings):
        return "noncompliant", "misconfigured"
    if any(finding.surface == "label_alignment" and finding.severity == "warning" for finding in findings):
        return "unknown", "unverifiable"
    if any(finding.surface == "workflow_ref" for finding in findings):
        return "outdated", "stale"
    return "noncompliant", "misconfigured"


def _remote(target: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(target), "remote", "get-url", "origin"],
        text=True,
        capture_output=True,
    )
    if result.returncode == 0:
        return result.stdout.strip()
    return ""


def _head(target: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "HEAD"],
        text=True,
        capture_output=True,
    )
    if result.returncode == 0:
        return result.stdout.strip()
    return ""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _invalidation_inputs(target: Path, declaration_hash: str) -> tuple[str, ...]:
    inputs = [f"target_head:{_head(target)}", f"justfile_contract_sha256:{declaration_hash}"]
    for path in [target / "justfile", target / "Justfile", *_workflow_files(target)]:
        if path.is_file():
            inputs.append(f"{path.relative_to(target)}:{_sha256(path)}")
    return tuple(inputs)
