infra := justfile_directory() / ".."
configs := infra / "tool-configs"
artifacts := infra / "tool-artifacts"
justfiles := infra / "justfiles"

[private]
default:
	@just test-commit

_rust-qc-files:
	#!/usr/bin/env bash
	set -euo pipefail
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_dirs=()
	if [ -n "$exclude_dirs_output" ]; then
		mapfile -t exclude_dirs <<<"$exclude_dirs_output"
	fi
	exclude_args=()
	for dir in "${exclude_dirs[@]}"; do
		exclude_args+=(-not -path "*/$dir/*")
	done
	find . -name '*.rs' "${exclude_args[@]}"

_rust-cargo-manifests:
	#!/usr/bin/env bash
	set -euo pipefail
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_dirs=()
	if [ -n "$exclude_dirs_output" ]; then
		mapfile -t exclude_dirs <<<"$exclude_dirs_output"
	fi
	exclude_args=()
	for dir in "${exclude_dirs[@]}"; do
		exclude_args+=(-not -path "*/$dir/*")
	done
	find . -name 'Cargo.toml' "${exclude_args[@]}" | sort

# The manifests that a cargo command needs to reach each package once with
# `--workspace`: one for each workspace, and one for each package outside any. A
# command run on every manifest compiles and tests each member of a virtual
# workspace twice, once from the root and once from its own directory.
_rust-workspace-manifests:
	#!/usr/bin/env bash
	set -euo pipefail
	cargo_manifests_output="$(just --justfile {{justfile()}} -d . _rust-cargo-manifests)"
	if [ -z "$cargo_manifests_output" ]; then
		exit 0
	fi
	mapfile -t cargo_manifests <<<"$cargo_manifests_output"
	workspace_manifests=()
	for manifest in "${cargo_manifests[@]}"; do
		workspace_manifests+=("$(cargo locate-project --workspace --message-format plain --manifest-path "$manifest")")
	done
	printf '%s\n' "${workspace_manifests[@]}" | sort -u

_check-rust-project:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: Rust project preflight check ==="
	echo "# Validates project structure, test presence, and QC config isolation"
	failed=0
	missing_tests=0
	cargo_manifests_output="$(just --justfile {{justfile()}} -d . _rust-cargo-manifests)"
	cargo_manifests=()
	if [ -n "$cargo_manifests_output" ]; then
		mapfile -t cargo_manifests <<<"$cargo_manifests_output"
	fi
	if [ "${#cargo_manifests[@]}" -eq 0 ]; then
		echo "ERROR: Rust project must have at least one Cargo.toml file."
		failed=1
	fi
	if ! find . -type d -name tests -not -path '*/target/*' -not -path '*/.git/*' | grep -q .; then
		if ! rg -l '#\[test\]' --glob '*.rs' --glob '!**/target/**' >/dev/null 2>&1; then
			echo "ERROR: Rust project must have tests. No tests/ directory and no #[test] functions found."
			missing_tests=1
		fi
	fi
	if [ "$missing_tests" -ne 0 ]; then
		"{{artifacts}}/scripts/emit-test-writing-directive.sh"
		exit 1
	fi
	if [ "$failed" -ne 0 ]; then
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	echo "Rust project configuration OK"

_normalize-common:
	#!/usr/bin/env bash
	set -euo pipefail
	just -f {{justfiles}}/shared.just -d . _normalize-common

_normalize:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: cargo fmt auto-format ==="
	echo "# Formats Rust source before clippy, rustfmt --check, and tests run"
	cargo_manifests_output="$(just --justfile {{justfile()}} -d . _rust-cargo-manifests)"
	cargo_manifests=()
	if [ -n "$cargo_manifests_output" ]; then
		mapfile -t cargo_manifests <<<"$cargo_manifests_output"
	fi
	if [ "${#cargo_manifests[@]}" -eq 0 ]; then
		echo "ERROR: cargo fmt: no Cargo.toml found anywhere in this Rust project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	for manifest in "${cargo_manifests[@]}"; do
		if cargo fmt --all --manifest-path "$manifest"; then
			:
		else
			ec=$?
			echo "ERROR: cargo fmt failed for $manifest."
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit $ec
		fi
	done

