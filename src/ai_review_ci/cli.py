"""Cyclopts CLI for deterministic ai-review-ci controls.

Presentation layer only: every subcommand is a typed function imported from
its logic module and registered here. Help text comes from those functions'
docstrings.

Subcommands:
- install          — write the QC scaffold and push-triggered diagnostics workflows
- red-commit        — verify a staged behavioral failure and commit with active hooks
- local-check       — check the staged or outgoing change within the time budget of the fast loop
- install-labels    — create/update the canonical label taxonomy on a target repo
- check-profile    — fail if a target repo does not match its curated profile
- check-staged-bypass — fail if staged added lines introduce validator bypasses
- check-justfile   — fail if a target justfile violates the baseline contract
- audit-closures   — reconcile completed issue closures against the closer's diff
- tripwire-index — print the derived maintainer-only tripwire inventory
- check-tripwire-index — validate tripwire/policy/remediation index integrity
- doctor-ci       — validate repository-owned doctor checks for CI
- doctor-preflight — validate local justfile/profile health before code QC
- doctor-schema    — dump the JSON Schema for the doctor payload
- graphify-setup   — install Graphify if needed and index the caller
- graphify-refresh — update the caller's local graph from disk
- graphify-check   — require a readable, nonempty local graph
- rust-sweep       — prune stale Cargo build units and cap target disk usage
- repo-sweep       — remove stale scratch, cache and build output that Git ignores
- check-rust-build-cleanup — fail if Rust build recipes omit central cleanup
- timing-publish   — move finalized timing runs into the Dropbox archive, off the host's disks
"""

from cyclopts import App

from ai_review_ci.doctor import check_justfile, doctor, doctor_ci, doctor_preflight, doctor_schema, version_command
from ai_review_ci.gates import check_profile, check_staged_bypass
from ai_review_ci.graphify import graphify_check, graphify_refresh, graphify_setup
from ai_review_ci.install import install
from ai_review_ci.issue_close_audit_gh import audit_closures
from ai_review_ci.labels import install_labels
from ai_review_ci.local_check import local_check
from ai_review_ci.red_commit import red_commit
from ai_review_ci.repo_sweep import repo_sweep
from ai_review_ci.rust_sweep import check_rust_build_cleanup, rust_sweep
from ai_review_ci.timing import timing_publish
from ai_review_ci.tripwire_index import check_tripwire_index, tripwire_index

app = App(
    name="ai-review-ci",
    help="Centrally managed deterministic review QC.",
)

app.command(install)
app.command(red_commit, name="red-commit")
app.command(local_check)
app.command(install_labels)
app.command(version_command, name="version")
app.command(doctor)
app.command(doctor_ci, name="doctor-ci")
app.command(doctor_preflight, name="doctor-preflight")
app.command(doctor_schema)
app.command(graphify_setup)
app.command(graphify_refresh)
app.command(graphify_check)
app.command(check_profile)
app.command(check_staged_bypass)
app.command(check_justfile)
app.command(rust_sweep, name="rust-sweep")
app.command(repo_sweep, name="repo-sweep")
app.command(check_rust_build_cleanup, name="check-rust-build-cleanup")
app.command(audit_closures, name="audit-closures")
app.command(tripwire_index, name="tripwire-index")
app.command(check_tripwire_index, name="check-tripwire-index")
app.command(timing_publish, name="timing-publish")


def main() -> None:
    """Entry point for the ai-review-ci console script."""
    app()


if __name__ == "__main__":
    main()
