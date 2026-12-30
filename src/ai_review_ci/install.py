"""Install push-triggered diagnostics into a target repository.

Existing repository-owned files are never overwritten.
"""

import pathlib
import sys
from importlib.resources import files

from ai_review_ci.gates import PROJECT_PROFILES, SUPPORTED_PROFILES

SCAFFOLD_FILES = ("justfile",)
DEVELOPMENT_WORKFLOW = "development.yml"
AMBIENT_WORKFLOW = "ambient.yml"
ISSUE_CLOSE_AUDIT_WORKFLOW = "issue-close-audit.yml"
AISLOP_CONFIG = ".aislop/config.yml"
DEFAULT_INFRA_REF = "main"
DEFERRED_SCAFFOLD_SURFACES = ("justfile_contract", "justfile_delegation", "justfile_conformance")


def _validate_profile(profile: str) -> None:
    if profile not in SUPPORTED_PROFILES:
        print(
            f"FATAL: unsupported project profile {profile!r}; expected one of: {', '.join(SUPPORTED_PROFILES)}",
            file=sys.stderr,
        )
        sys.exit(1)


def _git_repo_root(target: pathlib.Path) -> pathlib.Path:
    target = target.resolve()
    if not (target / ".git").exists():
        print(f"FATAL: {target} is not a git repository root", file=sys.stderr)
        sys.exit(1)
    return target


def _template_text(profile: str, ref: str, workflow: str) -> str:
    """Render a trigger workflow for a profile and an ai-review-ci ref."""
    _validate_profile(profile)
    text = (files("ai_review_ci") / "templates" / workflow).read_text(encoding="utf-8")
    return text.replace("{{ profile }}", profile).replace("{{ ref }}", ref)


def _replace_just_variable(text: str, variable: str, value: str) -> str:
    lines = [f'{variable} := "{value}"' if line.startswith(f"{variable} :=") else line for line in text.splitlines()]
    return "\n".join(lines) + "\n"


def _scaffold_text(
    profile: str,
    name: str,
    *,
    ref: str = DEFAULT_INFRA_REF,
    release_channel: str = DEFAULT_INFRA_REF,
    branch: str = "main",
) -> str:
    _validate_profile(profile)
    text = (files("ai_review_ci") / "scaffolds" / profile / name).read_text()
    replacements = {
        "ai_review_ci_schema_version": "1",
        "ai_review_ci_profile": profile,
        "ai_review_ci_ref": ref,
        "ai_review_ci_release_channel": release_channel,
        "ai_review_ci_workflow_template_version": "1",
        "ai_review_ci_local_delegation": "global-justfile",
        "ai_review_ci_default_branch": branch,
    }
    for variable, value in replacements.items():
        text = _replace_just_variable(text, variable, value)
    return text


def _write_scaffold(
    target: pathlib.Path,
    profile: str,
    *,
    branch: str = "main",
    ref: str = DEFAULT_INFRA_REF,
    release_channel: str = DEFAULT_INFRA_REF,
) -> None:
    """Write the profile-local QC delegation scaffold."""
    _validate_profile(profile)
    target = _git_repo_root(target)
    haskell_templates = ("stack.yaml", "package.yaml", "src/Lib.hs", "test/Spec.hs", "test/PlanSpec.hs") if profile == "haskell" else ()
    destinations = (*SCAFFOLD_FILES, *haskell_templates)
    package_name = None
    if profile == "haskell":
        import re

        package_name = re.sub(r"[^a-z0-9-]+", "-", target.name.lower()).strip("-")
        if not package_name:
            print("FATAL: invalid Haskell package directory name", file=sys.stderr)
            sys.exit(1)
    existing = [name for name in destinations if (target / name).exists()]
    if existing:
        print(
            f"FATAL: refusing to overwrite existing scaffold target(s) in {target}: {', '.join(existing)}",
            file=sys.stderr,
        )
        sys.exit(1)
    for name in SCAFFOLD_FILES:
        (target / name).write_text(_scaffold_text(profile, name, branch=branch, ref=ref, release_channel=release_channel))
        print(f"installed {name}")
    for name in haskell_templates:
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        template = (files("ai_review_ci") / "scaffolds" / "haskell" / name).read_text()
        if name == "package.yaml":
            assert package_name is not None
            template = template.replace("haskell-qc-template", package_name)
        destination.write_text(template)
        print(f"installed {name}")