# The sweep bounds the disk that a workstation's target directories take. A
# GitHub runner is discarded after its job, and rust-cache prunes `target` when
# it saves it. There the size cap would delete the oldest units, which are the
# compiled dependencies that the cache is for.
_rust-sweep:
	#!/usr/bin/env bash
	set -euo pipefail
	if [ "${GITHUB_ACTIONS:-}" = true ]; then
		echo "rust-sweep: not run on a GitHub runner; rust-cache prunes the target directory."
		exit 0
	fi
	uv run --project {{infra}} ai-review-ci rust-sweep --target .

_rust-build *args:
	#!/usr/bin/env bash
	set -euo pipefail
	trap 'just --justfile {{justfile()}} -d . _rust-sweep' EXIT
	if [ -f Cargo.toml ] || [[ " {{args}} " == *" --manifest-path "* ]]; then
		cargo build {{args}}
	else
		cargo_manifests_output="$(just --justfile {{justfile()}} -d . _rust-cargo-manifests)"
		if [ -z "$cargo_manifests_output" ]; then
			echo "ERROR: cargo build: no Cargo.toml found anywhere in this Rust project."
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
		mapfile -t cargo_manifests <<<"$cargo_manifests_output"
		for manifest in "${cargo_manifests[@]}"; do
			cargo build --manifest-path "$manifest" {{args}}
		done
	fi

_clippy:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	trap 'just --justfile {{justfile()}} -d . _rust-sweep' EXIT
	echo "============================="
	echo "=== Running: clippy Rust linting ==="
	echo "# Runs cargo clippy with deny-level warnings"
	rust_files_output="$(just --justfile {{justfile()}} -d . _rust-qc-files)"
	rust_files=()
	if [ -n "$rust_files_output" ]; then
		mapfile -t rust_files <<<"$rust_files_output"
	fi
	if [ "${#rust_files[@]}" -eq 0 ]; then
		echo "ERROR: clippy: no Rust files found in a Rust project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	cargo_manifests_output="$(just --justfile {{justfile()}} -d . _rust-workspace-manifests)"
	cargo_manifests=()
	if [ -n "$cargo_manifests_output" ]; then
		mapfile -t cargo_manifests <<<"$cargo_manifests_output"
	fi
	if [ "${#cargo_manifests[@]}" -eq 0 ]; then
		echo "ERROR: cargo clippy: no Cargo.toml found anywhere in this Rust project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	for manifest in "${cargo_manifests[@]}"; do
		cargo clippy --manifest-path "$manifest" --workspace --all-targets --all-features -- -D warnings
	done

_rustfmt:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: rustfmt formatting check ==="
	echo "# Checks Rust source formatting against rustfmt defaults"
	rust_files_output="$(just --justfile {{justfile()}} -d . _rust-qc-files)"
	rust_files=()
	if [ -n "$rust_files_output" ]; then
		mapfile -t rust_files <<<"$rust_files_output"
	fi
	if [ "${#rust_files[@]}" -eq 0 ]; then
		echo "ERROR: rustfmt: no Rust files found in a Rust project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	cargo_manifests_output="$(just --justfile {{justfile()}} -d . _rust-cargo-manifests)"
	cargo_manifests=()
	if [ -n "$cargo_manifests_output" ]; then
		mapfile -t cargo_manifests <<<"$cargo_manifests_output"
	fi
	if [ "${#cargo_manifests[@]}" -eq 0 ]; then
		echo "ERROR: cargo fmt: no Cargo.toml found anywhere in this Rust project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	for manifest in "${cargo_manifests[@]}"; do
		cargo fmt --all --manifest-path "$manifest" --check
	done

