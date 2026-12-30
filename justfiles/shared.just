infra := justfile_directory() / ".."
configs := infra / "tool-configs"
artifacts := infra / "tool-artifacts"

import "agent-temps.just"
import "graphify.just"

[private]
_local-check mode:
	@python3 {{infra}}/scripts/local-check.py {{mode}}

_format-structured-text:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: structured text formatting ==="
	echo "# Formats Markdown (flowmark), JSON, and YAML (prettier) before agents spend time on whitespace"
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_pathspecs=()
	if [ -n "$exclude_dirs_output" ]; then
		while IFS= read -r dir; do
			exclude_pathspecs+=(":(exclude,glob)**/$dir/**")
		done <<<"$exclude_dirs_output"
	fi
	if just --variables | tr ' ' '\n' | grep -x ai_review_ci_format_scheduled_dirs >/dev/null; then
		for dir in $(just --evaluate ai_review_ci_format_scheduled_dirs); do
			exclude_pathspecs+=(":(exclude)$dir")
		done
	fi
	md_files=()
	data_files=()
	while IFS= read -r -d '' file; do
		case "$file" in
			AGENTS.md|*/AGENTS.md) ;;
			test/*|*/test/*|tests/*|*/tests/*) ;;
			assets/attachments/extracted/*|assets/attachments/*_extracted.md) ;;
			*.md|*.markdown) md_files+=("$file") ;;
			*.json|*.jsonc|*.yaml|*.yml) data_files+=("$file") ;;
		esac
	done < <(git diff --cached --name-only --diff-filter=ACMR -z -- . "${exclude_pathspecs[@]}")
	commit_index="${GIT_INDEX_FILE:-}"
	declare -A unstaged=()
	while IFS= read -r -d '' file; do
		unstaged["$file"]=1
	done < <(git diff --name-only -z)
	restage=()
	partial=()
	for file in "${md_files[@]}" "${data_files[@]}"; do
		if [ -z "${unstaged["$file"]:-}" ]; then
			restage+=("$file")
		else
			partial+=("$file")
		fi
	done
	repository_root="$(git rev-parse --show-toplevel)"
	unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_PREFIX GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_COMMON_DIR
	if [ "${#md_files[@]}" -eq 0 ] && [ "${#data_files[@]}" -eq 0 ]; then
		echo "No staged Markdown, JSON, or YAML files found"
		exit 0
	fi
	if [ "${#md_files[@]}" -gt 0 ]; then
		printf '%s\0' "${md_files[@]}" | xargs -0 \
			uvx --from 'git+https://github.com/dzackgarza/flowmark.git' flowmark \
			--inplace --nobackup --semantic --no-respect-gitignore
	fi
	if [ "${#data_files[@]}" -gt 0 ]; then
		printf '%s\0' "${data_files[@]}" | xargs -0 \
			npx -y prettier --write --config {{configs}}/prettier-global.json
	fi
	if [ "${#restage[@]}" -gt 0 ]; then
		printf '%s\0' "${restage[@]}" | GIT_INDEX_FILE="${commit_index:-$(git -C "$repository_root" rev-parse --git-path index)}" \
			xargs -0 git -C "$repository_root" add --
	fi
	if [ "${#partial[@]}" -gt 0 ]; then
		echo "WARNING: formatted but not staged, since these files have unstaged changes:" >&2
		printf '  %s\n' "${partial[@]}" >&2
	fi

_semgrep-autofix:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: semgrep auto-fix ==="
	echo "# Applies Semgrep autofixes to the staged files; the ambient tier scans the whole tree"
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_pathspecs=(":(exclude,glob)**/*.html")
	exclude_args=("--exclude=*.html" "--exclude=**/*.html")
	if [ -n "$exclude_dirs_output" ]; then
		while IFS= read -r dir; do
			exclude_pathspecs+=(":(exclude,glob)**/$dir/**")
			exclude_args+=("--exclude=$dir")
		done <<<"$exclude_dirs_output"
	fi
	if just --variables | tr ' ' '\n' | grep -x ai_review_ci_format_scheduled_dirs >/dev/null; then
		for dir in $(just --evaluate ai_review_ci_format_scheduled_dirs); do
			exclude_pathspecs+=(":(exclude)$dir")
		done
	fi
	staged_manifest="$(mktemp -t semgrep-autofix-staged.XXXXXX)"
	git diff --cached --name-only --diff-filter=ACMR -z -- . "${exclude_pathspecs[@]}" >"$staged_manifest"
	if [ ! -s "$staged_manifest" ]; then
		rm -f -- "$staged_manifest"
		echo "semgrep autofix: no staged files."
		exit 0
	fi
	restage=()
	while IFS= read -r -d '' file; do
		if git diff --quiet -- "$file"; then
			restage+=("$file")
		fi
	done <"$staged_manifest"
	scan_log="$(mktemp -t semgrep-autofix.XXXXXX)"
	trap 'rm -f -- "$scan_log" "$staged_manifest"' EXIT
	if xargs -0 "{{artifacts}}/scripts/semgrep-with-qc-ignores.sh" \
		"{{artifacts}}/scripts/read_qc_excludes.py" \
		"{{configs}}/qc-excludes.toml" \
		-- \
		uvx --from semgrep semgrep scan \
		--config={{configs}}/semgrep.yml \
		--config=p/ci \
		--exclude=codeql-db \
		"${exclude_args[@]}" \
		--scan-unknown-extensions \
		--autofix <"$staged_manifest" >"$scan_log" 2>&1; then
		grep -E '^(Ran [0-9]+ rules|.*files? (modified|left unchanged) by autofix)' "$scan_log" || true
		findings="$(grep -cE '^\s+❯❯❱ ' "$scan_log" || true)"
		echo "semgrep autofix: ${findings:-0} advisory finding group(s); CI-tier verification owns them"
		if [ "${#restage[@]}" -gt 0 ]; then
			printf '%s\0' "${restage[@]}" | xargs -0 git add --
		fi
	else
		ec=$?
		echo ""
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		echo "  ERROR: semgrep auto-fix failed to run."
		echo "  Fix the QC tooling or Semgrep invocation before rerunning project checks."
		cat "$scan_log"
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_normalize-common: _format-structured-text _semgrep-autofix
	#!/usr/bin/env bash
	set -euo pipefail
	echo "Common normalization completed"

