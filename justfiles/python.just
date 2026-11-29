
infra := justfile_directory() / ".."
configs := infra / "tool-configs"
artifacts := infra / "tool-artifacts"
justfiles := infra / "justfiles"
pytest_history := "-p qc_test_history --qc-history-dir .ai-review-ci/python/pytest-history"

setup:
	@echo "Python QC wiring contract (what _check-python-project enforces):"
	@echo ""
	@echo "1. Delegate the project justfile to this file:"
	@echo "     test-commit:"
	@echo "         @just -f ~/ai-review-ci/justfiles/python.just -d . test-commit"
	@echo "     test-push:"
	@echo "         @just -f ~/ai-review-ci/justfiles/python.just -d . test-push"
	@echo "     test-ci:"
	@echo "         @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci"
	@echo ""
	@echo "2. Provide a pyproject.toml with requires-python = \">=3.14\"."
	@echo "   QC installs the project editable for mypy and pytest."
	@echo ""
	@echo "3. Do NOT add local QC tool configs — ruff/mypy/coverage/deptry/"
	@echo "   vulture/import-linter sections in pyproject.toml, or standalone"
	@echo "   files (ruff.toml, mypy.ini, .coveragerc, ...). Global QC owns"
	@echo "   these; the preflight rejects local overrides."
	@echo ""
	@echo "4. Tests must exist (test_*.py / *_test.py / tests/*.py)."
	@echo ""
	@echo "5. Local commit/push checks inspect staged/outgoing syntax only."
	@echo "   CI runs the complete suite, typing, formatting and other diagnostic checks."
	@echo "   Correctness failures block development CI; quality debt remains diagnostic."
	@echo ""
	@echo "Sage projects: use sage.just instead ('just -f ~/ai-review-ci/justfiles/sage.just setup')."