_cargo-test:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	trap 'just --justfile {{justfile()}} -d . _rust-sweep' EXIT
	echo "============================="
	echo "=== Running: cargo test ==="
	echo "# Runs Rust unit and integration tests"
	cargo_manifests_output="$(just --justfile {{justfile()}} -d . _rust-workspace-manifests)"
	cargo_manifests=()
	if [ -n "$cargo_manifests_output" ]; then
		mapfile -t cargo_manifests <<<"$cargo_manifests_output"
	fi
	if [ "${#cargo_manifests[@]}" -eq 0 ]; then
		echo "ERROR: cargo test: no Cargo.toml found — Rust project must have one."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	for manifest in "${cargo_manifests[@]}"; do
		cargo test --manifest-path "$manifest" --workspace --all-features
	done

_codeql:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: codeql security analysis (Rust) ==="
	echo "# GitHub's static analysis engine for code quality and security vulnerabilities"
	cargo_manifests_output="$(just --justfile {{justfile()}} -d . _rust-cargo-manifests)"
	cargo_manifests=()
	if [ -n "$cargo_manifests_output" ]; then
		mapfile -t cargo_manifests <<<"$cargo_manifests_output"
	fi
	if [ "${#cargo_manifests[@]}" -eq 0 ]; then
		echo "ERROR: codeql: no Cargo.toml found anywhere in this Rust project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	for manifest in "${cargo_manifests[@]}"; do
		cargo clean --manifest-path "$manifest"
	done
	project_root="$(pwd -P)"
	project_slug="$(printf '%s' "$project_root" | sed 's#[^A-Za-z0-9._-]#_#g')"
	codeql_root="${XDG_CACHE_HOME:-$HOME/.cache}/quality-control/codeql/$project_slug"
	db="$codeql_root/codeql-db"
	report="$codeql_root/codeql-report.sarif"
	mkdir -p "$codeql_root"
	codeql database create "$db" --overwrite --language=rust --source-root="$project_root"
	codeql database analyze "$db" --format=sarif-latest --output="$report"
	echo "CodeQL SARIF report: $report"

_jscpd:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: jscpd copy-paste detection ==="
	echo "# Finds duplicate code blocks across Rust files"
	rust_files_output="$(just --justfile {{justfile()}} -d . _rust-qc-files)"
	rust_files=()
	if [ -n "$rust_files_output" ]; then
		mapfile -t rust_files <<<"$rust_files_output"
	fi
	if [ "${#rust_files[@]}" -eq 0 ]; then
		echo "ERROR: jscpd: no Rust files found."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	npx -y jscpd --config {{configs}}/jscpd.json \
		--format rust \
		"${rust_files[@]}"

_lizard:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: lizard complexity analysis (Rust) ==="
	echo "# Computes cyclomatic complexity number (CCN), line count, and parameter count"
	rust_files_output="$(just --justfile {{justfile()}} -d . _rust-qc-files)"
	rust_files=()
	if [ -n "$rust_files_output" ]; then
		mapfile -t rust_files <<<"$rust_files_output"
	fi
	if [ "${#rust_files[@]}" -eq 0 ]; then
		echo "ERROR: lizard: no Rust files found in a Rust project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_dirs=()
	if [ -n "$exclude_dirs_output" ]; then
		mapfile -t exclude_dirs <<<"$exclude_dirs_output"
	fi
	lizard_excludes=()
	for dir in "${exclude_dirs[@]}"; do
		lizard_excludes+=(-x "*/$dir/*")
	done
	uvx --from lizard lizard -l rust -C 7 -L 150 -a 5 -i 0 \
		"${lizard_excludes[@]}" \
		"${rust_files[@]}"

_doctor-preflight:
	#!/usr/bin/env bash
	set -euo pipefail
	uv run --project {{infra}} ai-review-ci doctor-preflight --target .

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
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" rust

[doc("Report whole-repository quality debt on the scheduled audit.")]
[private]
ambient:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" rust --tier ambient