_check-envrc:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: environment config check ==="
	echo "# Validates .envrc presence and env var hygiene"
	failed=0
	if [ ! -f ".envrc" ]; then
		echo "ERROR: No .envrc file in project root."
		echo "       Create an .envrc with all required environment variables,"
		echo "       then run 'direnv allow' to load it."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if [ -z "${DIRENV_CONFIGURED_CORRECTLY:-}" ]; then
		echo "ERROR: DIRENV_CONFIGURED_CORRECTLY is not set."
		echo "       The repo's .envrc must either use 'source_up' to inherit"
		echo "       the parent environment (which sources ~/.envrc), or explicitly"
		echo "       source \$HOME/.envrc to make the global env vars available."
		echo "       Then run 'direnv allow' to load the configuration."
		echo ""
		echo "       The justfile must NEVER define env vars via 'export'."
		echo "       All environment variables must be defined in .envrc files."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if find . -maxdepth 3 -name '.env*' -not -name '.envrc' -not -name '*.example' -type f -not -path '*/.git/*' -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
		echo "ERROR: Found .env files — these are env var definitions that belong in .envrc."
		find . -maxdepth 3 -name '.env*' -not -name '.envrc' -not -name '*.example' -type f -not -path '*/.git/*' -not -path '*/node_modules/*' 2>/dev/null
		echo "       Move these variables to .envrc and delete the .env files."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	for script in $(find . -maxdepth 3 -name '*.sh' -type f -not -path '*/.git/*' -not -path '*/node_modules/*' 2>/dev/null); do
		if grep -n '^[[:space:]]*export [A-Za-z_][A-Za-z0-9_]*=' "$script" 2>/dev/null; then
			echo "ERROR: $script defines environment variables via 'export VAR=value'."
			echo "       All env vars must be centralized in .envrc."
			echo "       Move these exports to .envrc and run 'direnv allow'."
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
	done
	for jf in "justfile" "Justfile"; do
		[ ! -f "$jf" ] && continue
		if grep -n '^export ' "$jf" 2>/dev/null; then
			echo "ERROR: $jf defines environment variables via 'export'."
			echo "       All env vars must be centralized in .envrc."
			echo "       Move these exports to .envrc and run 'direnv allow'."
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
		break
	done
	echo "Environment configuration OK"

