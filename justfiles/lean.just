[doc("Check supported staged syntax and report every unexamined file kind.")]
[private]
test-commit:
    @just -f {{justfiles}}/shared.just -d . _local-check staged

[doc("Check supported outgoing committed syntax and report every unexamined file kind.")]
[private]
test-push:
    @just -f {{justfiles}}/shared.just -d . _local-check push

[doc("Run the full profile correctness and quality checks in CI.")]
[private]
test-ci:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" lean

[private]
_lean-staged-check:
	#!/usr/bin/env bash
	set -euo pipefail
	mapfile -d '' lean_files < <(git diff --cached --name-only --diff-filter=ACMR -z -- '*.lean')
	[ "${#lean_files[@]}" -gt 0 ] || {
		echo "No staged Lean files found"
		exit 0
	}
	for file in "${lean_files[@]}"; do
		git show ":$file" | python3 "{{artifacts}}/scripts/lean_sorry_scan.py" --stdin "$file" || {
			echo "ERROR: staged Lean source contains sorry declarations." >&2
			exit 1
		}
	done
	echo "Staged Lean source contains no sorry declarations"

[private]
_lean-build:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	if jq -e '.packages[] | select(.name == "mathlib")' lake-manifest.json >/dev/null; then
		lake exe cache get
	fi
	lake build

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