def _write_trigger_workflows(target: pathlib.Path, profile: str, ref: str = DEFAULT_INFRA_REF) -> None:
    """Write the push-triggered development workflow, the issue-close audit trigger, and, where the profile has one, the ambient audit."""
    _validate_profile(profile)
    target = _git_repo_root(target)
    workflows = [DEVELOPMENT_WORKFLOW]
    if PROJECT_PROFILES[profile].has_ambient_audit:
        workflows.append(AMBIENT_WORKFLOW)
    workflows.append(ISSUE_CLOSE_AUDIT_WORKFLOW)

    existing = [name for name in workflows if (target / ".github" / "workflows" / name).exists()]
    if existing:
        print(
            f"FATAL: already installed in {target}: {', '.join(existing)} — this is repo-owned configuration; edit it directly, or remove it first to re-initialize.",
            file=sys.stderr,
        )
        sys.exit(1)

    for name in workflows:
        dest = target / ".github" / "workflows" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(_template_text(profile, ref, name))
        print(f"installed .github/workflows/{name}")


def _write_aislop_config(target: pathlib.Path) -> None:
    """Write the canonical aislop config into the target repo (#228).

    aislop reads config from the scanned directory root and exposes no --config
    flag, so the uniform central policy governs a governed repo only if this file
    physically lands in it. It is the mandatory central standard — no per-repo
    threshold, no opt-in. Follows the repo-owned-file overwrite convention: an
    existing config is repo-owned and never clobbered.
    """
    target = _git_repo_root(target)
    dest = target / AISLOP_CONFIG
    if dest.exists():
        print(
            f"FATAL: {dest} already exists — this aislop config is repo-owned configuration; edit it directly, or remove it first to re-initialize.",
            file=sys.stderr,
        )
        sys.exit(1)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text((files("ai_review_ci") / "data" / "aislop-config.yml").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"installed {AISLOP_CONFIG}")


def _prove_installation(target: pathlib.Path, *, skip_scaffold: bool = False) -> None:
    """Run doctor as the final install proof.

    Under ``skip_scaffold`` (brownfield adoption) the target keeps its own
    pre-existing non-delegating justfile, so doctor's justfile
    delegation/conformance findings are deferred by design and must not fail the
    install. The tolerance is scoped to exactly those surfaces
    (``DEFERRED_SCAFFOLD_SURFACES``): any finding on any other surface — including
    a missing trigger workflow — is still fatal, so the
    proof fails loud on every genuine fault.
    """
    from ai_review_ci.doctor import doctor_report

    report = doctor_report(target)
    if report.global_status == "current":
        print(f"doctor final proof: {report.global_status}")
        return
    blocking = [finding for finding in report.findings if not (skip_scaffold and finding.surface in DEFERRED_SCAFFOLD_SURFACES)]
    if blocking:
        print(
            f"FATAL: ai-review-ci doctor final proof failed with status {report.global_status}",
            file=sys.stderr,
        )
        for finding in blocking:
            print(f"- {finding.surface}: {finding.evidence}", file=sys.stderr)
        sys.exit(1)
    deferred = len(report.findings)
    print(f"doctor final proof: adopted; {deferred} deferred justfile finding(s) left to doctor")


def install(
    target: pathlib.Path = pathlib.Path("."),
    *,
    branch: str,
    profile: str,
    ref: str = DEFAULT_INFRA_REF,
    release_channel: str = DEFAULT_INFRA_REF,
    skip_scaffold: bool = False,
) -> None:
    """Install the QC delegation scaffold and push-triggered CI diagnostics.

    Args:
        target: Target repository root (default: current directory).
        branch: Default branch recorded in the justfile contract.
        profile: Curated project profile to enforce.
        ref: ai-review-ci git ref used by installed workflows.
        release_channel: Human-readable ai-review-ci release channel recorded in the justfile contract.
        skip_scaffold: Brownfield adoption path. A repo that predates ai-review-ci
            already owns a top-level justfile, and the scaffold step refuses to
            overwrite it. Pass this to skip writing the delegation scaffold and
            still install the trigger workflows; justfile convergence is then
            left to `doctor` findings. Without it a pre-existing scaffold target
            remains a hard error (the accidental unsafe-overwrite case).
    """
    target = target.resolve()
    if not skip_scaffold:
        _write_scaffold(target, profile, branch=branch, ref=ref, release_channel=release_channel)
    _write_trigger_workflows(target, profile, ref)
    _write_aislop_config(target)
    _prove_installation(target, skip_scaffold=skip_scaffold)

    print(
        "\nDone. Commit the installed files; they are now repo-owned "
        "configuration — edit branches and upstream refs directly."
    )