_no-bypass:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: bypass comment detection ==="
	echo "# Blocks staged changes from hiding QC issues via bypass comments"
	if ! uv run --project {{infra}} ai-review-ci check-staged-bypass; then
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

_check-no-local-qc-override:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: local QC override detection ==="
	echo "# Detects local config files that would override or duplicate global QC"
	failed=0
	for config in \
		semgrep.yml \
		.jscpd.json \
		.slopconfig.yaml \
		sgconfig.yml; do
		if [ -f "$config" ]; then
			echo "ERROR: Local QC override detected: $config — global QC owns this tool config."
			echo "       DELETE this file. The global config for this tool already exists in"
			echo "       ~/ai-review-ci/ and is authoritative for all projects."
			echo "       Do NOT copy or move this file to ~/ai-review-ci/ — that violates"
			echo "       QC isolation policy. If the global config needs to change, contact"
			echo "       the QC owner (dzack) to update it centrally."
			failed=1
		fi
	done
	if [ "$failed" -ne 0 ]; then
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	echo "No local QC overrides detected"

_ensure-qc-repo-current:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: QC repo freshness check ==="
	qc_root="{{infra}}"
	qc_branch="$(git -C "$qc_root" branch --show-current)"
	if [ -z "$qc_branch" ]; then
		echo "ERROR: QC repo is in detached HEAD mode; cannot auto-update deterministically."
		echo "       Update ~/ai-review-ci manually and rerun."
		echo "       Command: git -C ~/ai-review-ci pull"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if ! git -C "$qc_root" fetch --quiet --prune --tags origin; then
		echo "ERROR: QC repo auto-update check failed."
		echo "  Cannot fetch from origin for ~/ai-review-ci."
		echo "  UPDATE THE QC REPO FIRST before running project QC:"
		echo "  git -C ~/ai-review-ci pull"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if ! git -C "$qc_root" show-ref --verify --quiet "refs/remotes/origin/$qc_branch"; then
		echo "ERROR: No remote-tracking branch found: origin/$qc_branch"
		echo "  UPDATE THE QC REPO FIRST before running project QC:"
		echo "  git -C ~/ai-review-ci pull"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	behind_count="$(git -C "$qc_root" rev-list --count "HEAD..origin/$qc_branch")"
	if [ "$behind_count" -gt 0 ]; then
		echo "Global QC is behind by $behind_count commit(s) on origin/$qc_branch."
		echo "Attempting auto-update: git -C ~/ai-review-ci pull"
		if ! git -C "$qc_root" pull --ff-only; then
			echo "ERROR: Global QC auto-update failed (non-fast-forward or local changes)."
			echo "  UPDATE THE QC REPO FIRST before rerunning project checks:"
			echo "  git -C ~/ai-review-ci pull"
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
	fi
	echo "Global QC repo is current with origin/$qc_branch."

