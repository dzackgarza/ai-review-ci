"""Installer for the complete ai-review-ci enforcement surface.

All review complexity lives upstream: the reusable workflow referenced by
these triggers clones this repository inside the CI runner at execution time.
Installing into a repo writes three minimally-correct trigger workflows —
plain configuration files (triggers, crons, thresholds) that the repo owns and
edits directly afterward:

- review-general.yml  — repo-wide general review (cron, push to main, dispatch)
- review-slop.yml     — repo-wide slop review   (cron, push to main, dispatch)
- review-pr.yml       — required test-ci plus parallel diff-scoped reviews on
                        every pull request, rendered for the declared profile

Existing files are never overwritten: once installed they are repo-owned
configuration. Installation also applies the GitHub-side required-check
contract, because QC setup is incomplete if branch protection can be skipped.
"""

import pathlib
import sys
from importlib.resources import files

from ai_review_ci.gates import SUPPORTED_PROFILES, protect_branch

TEMPLATES = ("review-general.yml", "review-slop.yml", "review-pr.yml")
SCAFFOLD_FILES = ("justfile",)
PR_TEMPLATE = "pull_request_template.md"
# The canonical aislop policy, distributed into every governed repo (#228).
# aislop has no --config flag; it reads .aislop/config.yml from the scanned
# directory root, so distribution means writing the file into the target repo.
AISLOP_CONFIG = ".aislop/config.yml"
DEFAULT_INFRA_REF = "main"
# The exact doctor surfaces whose convergence --skip-scaffold defers to `doctor`:
# a brownfield repo keeps its own non-delegating justfile, so its delegation and
# conformance findings are expected under adoption and must NOT fail the install.
# Every other surface (justfile_contract, profile, workflow, workflow_ref,
# branch_protection) stays fatal.
DEFERRED_SCAFFOLD_SURFACES = ("justfile_contract", "justfile_delegation", "justfile_conformance")


def _validate_profile(profile: str) -> None:
    if profile not in SUPPORTED_PROFILES:
        print(
            f"FATAL: unsupported project profile {profile!r}; expected one of: {', '.join(SUPPORTED_PROFILES)}",
            file=sys.stderr,
        )
        sys.exit(1)


def _validate_delivery(delivery: str) -> None:
    if delivery not in {"sarif", "issues"}:
        print(f"FATAL: unsupported review delivery {delivery!r}; expected sarif or issues", file=sys.stderr)
        sys.exit(1)


def _git_repo_root(target: pathlib.Path) -> pathlib.Path:
    target = target.resolve()
    if not (target / ".git").exists():
        print(f"FATAL: {target} is not a git repository root", file=sys.stderr)
        sys.exit(1)
    return target


def _template_text(
    name: str,
    profile: str,
    ref: str = DEFAULT_INFRA_REF,
    delivery: str = "sarif",
) -> str:
    _validate_delivery(delivery)
    source_name = "review-pr-bun-playwright.yml" if name == "review-pr.yml" and profile == "bun-playwright" else name
    text = (files("ai_review_ci") / "templates" / source_name).read_text()
    return text.replace("{{ profile }}", profile).replace("{{ ref }}", ref).replace("{{ delivery }}", delivery)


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
    existing = [name for name in SCAFFOLD_FILES if (target / name).exists()]
    if existing:
        print(
            f"FATAL: refusing to overwrite existing scaffold target(s) in {target}: {', '.join(existing)}",
            file=sys.stderr,
        )
        sys.exit(1)
    for name in SCAFFOLD_FILES:
        (target / name).write_text(_scaffold_text(profile, name, branch=branch, ref=ref, release_channel=release_channel))
        print(f"installed {name}")


def _write_trigger_workflows(
    target: pathlib.Path,
    profile: str,
    ref: str = DEFAULT_INFRA_REF,
    delivery: str = "sarif",
) -> None:
    """Write the repo-owned trigger workflow files."""
    _validate_profile(profile)
    _validate_delivery(delivery)
    target = _git_repo_root(target)

    wf_dir = target / ".github" / "workflows"
    existing = [n for n in TEMPLATES if (wf_dir / n).exists()]
    if existing:
        print(
            f"FATAL: already installed in {target}: {', '.join(existing)} — these are repo-owned configuration; edit them directly, or remove them first to re-initialize.",
            file=sys.stderr,
        )
        sys.exit(1)

    wf_dir.mkdir(parents=True, exist_ok=True)
    for name in TEMPLATES:
        (wf_dir / name).write_text(_template_text(name, profile, ref, delivery))
        print(f"installed .github/workflows/{name}")