_python-qc-files:
	#!/usr/bin/env bash
	set -euo pipefail
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_dirs=()
	if [ -n "$exclude_dirs_output" ]; then
		mapfile -t exclude_dirs <<<"$exclude_dirs_output"
	fi
	exclude_args=()
	for dir in "${exclude_dirs[@]}"; do
		exclude_args+=(-g "!**/$dir/**")
	done
	is_excluded_qc_path() {
		local file="$1"
		local exclude_dir
		for exclude_dir in "${exclude_dirs[@]}"; do
			[ -n "$exclude_dir" ] || continue
			exclude_dir="${exclude_dir%/}"
			[[ "$file" == "$exclude_dir" || "$file" == "$exclude_dir"/* || "$file" == *"/$exclude_dir/"* ]] && return 0
		done
		return 1
	}
	is_python_qc_target() {
		local file="$1"
		case "$file" in
			*.py)
				;;
			*)
				return 1
				;;
		esac
		case "$file" in
			*.sage.py|tool-artifacts/vulture_whitelist.py)
				return 1
				;;
		esac
		is_excluded_qc_path "$file" && return 1
		return 0
	}
	if [[ ${QC_TIER:-} != ambient ]] && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		changed_files=()
		diff_paths="$(mktemp)"
		trap 'rm -f -- "$diff_paths"' EXIT
		git diff --cached --name-only --diff-filter=ACMR -z -- . >"$diff_paths"
		while IFS= read -r -d '' file; do
			[[ -f "$file" ]] || continue
			is_python_qc_target "$file" || continue
			changed_files+=("$file")
		done <"$diff_paths"
		if [ ${#changed_files[@]} -eq 0 ]; then
			base_ref="${DIFF_COVER_BASE:-}"
			if [ -z "$base_ref" ]; then
				base_ref="$(git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || true)"
			fi
			if [ -n "$base_ref" ]; then
				if ! base_commit="$(git rev-parse --verify --end-of-options "${base_ref}^{commit}")"; then
					printf 'QC diff base does not resolve to a commit: %s\n' "$base_ref" >&2
					exit 1
				fi
				git diff --name-only --diff-filter=ACMR -z "${base_commit}...HEAD" -- . >"$diff_paths"
				while IFS= read -r -d '' file; do
					[[ -f "$file" ]] || continue
					is_python_qc_target "$file" || continue
					changed_files+=("$file")
				done <"$diff_paths"
			fi
		fi
		if [ ${#changed_files[@]} -gt 0 ]; then
			printf '%s\n' "${changed_files[@]}" | sort -u
			exit 0
		fi
		exit 0
	fi
	if rg --files \
		-g '*.py' \
		-g '!*.sage.py' \
		-g '!tool-artifacts/vulture_whitelist.py' \
		"${exclude_args[@]}"; then
		:
	else
		status=$?
		if [ "$status" -ne 1 ]; then
			exit "$status"
		fi
	fi

_python-vulture-files:
	#!/usr/bin/env bash
	set -euo pipefail
	if ! mapfile -t python_files < <(just --justfile {{justfile()}} -d . _python-qc-files 2>/dev/null); then :; fi
	for python_file in "${python_files[@]}"; do
		case "$python_file" in
			scripts/*|*/scripts/*) continue ;;
		esac
		printf '%s\n' "$python_file"
	done

_python-syntax:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: Python syntax validation ==="
	echo "# Compiles Python source with the configured target interpreter before linting or analysis"
	python_files_output="$(just --justfile {{justfile()}} -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	if [ "${#python_files[@]}" -eq 0 ]; then
		echo "Python syntax validation: no changed Python files."
		exit 0
	fi
	uv run --python 3.14 --no-project python - "${python_files[@]}" <<'PY'
	import sys
	import tokenize
	import warnings

	warnings.simplefilter("error", SyntaxWarning)
	failed = False
	for file_name in sys.argv[1:]:
	    try:
	        with tokenize.open(file_name) as source_file:
	            source = source_file.read()
	        compile(source, file_name, "exec", dont_inherit=True)
	    except SyntaxError as exc:
	        line = exc.lineno or 0
	        column = exc.offset or 0
	        print(f"ERROR: Python syntax validation failed for {file_name}:{line}:{column}: {exc.msg}", file=sys.stderr)
	        if exc.text:
	            print(exc.text.rstrip(), file=sys.stderr)
	            if column > 0:
	                print(f"{' ' * (column - 1)}^", file=sys.stderr)
	        failed = True
	    except (OSError, UnicodeError) as exc:
	        print(f"ERROR: Python syntax validation could not read {file_name}: {exc}", file=sys.stderr)
	        failed = True

	raise SystemExit(1 if failed else 0)
	PY

_venv:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: uvx/npx tool runners setup ==="
	echo "# Provides access to ruff, coverage, semgrep, and other Python/JS tools via uvx/npx without local installation"

_install-tools: _venv
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: tool installation ==="
	echo "# Installs Python/JS tool dependencies to local cache for faster subsequent runs"

_normalize-common:
	#!/usr/bin/env bash
	set -euo pipefail
	just -f {{justfiles}}/shared.just -d . _normalize-common

_doctor-preflight:
	#!/usr/bin/env bash
	set -euo pipefail
	uv run --project {{infra}} ai-review-ci doctor-preflight --target .

_mypy: _install-tools
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/test-file-paths.sh"
	echo "============================="
	echo "=== Running: mypy type checking ==="
	echo "# Checks static typing after syntax validation and before lint/style normalization"
	echo "# Test files are never mypy targets"
	python_files_output="$(just --justfile {{justfile()}} -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		while IFS= read -r python_file; do
			is_test_file "$python_file" && continue
			python_files+=("$python_file")
		done <<<"$python_files_output"
	fi
	if [ "${#python_files[@]}" -eq 0 ]; then
		echo "mypy: no changed Python files."
		exit 0
	fi
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	effective_config="${AI_REVIEW_CI_MYPY_CONFIG:-{{configs}}/mypy-global.ini}"
	export MYPYPATH="{{infra}}/typings${MYPYPATH:+:$MYPYPATH}"
	with_args=(--with-editable .)
	dependency_requirements_output="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" dependency-group-requirements .)"
	if [ -n "$dependency_requirements_output" ]; then
		mapfile -t dependency_requirements <<<"$dependency_requirements_output"
		for requirement in "${dependency_requirements[@]}"; do
			with_args+=(--with "$requirement")
		done
	fi
	pep723_requirements_output="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" pep723-requirements "${python_files[@]}")"
	if [ -n "$pep723_requirements_output" ]; then
		mapfile -t pep723_requirements <<<"$pep723_requirements_output"
		for requirement in "${pep723_requirements[@]}"; do
			with_args+=(--with "$requirement")
		done
	fi
	if uvx --python 3.14 --from mypy \
		"${with_args[@]}" \
		mypy \
		--config-file "$effective_config" \
		"${python_files[@]}"; then
		:
	else
		ec=$?
		echo "ERROR: mypy found type errors in project code."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_check-python-project:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: Python project preflight check ==="
	echo "# Validates project structure, Python version target, test presence, and QC config isolation"
	failed=0
	if [ ! -f "pyproject.toml" ]; then
		echo "ERROR: Python project must have a pyproject.toml file."
		failed=1
	else
		if ! grep -qP 'requires-python\s*=\s*"[^"]*3\.14' pyproject.toml 2>/dev/null; then
			echo "ERROR: pyproject.toml must target Python >=3.14 (requires-python string)."
			echo "       Add: requires-python = \">=3.14\""
			failed=1
		fi
		for section in \
			'\[tool\.ruff' \
			'\[tool\.mypy' \
			'\[tool\.coverage' \
			'\[tool\.deptry' \
			'\[tool\.vulture' \
			'\[tool\.import-linter' \
			'\[tool\.importlinter'; do
			if grep -qP "$section" pyproject.toml 2>/dev/null; then
				echo "ERROR: pyproject.toml contains section matching '$section' — global QC owns this tool config."
				echo "       DELETE this section from pyproject.toml. The global config for this tool"
				echo "       already exists in ~/ai-review-ci/ and is authoritative for all projects."
				echo "       Do NOT copy the section contents to ~/ai-review-ci/ — that violates"
				echo "       QC isolation policy. If the global config needs to change, contact"
				echo "       the QC owner (dzack) to update it centrally."
				failed=1
			fi
		done
	fi
	for config in ruff.toml .ruff.toml mypy.ini .mypy.ini .coveragerc .importlinter; do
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
	audit_shared_manifest() {
		manifest="$1"
		shift
		[ -f "$manifest" ] || return 0
		for section in "$@"; do
			if grep -qP "$section" "$manifest"; then
				echo "ERROR: $manifest contains section matching '$section' — global QC owns this tool config."
				echo "       DELETE this section from $manifest. The global config for this tool"
				echo "       already exists in ~/ai-review-ci/ and is authoritative for all projects."
				echo "       Do NOT copy the section contents to ~/ai-review-ci/ — that violates"
				echo "       QC isolation policy. If the global config needs to change, contact"
				echo "       the QC owner (dzack) to update it centrally."
				failed=1
			fi
		done
	}
	audit_shared_manifest setup.cfg '\[mypy\]' '\[coverage:' '\[importlinter\]'
	audit_shared_manifest tox.ini '\[coverage:'
	if ! rg --files -g 'test_*.py' -g '*_test.py' -g 'tests/*.py' -g '!*.sage.py' >/dev/null 2>&1; then
		echo "ERROR: Python project must have tests. No test files found with patterns: test_*.py, *_test.py, tests/*.py"
		"{{artifacts}}/scripts/emit-test-writing-directive.sh"
		exit 1
	fi
	if [ "$failed" -ne 0 ]; then
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	echo "Python project configuration OK"

_normalize: _install-tools
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: ruff format and check (auto-fix) ==="
	echo "# Enforces PEP 8 style + auto-fixes common issues (import sorting, unused imports, pyupgrade patterns)"
	python_files_output="$(just --justfile {{justfile()}} -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	if [ "${#python_files[@]}" -eq 0 ]; then
		echo "ruff normalization: no changed Python files."
		exit 0
	fi
	restage=()
	partial=()
	for file in "${python_files[@]}"; do
		if git diff --cached --quiet -- "$file"; then
			continue
		elif git diff --quiet -- "$file"; then
			restage+=("$file")
		else
			partial+=("$file")
		fi
	done
	if uvx --from ruff ruff check --fix \
		--config {{configs}}/ruff-global.toml \
		"${python_files[@]}"; then
		:
	else
		ec=$?
		echo "ERROR: ruff check found issues in project code."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi
	if uvx --from ruff ruff format \
		--config {{configs}}/ruff-global.toml \
		"${python_files[@]}"; then
		:
	else
		ec=$?
		echo "ERROR: ruff format found issues in project code."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi
	if [ "${#restage[@]}" -gt 0 ]; then
		git add -- "${restage[@]}"
	fi
	if [ "${#partial[@]}" -gt 0 ]; then
		echo "WARNING: ruff fixes not staged, since these files have unstaged changes:" >&2
		printf '  %s\n' "${partial[@]}" >&2
	fi

_ci-ruff-check:
	#!/usr/bin/env bash
	set -euo pipefail
	mapfile -t python_files < <(just --justfile {{justfile()}} -d . _python-qc-files)
	[ "${#python_files[@]}" -gt 0 ] || exit 0
	uvx --from ruff ruff check --config {{configs}}/ruff-global.toml "${python_files[@]}"

_ci-ruff-format:
	#!/usr/bin/env bash
	set -euo pipefail
	mapfile -t python_files < <(just --justfile {{justfile()}} -d . _python-qc-files)
	[ "${#python_files[@]}" -gt 0 ] || exit 0
	uvx --from ruff ruff format --check --config {{configs}}/ruff-global.toml "${python_files[@]}"

_python-pytest-history:
	#!/usr/bin/env bash
	set -euo pipefail
	mkdir -p .ai-review-ci
	ignore=.ai-review-ci/.gitignore
	if [ ! -e "$ignore" ]; then
		printf '*\n' >"$ignore"
	elif ! grep -Fxq -e '*' -e '/python/pytest-history/' "$ignore"; then
		printf '\n/python/pytest-history/\n' >>"$ignore"
	fi

_pytest: _install-tools _python-pytest-history
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: pytest (push tier — no coverage gate) ==="
	echo "# Runs the project's own test suite; coverage thresholds are enforced in CI."
	if ! rg --files tests -g 'test_*.py' -g '*_test.py' -g '!*.sage.py' >/dev/null 2>&1; then
		echo "ERROR: pytest: no test files found in a Python project."
		"{{artifacts}}/scripts/emit-test-writing-directive.sh"
		exit 1
	fi
	if [ ! -f pyproject.toml ]; then
		echo "ERROR: pytest: no pyproject.toml found — cannot install project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	with_args=(--with-editable .)
	dependency_requirements_output="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" dependency-group-requirements .)"
	if [ -n "$dependency_requirements_output" ]; then
		mapfile -t dependency_requirements <<<"$dependency_requirements_output"
		for requirement in "${dependency_requirements[@]}"; do
			with_args+=(--with "$requirement")
		done
	fi
	export PYTHONPATH="{{artifacts}}/pytest_plugins${PYTHONPATH:+:$PYTHONPATH}"
	if uvx --python 3.14 --from pytest "${with_args[@]}" pytest -p qc_xfail_issues {{pytest_history}}; then
		:
	else
		ec=$?
		echo "ERROR: pytest failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

test-gh-boundary: _install-tools _python-pytest-history
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: pytest gh_boundary tests ==="
	if ! rg --files tests -g 'test_*.py' -g '*_test.py' -g '!*.sage.py' >/dev/null 2>&1; then
		echo "ERROR: pytest gh_boundary: no test files found in a Python project."
		"{{artifacts}}/scripts/emit-test-writing-directive.sh"
		exit 1
	fi
	if [ ! -f pyproject.toml ]; then
		echo "ERROR: pytest gh_boundary: no pyproject.toml found — cannot install project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	with_args=(--with-editable .)
	dependency_requirements_output="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" dependency-group-requirements .)"
	if [ -n "$dependency_requirements_output" ]; then
		mapfile -t dependency_requirements <<<"$dependency_requirements_output"
		for requirement in "${dependency_requirements[@]}"; do
			with_args+=(--with "$requirement")
		done
	fi
	export PYTHONPATH="{{artifacts}}/pytest_plugins${PYTHONPATH:+:$PYTHONPATH}"
	if uvx --python 3.14 --from pytest "${with_args[@]}" pytest -p qc_xfail_issues {{pytest_history}} -m gh_boundary; then
		:
	else
		ec=$?
		echo "ERROR: pytest gh_boundary tests failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_pytest_with_coverage: _install-tools _python-pytest-history
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: pytest with coverage measurement ==="
	echo "# Runs pytest with coverage.py and generates coverage.xml for diff-cover"
	if ! rg --files tests -g 'test_*.py' -g '*_test.py' -g '!*.sage.py' >/dev/null 2>&1; then
		echo "ERROR: pytest/coverage: no test files found in a Python project."
		"{{artifacts}}/scripts/emit-test-writing-directive.sh"
		exit 1
	fi
	if [ ! -f pyproject.toml ]; then
		echo "ERROR: pytest/coverage: no pyproject.toml found — cannot install project or measure coverage."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	project_root="$(pwd -P)"
	project_slug="$(printf '%s' "$project_root" | sed 's#[^A-Za-z0-9._-]#_#g')"
	coverage_root="${XDG_CACHE_HOME:-$HOME/.cache}/quality-control/coverage/$project_slug"
	coverage_data="$coverage_root/.coverage"
	coverage_xml="$coverage_root/coverage.xml"
	coverage_config="{{configs}}/coverage.ini"
	mkdir -p "$coverage_root"
	export COVERAGE_FILE="$coverage_data"
	export COVERAGE_RCFILE="$coverage_config"
	with_args=(--with pytest --with-editable .)
	dependency_requirements_output="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" dependency-group-requirements .)"
	if [ -n "$dependency_requirements_output" ]; then
		mapfile -t dependency_requirements <<<"$dependency_requirements_output"
		for requirement in "${dependency_requirements[@]}"; do
			with_args+=(--with "$requirement")
		done
	fi
	export PYTHONPATH="{{artifacts}}/pytest_plugins${PYTHONPATH:+:$PYTHONPATH}"
	if uvx --python 3.14 --from coverage "${with_args[@]}" coverage run -m pytest -p qc_xfail_issues {{pytest_history}}; then
		:
	else
		ec=$?
		echo "ERROR: pytest failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi
	if uvx --python 3.14 --from coverage coverage xml -o "$coverage_xml"; then
		:
	else
		ec=$?
		echo "ERROR: coverage XML generation failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi
	echo "Coverage XML report: $coverage_xml"

_diff-cover:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: diff-cover against main branch ==="
	echo "# Reports coverage gaps on code changed since main branch to ensure new code is tested"
	project_root="$(pwd -P)"
	project_slug="$(printf '%s' "$project_root" | sed 's#[^A-Za-z0-9._-]#_#g')"
	coverage_xml="${XDG_CACHE_HOME:-$HOME/.cache}/quality-control/coverage/$project_slug/coverage.xml"
	if [ ! -f "$coverage_xml" ]; then
		echo "ERROR: diff-cover: no coverage.xml at $coverage_xml — coverage step did not produce output."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	base="${DIFF_COVER_BASE:-main}"
	compare=""
	for candidate in "$base" "origin/$base"; do
		if git rev-parse --verify "$candidate^{commit}" >/dev/null 2>&1; then
			compare="$candidate"
			break
		fi
	done
	if [ -z "$compare" ]; then
		echo "ERROR: diff-cover: no comparison ref resolves; tried '$base' and 'origin/$base'." >&2
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	echo "# Comparing against $compare"
	if uvx --from diff-cover diff-cover "$coverage_xml" --compare-branch "$compare"; then
		:
	else
		ec=$?
		echo "ERROR: diff-cover found coverage gaps in changed code."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_vulture: _install-tools
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: vulture dead code detection ==="
	echo "# Finds unused code (functions, classes, variables) that can be safely removed"
	all_python_files_output="$(QC_TIER=ambient just --justfile {{justfile()}} -d . _python-qc-files)"
	all_python_files=()
	if [ -n "$all_python_files_output" ]; then
		mapfile -t all_python_files <<<"$all_python_files_output"
	fi
	python_files_output="$(QC_TIER=ambient just --justfile {{justfile()}} -d . _python-vulture-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	whitelist_file="{{artifacts}}/vulture_whitelist.py"
	if [ "${#all_python_files[@]}" -eq 0 ]; then
		echo "ERROR: vulture: no Python files found in a Python project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if [ "${#python_files[@]}" -eq 0 ]; then
		echo "# No Python files eligible for vulture after excluding scripts/."
		exit 0
	fi

	if uv run --no-project --python 3.14 --with vulture python "{{artifacts}}/scripts/vulture-frameworks.py" \
		--config {{configs}}/pyproject.toml \
		"${python_files[@]}" \
		"$whitelist_file"; then
		:
	else
		ec=$?
		echo "ERROR: vulture found dead code in project code."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_deptry: _install-tools
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: deptry import dependency linting ==="
	echo "# Checks for missing/import dependency failures in pyproject.toml; unused declared dependencies are maintenance-only and do not block global QC"
	if [ ! -f pyproject.toml ]; then
		echo "ERROR: deptry: no pyproject.toml found — Python project must have one."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	python_files_output="$(just --justfile {{justfile()}} -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	package_module_name_map="$(uv run --no-project python "{{artifacts}}/scripts/deptry_package_module_name_map.py" "{{configs}}/pyproject.toml")"
	deptry_args=(. --package-module-name-map "$package_module_name_map" --ignore DEP002 --per-rule-ignores "DEP001=sage|fpylll|tree_sitter_sage")
	exclude_dirs_output="$(uv run --no-project python "{{artifacts}}/scripts/read_qc_excludes.py" "{{configs}}/qc-excludes.toml")"
	exclude_dirs=()
	if [ -n "$exclude_dirs_output" ]; then
		mapfile -t exclude_dirs <<<"$exclude_dirs_output"
	fi
	for exclude_dir in "${exclude_dirs[@]}"; do
		exclude_regex="${exclude_dir//./\\.}"
		deptry_args+=(--extend-exclude "(^|.*/)${exclude_regex//\*/.*}")
	done
	first_party_modules_output="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" first-party-modules .)"
	if [ -n "$first_party_modules_output" ]; then
		mapfile -t first_party_modules <<<"$first_party_modules_output"
		for first_party_module in "${first_party_modules[@]}"; do
			deptry_args+=(--known-first-party "$first_party_module")
		done
	fi
	pep723_candidates=("${python_files[@]}")
	if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		mapfile -t pep723_candidates < <(git ls-files -- '*.py' | while IFS= read -r file; do [[ -f "$file" ]] && printf '%s\n' "$file"; done)
	fi
	pep723_scripts_output=""
	if [ "${#pep723_candidates[@]}" -gt 0 ]; then
		pep723_scripts_output="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" pep723-scripts "${pep723_candidates[@]}")"
	fi
	if [ -n "$pep723_scripts_output" ]; then
		mapfile -t pep723_scripts <<<"$pep723_scripts_output"
		for script in "${pep723_scripts[@]}"; do
			deptry_args+=(--extend-exclude "$script")
		done
	fi
	if uvx --from deptry deptry "${deptry_args[@]}"; then
		:
	else
		ec=$?
		echo "ERROR: deptry found missing/import dependency issues in project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_ast-grep: _install-tools
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: ast-grep code quality audit ==="
	echo "# Custom AST rules for fraud detection (boolean assignment, loops without asserts, numeric bounds, self-reinforcing prints)"
	python_files_output="$(just --justfile {{justfile()}} -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	if [ "${#python_files[@]}" -eq 0 ]; then
		project_files_output="$(QC_TIER=ambient just --justfile {{justfile()}} -d . _python-qc-files)"
		if [ -z "$project_files_output" ]; then
			echo "ERROR: ast-grep: no Python files found in a Python project."
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
		echo "ast-grep: no changed Python files."
		exit 0
	fi
	project_rule_arguments=()
	project_rule_output="$(uv run --project {{infra}} python -m ai_review_ci.project_policy)"
	if [ -n "$project_rule_output" ]; then
		mapfile -t project_rule_arguments <<<"$project_rule_output"
	fi
	findings_file=$(mktemp)
	trap 'if [ -e "$findings_file" ]; then rm -f "$findings_file"; fi' EXIT
	npx -y --package @ast-grep/cli ast-grep scan \
		--config {{configs}}/sgconfig.yml \
		"${project_rule_arguments[@]}" \
		--report-style short \
		"${python_files[@]}" | tee "$findings_file"
	if grep -q "error\[" "$findings_file"; then
		echo "Blocking just test-ci: error-severity findings must be resolved against repository audit guidelines."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

_jscpd-python:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: jscpd copy-paste detection ==="
	echo "# Finds duplicate code blocks across the codebase that may indicate copypaste or missing refactoring"
	python_files_output="$(just --justfile {{justfile()}} -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	if [ "${#python_files[@]}" -eq 0 ]; then
		project_files_output="$(QC_TIER=ambient just --justfile {{justfile()}} -d . _python-qc-files)"
		if [ -z "$project_files_output" ]; then
			echo "ERROR: jscpd: no Python files found in a Python project."
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
		echo "jscpd: no changed Python files."
		exit 0
	fi
	if npx -y jscpd \
		--config {{configs}}/jscpd.json \
		--format python \
		"${python_files[@]}"; then
		:
	else
		ec=$?
		echo "ERROR: jscpd found code duplication in project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_lizard-python ccn="7": _install-tools
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: lizard complexity analysis ==="
	echo "# Computes cyclomatic complexity number (CCN) and line count to flag overly complex functions"
	python_files_output="$(just --justfile {{justfile()}} -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	if [ "${#python_files[@]}" -eq 0 ]; then
		project_files_output="$(QC_TIER=ambient just --justfile {{justfile()}} -d . _python-qc-files)"
		if [ -z "$project_files_output" ]; then
			echo "ERROR: lizard: no Python files found in a Python project."
			"{{artifacts}}/scripts/emit-triage-directive.sh"
			exit 1
		fi
		echo "lizard: no changed Python files."
		exit 0
	fi
	scan_files=()
	for python_file in "${python_files[@]}"; do
		case "$python_file" in */lexicon/*|lexicon/*) continue ;; esac
		scan_files+=("$python_file")
	done
	if [ "${#scan_files[@]}" -eq 0 ]; then
		echo "# lizard: all Python files are lexicon boundary files; nothing to scan"
	elif uvx --from lizard lizard -l python -C {{ccn}} -L 100 -i 0 -W "{{configs}}/lizard-whitelist.txt" "${scan_files[@]}"; then
		:
	else
		ec=$?
		echo "ERROR: lizard found excessive complexity in project code."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_import-linter: _install-tools
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: import-linter dependency rules ==="
	echo "# Enforces layer-based import rules (e.g., core cannot import from plugins, data cannot import from domain)"
	config="$(mktemp "${TMPDIR:-/tmp}/ai-review-ci-importlinter.XXXXXX.toml")"
	trap 'rm -f "$config"' EXIT
	if uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" import-linter-config . > "$config"; then
		:
	else
		ec=$?
		if [ "$ec" -eq 3 ]; then
			echo "import-linter: fewer than two first-party packages — package independence is vacuous."
			exit 0
		fi
		echo "ERROR: import-linter could not build the central config for this project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	source_path="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" first-party-source-roots . | paste -sd ':' -)"
	if [ -n "${PYTHONPATH:-}" ]; then
		source_path="${source_path}:${PYTHONPATH}"
	fi
	if PYTHONPATH="$source_path" uvx --python 3.14 --from import-linter lint-imports --config "$config"; then
		:
	else
		ec=$?
		echo "ERROR: import-linter found import rule violations in project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_codeql:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: codeql security analysis ==="
	echo "# GitHub's static analysis engine for code quality and security vulnerabilities"
	project_root="$(pwd -P)"
	project_slug="$(printf '%s' "$project_root" | sed 's#[^A-Za-z0-9._-]#_#g')"
	codeql_root="${XDG_CACHE_HOME:-$HOME/.cache}/quality-control/codeql/$project_slug"
	db="$codeql_root/codeql-db"
	report="$codeql_root/codeql-report.sarif"
	mkdir -p "$codeql_root"
	if codeql database create "$db" --overwrite --language=python --source-root="$project_root"; then
		:
	else
		ec=$?
		echo "ERROR: CodeQL database creation failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi
	if codeql database analyze "$db" --format=sarif-latest --output="$report"; then
		:
	else
		ec=$?
		echo "ERROR: CodeQL analysis failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi
	echo "CodeQL SARIF report: $report"
	python3 - "$report" <<'PY'
	import json
	import sys
	from pathlib import Path

	report = Path(sys.argv[1])
	if not report.exists():
		print(f"CodeQL summary unavailable: report not found at {report}")
		raise SystemExit(0)

	data = json.loads(report.read_text())
	rule_levels = {}
	for run in data.get("runs", []):
		for rule in run.get("tool", {}).get("driver", {}).get("rules", []):
			level = rule.get("defaultConfiguration", {}).get("level")
			if level:
				rule_levels[rule.get("id")] = level

	findings = []
	for run in data.get("runs", []):
		for result in run.get("results", []):
			rule_id = result.get("ruleId", "unknown-rule")
			level = result.get("level") or rule_levels.get(rule_id, "note")
			message = result.get("message", {}).get("text", "").replace("\n", " ").strip()
			location = result.get("locations", [{}])[0].get("physicalLocation", {})
			artifact = location.get("artifactLocation", {})
			uri = artifact.get("uri", "unknown-file")
			region = location.get("region", {})
			line = region.get("startLine")
			file_ref = f"{uri}:{line}" if line else uri
			findings.append((level, rule_id, file_ref, message))

	print(f"CodeQL findings: {len(findings)}")
	for level, rule_id, file_ref, message in findings[:50]:
		print(f"- [{level}] {rule_id} {file_ref}: {message}")
	if len(findings) > 50:
		print(f"- ... {len(findings) - 50} more findings omitted; see SARIF report above.")
	PY

test-commit:
    @just -f {{justfiles}}/shared.just -d . _local-check staged

test-push:
    @just -f {{justfiles}}/shared.just -d . _local-check push

_ci-checks:
	#!/usr/bin/env bash
	set -euo pipefail
	export AI_REVIEW_CI_FAILURE_MODE=triage
	just --justfile {{justfile()}} -d . test-commit _pytest_with_coverage _deptry _ast-grep _diff-cover _import-linter _jscpd-python

_ambient-python-debt: _lizard-python _vulture

test-ci:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" python

ambient:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" python --tier ambient