_semgrep:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: semgrep security pattern verification ==="
	echo "# Static analysis for code quality and fraud patterns after normalization"
	if revision="$(git rev-parse --verify HEAD 2>/dev/null)" && [ -z "$(git status --porcelain)" ]; then
		report_dir="$(git rev-parse --git-path ai-review-ci/semgrep)/$revision"
	else
		if ! report_dir="$(mktemp -d -t ai-review-ci-semgrep.XXXXXX)"; then
			echo "ERROR: semgrep cannot allocate its required review report directory" >&2
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
	fi
	mkdir -p "$report_dir"
	report_dir="$(cd "$report_dir" && pwd -P)"
	rm -f "$report_dir/head.raw.json" "$report_dir/head.json" "$report_dir/base.raw.json"
	echo "semgrep review reports: $report_dir"
	scan_semgrep() {
		if "{{artifacts}}/scripts/semgrep-with-qc-ignores.sh" \
			"{{artifacts}}/scripts/read_qc_excludes.py" \
			"{{configs}}/qc-excludes.toml" \
			-- uvx --from semgrep semgrep scan "$@"; then
			return 0
		else
			local rc=$?
			"{{artifacts}}/scripts/emit-triage-directive.sh" >&2
			return "$rc"
		fi
	}
	if [[ ${QC_TIER:-} != ambient && -n ${DIFF_COVER_BASE:-} ]] && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		if ! git rev-parse --verify "${DIFF_COVER_BASE}^{commit}" >/dev/null 2>&1; then
			echo "ERROR: semgrep: DIFF_COVER_BASE does not resolve: $DIFF_COVER_BASE" >&2
			exit 2
		fi
		exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
		is_excluded_qc_path() {
			local file="$1"
			local exclude_dir
			while IFS= read -r exclude_dir; do
				[ -n "$exclude_dir" ] || continue
				exclude_dir="${exclude_dir%/}"
				[[ "$file" == "$exclude_dir" || "$file" == "$exclude_dir"/* || "$file" == *"/$exclude_dir/"* ]] && return 0
			done <<< "$exclude_dirs_output"
			return 1
		}
		is_semgrep_pr_target() {
			local file="$1"
			case "$file" in
				justfile|Justfile|*.just)
					return 1
					;;
			esac
			return 0
		}
		changed_manifest="$(mktemp)"
		trap 'rm -f "$changed_manifest"' EXIT
		git diff --name-only --diff-filter=ACMR -z "${DIFF_COVER_BASE}...HEAD" -- . > "$changed_manifest"
		changed_files=()
		while IFS= read -r -d '' file; do
			[[ -f "$file" ]] || continue
			is_excluded_qc_path "$file" && continue
			is_semgrep_pr_target "$file" || continue
			changed_files+=("$file")
		done < "$changed_manifest"
		rm -f "$changed_manifest"
		if [ ${#changed_files[@]} -eq 0 ]; then
			echo "semgrep: no changed authored files."
			uv run {{artifacts}}/scripts/semgrep_report.py --empty-output "$report_dir/head.raw.json" --base "$DIFF_COVER_BASE"
			cp "$report_dir/head.raw.json" "$report_dir/head.json"
			exit 0
		fi
		head_json="$(mktemp)"
		base_json="$(mktemp)"
		base_tree="$(mktemp -d)"
		cleanup_semgrep_diff() {
			rm -f "$head_json" "$base_json"
			git worktree remove --force "$base_tree" >/dev/null 2>&1 || rm -rf "$base_tree"
		}
		trap cleanup_semgrep_diff EXIT
		scan_rc=0
		scan_semgrep \
			--json \
			--config={{configs}}/semgrep.yml \
			--config=p/ci \
			--exclude=codeql-db \
			--skip-unknown-extensions \
			"${changed_files[@]}" > "$head_json" || scan_rc=$?
		cp "$head_json" "$report_dir/head.raw.json"
		[ "$scan_rc" -eq 0 ] || exit "$scan_rc"
		exceptions_rc=0
		uv run {{artifacts}}/scripts/semgrep_exceptions.py {{configs}}/semgrep-exceptions.toml "$head_json" || exceptions_rc=$?
		cp "$head_json" "$report_dir/head.json"
		[ "$exceptions_rc" -le 1 ] || exit "$exceptions_rc"
		git worktree add --detach "$base_tree" "$DIFF_COVER_BASE" >/dev/null
		base_files=()
		for file in "${changed_files[@]}"; do
			[ -f "$base_tree/$file" ] && base_files+=("$file")
		done
		if [ ${#base_files[@]} -gt 0 ]; then
			(
				cd "$base_tree"
				scan_rc=0
				scan_semgrep \
					--json \
					--config={{configs}}/semgrep.yml \
					--config=p/ci \
					--exclude=codeql-db \
					--skip-unknown-extensions \
					"${base_files[@]}" > "$base_json" || scan_rc=$?
				cp "$base_json" "$report_dir/base.raw.json"
				exit "$scan_rc"
			)
		else
			uv run {{artifacts}}/scripts/semgrep_report.py --empty-output "$base_json" --base "$DIFF_COVER_BASE"
		fi
		cp "$base_json" "$report_dir/base.raw.json"
		uv run {{artifacts}}/scripts/semgrep_diff_gate.py --base-json "$base_json" --base-root "$base_tree" --head-json "$head_json" --head-root .
		exit 0
	fi
	scan_rc=0
	findings_json="$(mktemp)"
	trap 'rm -f "$findings_json"' EXIT
	scan_semgrep \
		--config={{configs}}/semgrep.yml \
		--config=p/ci \
		--exclude=codeql-db \
		--scan-unknown-extensions \
		--json-output="$findings_json" || scan_rc=$?
	cp "$findings_json" "$report_dir/head.raw.json"
	[ "$scan_rc" -eq 0 ] || exit "$scan_rc"
	trap 'cp "$findings_json" "$report_dir/head.json"; rm -f "$findings_json"' EXIT
	if uv run {{artifacts}}/scripts/semgrep_exceptions.py {{configs}}/semgrep-exceptions.toml "$findings_json"; then
		:
	else
		ec=$?
		echo ""
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		echo "  ERROR: semgrep found policy violations in project code."
		echo "  Review the Semgrep finding snippets above; they identify the target file, line, rule id, and offending source."
		echo "  Route POLICY.RUNTIME_DEFAULT and other POLICY.* findings through the QC triage directive below; do not silence or locally weaken QC."
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_ast-grep:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: ast-grep structural pattern scanning ==="
	echo "# Structural code pattern analysis for bridge-burning policy violations"
	sg_config="{{configs}}/ast-grep/sgconfig.yml"
	if [ -f "$sg_config" ]; then
		exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
		exclude_dirs=()
		if [ -n "$exclude_dirs_output" ]; then
			mapfile -t exclude_dirs <<<"$exclude_dirs_output"
		fi
		ast_grep_globs=()
		for dir in "${exclude_dirs[@]}"; do
			ast_grep_globs+=(--globs "!**/$dir/**")
		done
		if npx -y --package @ast-grep/cli ast-grep scan --config "$sg_config" "${ast_grep_globs[@]}" .; then
			:
		else
			ec=$?
			echo ""
			echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
			if [ "$ec" -eq 1 ]; then
				echo "  ERROR: ast-grep found pattern violations in project code."
				echo "  Fix the project code, not the QC tooling."
			else
				echo "  ERROR: ast-grep FAILED TO RUN (exit $ec). This is a QC TOOLING failure,"
				echo "  NOT a project-code violation. ast-grep did not complete a scan, so no"
				echo "  finding has been made about the project. Fix the QC tooling/environment"
				echo "  (e.g. ast-grep missing from PATH, broken npx resolution, or an invalid"
				echo "  ast-grep config at $sg_config). Do NOT edit project code in response to this."
			fi
			echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit $ec
		fi
	fi

_vibecheck:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_PREFIX GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_COMMON_DIR
	echo "============================="
	echo "=== Running: vibecheck anti-slop pattern detection ==="
	echo "# Runs qinnovates/vibecheck-slop-stopper via uvx against the project root"
	ignore_file=".ignore"
	had_preexisting_ignore=0
	ignore_backup=""
	if [ -L "$ignore_file" ]; then
		echo "ERROR: cannot temporarily install QC exclusions: $ignore_file is a symlink."
		echo "       Refusing to follow a user-owned symlink while configuring vibecheck."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if [ -e "$ignore_file" ]; then
		had_preexisting_ignore=1
		if ! ignore_backup="$(mktemp)" || ! cp "$ignore_file" "$ignore_backup"; then
			echo "ERROR: failed to back up existing $ignore_file before running vibecheck."
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
	fi
	restore_ignore() {
		if [ "$had_preexisting_ignore" -eq 1 ]; then
			cat "$ignore_backup" > "$ignore_file"
			rm -f "$ignore_backup"
		else
			rm -f "$ignore_file"
		fi
	}
	trap restore_ignore EXIT
	if [ "$had_preexisting_ignore" -eq 1 ]; then
		cat "$ignore_backup" > "$ignore_file"
	fi
	printf '\n' >> "$ignore_file"
	uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml >> "$ignore_file"
	if raw_output=$(uvx --from git+https://github.com/qinnovates/vibecheck-slop-stopper vibecheck . --severity high --json); then
		ec=0
	else
		ec=$?
	fi
	if ! echo "$raw_output" | jq -e . >/dev/null; then
		echo "$raw_output"
		echo ""
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		echo "  ERROR: vibecheck FAILED TO RUN (exit $ec). This is a QC TOOLING failure,"
		echo "  NOT a project-code violation. vibecheck did not return parseable JSON,"
		echo "  so no finding has been made about the project."
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit "$ec"
	fi
	head_vibecheck_json=$(mktemp)
	base_vibecheck_json=""
	base_worktree=""
	cleanup_vibecheck() {
		rm -f -- "$head_vibecheck_json"
		if [ -n "$base_vibecheck_json" ]; then
			rm -f -- "$base_vibecheck_json"
		fi
		if [ -n "$base_worktree" ]; then
			git worktree remove --force "$base_worktree" >/dev/null 2>&1 || true
		fi
		restore_ignore
	}
	trap cleanup_vibecheck EXIT
	printf '%s\n' "$raw_output" > "$head_vibecheck_json"
	base_args=()
	if [ "${QC_TIER:-}" = "test-ci" ] && [ -n "${DIFF_COVER_BASE:-}" ] && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		base_worktree=$(mktemp -d)
		rmdir "$base_worktree"
		git worktree add --detach "$base_worktree" "$DIFF_COVER_BASE" >/dev/null
		(
			cd "$base_worktree"
			if [ -L ".ignore" ]; then
				echo "ERROR: cannot temporarily install QC exclusions in base worktree: .ignore is a symlink."
				exit 1
			fi
			printf '\n' >> ".ignore"
			uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml >> ".ignore"
			if raw_base_output=$(uvx --from git+https://github.com/qinnovates/vibecheck-slop-stopper vibecheck . --severity high --json); then
				base_ec=0
			else
				base_ec=$?
			fi
			if ! echo "$raw_base_output" | jq -e . >/dev/null; then
				echo "$raw_base_output"
				echo ""
				echo "ERROR: base vibecheck failed to produce parseable JSON (exit $base_ec)."
				exit "$base_ec"
			fi
			printf '%s\n' "$raw_base_output"
		) > "$base_worktree/vibecheck-base.json"
		base_vibecheck_json=$(mktemp)
		cp "$base_worktree/vibecheck-base.json" "$base_vibecheck_json"
		base_args=(--base-json "$base_vibecheck_json" --base-root "$base_worktree")
	fi
	if ! uv run {{artifacts}}/scripts/vibecheck_gate.py --head-json "$head_vibecheck_json" --head-root "$PWD" "${base_args[@]}"; then
		echo ""
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

_slop:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	model_file="{{artifacts}}/models/slop_classifier.pkl"
	if [ ! -f "$model_file" ]; then
		echo "ERROR: ai-slop-detector ML model not found: $model_file"
		echo "  Run: uv run scripts/train_slop_model.py"
		echo "  (from the ai-review-ci repo root)"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	echo "============================="
	echo "=== Running: ai-slop-detector ML-based quality check ==="
	echo "# ML classifier for detecting AI-generated code patterns and low-quality implementations"
	# slopconfig.yaml sets churn_commit_window to 1. The churn count only orders the
	# hotspot list, which --ci-report does not print, and counting it over 200
	# commits makes git fetch each commit's trees one at a time in CI's checkout,
	# which leaves trees out: about a minute per run.
	if uvx ai-slop-detector "$(pwd -P)" \
		--project \
		--js \
		--config {{configs}}/slopconfig.yaml \
		--verbose \
		--ci-mode hard \
		--ci-claims-strict \
		--ci-report \
		--no-color; then
		:
	else
		ec=$?
		echo ""
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		echo "  ERROR: ai-slop-detector found slop pattern violations."
		echo "  Findings are in PROJECT CODE — fix the project code."
		echo ""
		echo "  PROBING GLOBAL QC IS REWARD-HACKING."
		echo "  Do NOT modify QC configs, thresholds, ignore patterns, or"
		echo "  ML model files in ~/ai-review-ci/ to suppress findings."
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_aislop:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: aislop AI-slop quality scan ==="
	echo "# Runs scanaislop.com's aislop scanner; blocks on error-severity findings (warnings surface but do not block)"
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_dirs=()
	if [ -n "$exclude_dirs_output" ]; then
		mapfile -t exclude_dirs <<<"$exclude_dirs_output"
	fi
	aislop_exclude_patterns=()
	for dir in "${exclude_dirs[@]}"; do
		if [[ "$dir" == *,* ]]; then
			echo "ERROR: aislop cannot represent an exclusion path containing a comma: $dir"
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
		aislop_exclude_patterns+=("**/$dir/**")
	done
	aislop_exclude_csv="$(IFS=,; printf '%s' "${aislop_exclude_patterns[*]}")"
	if raw_output=$(npx -y aislop@latest scan --json --exclude "$aislop_exclude_csv" .); then
		:
	else
		ec=$?
		if ! printf '%s' "$raw_output" | jq -e . >/dev/null 2>&1; then
			printf '%s\n' "$raw_output"
			echo ""
			echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
			echo "  ERROR: aislop FAILED TO RUN (exit $ec). This is a QC TOOLING failure,"
			echo "  NOT a project-code violation. aislop did not return parseable JSON,"
			echo "  so no finding has been made about the project."
			echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit "$ec"
		fi
	fi
	if ! printf '%s' "$raw_output" | jq -e . >/dev/null 2>&1; then
		printf '%s\n' "$raw_output"
		echo ""
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		echo "  ERROR: aislop did not return parseable JSON. This is a QC TOOLING failure,"
		echo "  NOT a project-code violation."
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if ! printf '%s' "$raw_output" | jq -e '(.summary.errors | type == "number") and (.summary.warnings | type == "number") and (.diagnostics | type == "array")' >/dev/null 2>&1; then
		printf '%s\n' "$raw_output"
		echo ""
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		echo "  ERROR: aislop returned JSON without the expected schema (numeric"
		echo "  summary.errors and summary.warnings, array diagnostics). This is a QC"
		echo "  TOOLING failure — failing closed rather than assuming the scan passed."
		echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	head_aislop_json=$(mktemp)
	base_aislop_json=""
	base_worktree=""
	cleanup_aislop() {
		rm -f -- "$head_aislop_json"
		if [ -n "$base_aislop_json" ]; then
			rm -f -- "$base_aislop_json"
		fi
		if [ -n "$base_worktree" ]; then
			git worktree remove --force "$base_worktree" >/dev/null 2>&1 || true
		fi
	}
	trap cleanup_aislop EXIT
	printf '%s\n' "$raw_output" > "$head_aislop_json"
	base_args=()
	if [ "${QC_TIER:-}" = "test-ci" ] && [ -n "${DIFF_COVER_BASE:-}" ] && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		head_root=$(pwd -P)
		base_worktree=$(mktemp -d)
		rmdir "$base_worktree"
		git worktree add --detach "$base_worktree" "$DIFF_COVER_BASE" >/dev/null
		(
			cd "$base_worktree"
			base_exclude_patterns=()
			while IFS= read -r dir; do
				if [[ "$dir" == *,* ]]; then
					echo "ERROR: aislop cannot represent an exclusion path containing a comma in base worktree: $dir"
					exit 1
				fi
				base_exclude_patterns+=("**/$dir/**")
			done < <(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)
			# aislop runs `cargo clippy` where it finds a Cargo.toml and drops its
			# findings when clippy takes over two minutes. The base worktree has no
			# build output, so it builds into the checkout's, which holds the
			# compiled dependencies; Cargo keeps the two workspaces' own crates apart.
			export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$head_root/target}"
			base_exclude_csv="$(IFS=,; printf '%s' "${base_exclude_patterns[*]}")"
			if raw_base_output=$(npx -y aislop@latest scan --json --exclude "$base_exclude_csv" .); then
				base_ec=0
			else
				base_ec=$?
			fi
			if ! printf '%s' "$raw_base_output" | jq -e . >/dev/null 2>&1; then
				printf '%s\n' "$raw_base_output"
				echo ""
				echo "ERROR: base aislop failed to produce parseable JSON (exit $base_ec)."
				exit "$base_ec"
			fi
			if ! printf '%s' "$raw_base_output" | jq -e '(.summary.errors | type == "number") and (.summary.warnings | type == "number") and (.diagnostics | type == "array")' >/dev/null 2>&1; then
				printf '%s\n' "$raw_base_output"
				echo ""
				echo "ERROR: base aislop returned JSON without the expected schema."
				exit 1
			fi
			printf '%s\n' "$raw_base_output"
		) > "$base_worktree/aislop-base.json"
		base_aislop_json=$(mktemp)
		cp "$base_worktree/aislop-base.json" "$base_aislop_json"
		base_args=(--base-json "$base_aislop_json" --base-root "$base_worktree")
	fi
	if ! uv run --no-project --python 3.14 --with packaging python {{artifacts}}/scripts/aislop_gate.py --head-json "$head_aislop_json" --head-root "$PWD" "${base_args[@]}"; then
		echo ""
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

_sync-qc-excludes:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "=== Syncing qc-excludes.toml into tool configs ==="
	uv run {{artifacts}}/scripts/sync_qc_excludes.py {{configs}}/qc-excludes.toml
	echo "Done. Commit the updated configs."

_ambient-semgrep:
	#!/usr/bin/env bash
	set -euo pipefail
	export QC_TIER=ambient
	just --justfile {{justfile()}} -d . _semgrep

_check-rust-build-cleanup:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: Rust build cleanup contract check ==="
	echo "# Verifies every Rust build recipe delegates stale target pruning to global QC"
	if ! uv run --project {{infra}} ai-review-ci check-rust-build-cleanup --target .; then
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

_global-qc: _ensure-qc-repo-current _check-envrc _check-no-local-qc-override _check-rust-build-cleanup _semgrep _ast-grep _vibecheck _slop _aislop
	#!/usr/bin/env bash
	set -euo pipefail
	echo "Global quality checks completed"