def _write_pr_template(target: pathlib.Path) -> None:
    """Write the policy-alignment PR template.

    Installing this template opts the repo into gate enforcement: the marker it
    carries is what `check_pr_description` requires in every PR body, so the
    affirmation section cannot be deleted to bypass the gate.
    """
    target = _git_repo_root(target)
    dest = target / ".github" / PR_TEMPLATE
    if dest.exists():
        print(
            f"FATAL: {dest} already exists — this PR template is repo-owned configuration; edit it directly, or remove it first to re-initialize.",
            file=sys.stderr,
        )
        sys.exit(1)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        (files("ai_review_ci") / "templates" / PR_TEMPLATE).read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    print(f"installed .github/{PR_TEMPLATE}")


def _write_review_guidelines(target: pathlib.Path) -> None:
    """Write/idempotently update the canonical ``# Review Guidelines`` section (#232).

    ai-review-ci owns distributing that canonical section (#215): a freshly-installed repo
    must PASS its own doctor review-guidelines gate, not fail it until someone hand-copies the
    section. Unlike the other install writes this is an upsert, never a refuse-on-exists —
    an existing AGENTS.md keeps all its other content and just gets the section
    inserted/refreshed. Sources the text from ``load_canonical_review_guidelines()`` so there
    is one copy of the canonical, and re-running neither duplicates nor drifts it.
    """
    from ai_review_ci.review_guidelines import load_canonical_review_guidelines, upsert_review_guidelines_section

    target = _git_repo_root(target)
    dest = target / "AGENTS.md"
    existing = dest.read_text(encoding="utf-8") if dest.is_file() else None
    dest.write_text(upsert_review_guidelines_section(existing, load_canonical_review_guidelines()), encoding="utf-8")
    print(f"installed # {'updated' if existing else 'created'} Review Guidelines section in AGENTS.md")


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
    a missing trigger or branch protection — is still fatal, so the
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
    repo: str,
    branch: str,
    profile: str,
    ref: str = DEFAULT_INFRA_REF,
    release_channel: str = DEFAULT_INFRA_REF,
    skip_scaffold: bool = False,
    delivery: str = "sarif",
) -> None:
    """Install the review trigger workflows and required branch protection.

    Args:
        target: Target repository root (default: current directory).
        repo: GitHub repository in owner/name form.
        branch: Branch name protected by the required QC gates.
        profile: Curated project profile to enforce.
        ref: ai-review-ci git ref used by installed workflows.
        release_channel: Human-readable ai-review-ci release channel recorded in the justfile contract.
        skip_scaffold: Brownfield adoption path. A repo that predates ai-review-ci
            already owns a top-level justfile, and the scaffold step refuses to
            overwrite it. Pass this to skip writing the delegation scaffold and
            still install the triggers and branch protection; justfile
            convergence is then left to `doctor` findings. Without it a
            pre-existing scaffold target remains a hard error (the accidental
            unsafe-overwrite case).
        delivery: Findings ledger delivery: `sarif` for GitHub code scanning
            (the default for eligible repositories), or `issues` for the
            fingerprint-tracked GitHub issues ledger.
    """
    target = target.resolve()
    _validate_delivery(delivery)
    if not skip_scaffold:
        _write_scaffold(target, profile, branch=branch, ref=ref, release_channel=release_channel)
    _write_trigger_workflows(target, profile, ref, delivery)
    _write_aislop_config(target)
    # PR template last among local writes: it is the opt-in signal for gate
    # enforcement, so create it only after profile validation and every other
    # repo-owned-file conflict has already passed. A failed install must not leave
    # a repo opted into PR-description enforcement.
    _write_pr_template(target)
    # Distribute the canonical review guidance so the just-installed repo passes its own
    # doctor review-guidelines gate instead of failing it (#232).
    _write_review_guidelines(target)
    protect_branch(repo, branch, profile)
    _prove_installation(target, skip_scaffold=skip_scaffold)

    print(
        "\nDone. Commit the installed files; they are now repo-owned "
        "configuration — edit crons, branches, and upstream refs directly.\n"
        "Requirements: GitHub code scanning enabled for SARIF delivery, or "
        "issues enabled for issues delivery; branch protection must require "
        f"the ai-review-ci deterministic gates for {profile}."
    )
