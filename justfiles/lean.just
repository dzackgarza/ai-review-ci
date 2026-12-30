[doc("Show available Lean checks.")]
[private]
default:
    @just -f {{quote(justfile())}} -d . --list

[doc("Elaborate one Lean file against prepared imports without building them.")]
check-file file:
    @python3 {{quote(infra / "scripts/test-focus.py")}} --runner lean --file {{quote(file)}}

[doc("Compile and lint the staged Lean files and their direct importers, incrementally, then run the declaration linters of Batteries (README, Lean QC) on the staged modules, all within 60 seconds. A `No result` line is not evidence: a task then names a focused command that gives a result.")]
[private]
test-commit:
    @just -f {{justfiles}}/shared.just -d . _local-check staged

[doc("Compile and lint the outgoing Lean files and all their importers, incrementally, then run the declaration linters of Batteries on the outgoing modules, all within the measured push budget (README, Lean QC). A `No result` line is not evidence: a task then names a focused command that gives a result.")]
[private]
test-push:
    @AI_REVIEW_CI_LOCAL_BUDGET="${AI_REVIEW_CI_LOCAL_BUDGET:-80}" just -f {{justfiles}}/shared.just -d . _local-check push

[doc("Run the full profile correctness and quality checks in CI.")]
[private]
test-ci:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" lean

[doc("Prepare the locked dependencies with the Mathlib cache, then build the default targets.")]
[private]
_lean-build:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	if jq -e '.packages[] | select(.name == "mathlib")' lake-manifest.json >/dev/null; then
		lake exe cache get
	fi
	lake build

[doc("Report every Lean linter warning of the default targets, then run the lint driver that the project configures.")]
[private]
_lean-lint:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	status=0
	lake build --wfail || status=$?
	if lake check-lint; then
		lake lint || status=$?
	fi
	exit "$status"

infra := justfile_directory() / ".."
justfiles := infra / "justfiles"
artifacts := infra / "tool-artifacts"

[doc("Reject sorry declarations in Lean sources, excluding sanctioned conjecture files.")]
[private]
lean-no-sorry:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "=== Running: Lean no-sorry scan ==="
	if ! command -v rg >/dev/null 2>&1; then
		echo "ERROR: Lean no-sorry scan requires rg (ripgrep); install it from https://github.com/BurntSushi/ripgrep" >&2
		exit 127
	fi
	rg_status=0
	files="$(rg --files --glob '*.lean' --glob '!*.conjecture*' --glob '!**/AiReviewCi/Answer.lean' .)" || rg_status=$?
	if [ "$rg_status" -gt 1 ]; then
		echo "ERROR: rg exited $rg_status; the sorry scan did not run." >&2
		exit "$rg_status"
	fi
	if [ -n "$files" ]; then
		mapfile -t lean_files <<<"$files"
		python3 "{{artifacts}}/scripts/lean_sorry_scan.py" "${lean_files[@]}" || {
			echo "ERROR: Lean source contains sorry declarations." >&2
			exit 1
		}
	fi
	echo "No sorry declarations in tracked Lean sources."

[doc("Run the shared semgrep gate, including Lean referent checks.")]
[private]
lean-semgrep:
	just -f {{justfiles}}/shared.just -d . _semgrep

[doc("Run the target repository's kernel-axiom audit.")]
[private]
lean-axiom-audit:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	if ! just --dry-run _lean-axiom-audit >/dev/null 2>&1; then
		echo "ERROR: Lean QC requires a target-private _lean-axiom-audit recipe." >&2
		exit 1
	fi
	just _lean-axiom-audit

[doc("Run the composed Lean source, policy, and kernel-axiom checks.")]
[private]
lean-qc: lean-no-sorry lean-semgrep lean-axiom-audit
