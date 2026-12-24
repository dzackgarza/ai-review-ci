
infra := justfile_directory() / ".."
configs := infra / "tool-configs"
artifacts := infra / "tool-artifacts"
justfiles := infra / "justfiles"

[private]
default:
	@just test-commit

_sage-run-check check_name check_justfile check_recipe check_arg="":
	#!/usr/bin/env bash
	set -euo pipefail
	output_root=".ai-review-ci/sage"
	log_path="$output_root/{{check_name}}.log"
	diagnostics_path="$output_root/{{check_name}}.diagnostics.log"
	status_path="$output_root/{{check_name}}.json"
	mkdir -p "$output_root"
	printf '*\n' >"${output_root%/sage}/.gitignore"
	jq -n \
		--arg check "{{check_name}}" \
		--arg diagnostics "$diagnostics_path" \
		--arg log "$log_path" \
		'{check: $check, diagnostics: $diagnostics, log: $log, status: "running"}' \
		>"$status_path"
	check_args=()
	if [ -n "{{check_arg}}" ]; then
		check_args+=("{{check_arg}}")
	fi
	set +e
	just --justfile "{{check_justfile}}" -d . "{{check_recipe}}" "${check_args[@]}" 2>&1 | tee "$log_path"
	pipeline_status=("${PIPESTATUS[@]}")
	set -e
	status=${pipeline_status[0]}
	log_status=${pipeline_status[1]}
	if [ "$log_status" -ne 0 ]; then
		exit "$log_status"
	fi
	if rg --line-number --ignore-case '\b(error|warning|failed|failure)\b' "$log_path" >"$diagnostics_path"; then
		:
	else
		search_status=$?
		if [ "$search_status" -ne 1 ]; then
			exit "$search_status"
		fi
	fi
	status_temp="$status_path.tmp"
	jq -n \
		--arg check "{{check_name}}" \
		--arg diagnostics "$diagnostics_path" \
		--arg log "$log_path" \
		--argjson status "$status" \
		'{check: $check, diagnostics: $diagnostics, log: $log, status: $status}' \
		>"$status_temp"
	mv "$status_temp" "$status_path"
	exit "$status"

[private]
setup:
	@echo "Sage QC wiring contract (what _sage-preflight enforces):"
	@echo ""
	@echo "1. Delegate the project justfile to this file:"
	@echo "     test-commit:"
	@echo "         @just -f ~/ai-review-ci/justfiles/sage.just -d . test-commit"
	@echo "     test-push:"
	@echo "         @just -f ~/ai-review-ci/justfiles/sage.just -d . test-push"
	@echo "     test-ci:"
	@echo "         @just -f ~/ai-review-ci/justfiles/sage.just -d . test-ci"
	@echo ""
	@echo "2. Export the Sage executable from a tracked .envrc (path, not a secret):"
	@echo "     export SAGE_BIN=\"\${SAGE_BIN:-/path/to/sage-venv/bin/sage}\""
	@echo "   then: direnv allow"
	@echo ""
	@echo "3. Provide a pyproject.toml (mypy installs the project editable):"
	@echo "     [project]"
	@echo "     name = \"<project-name>\""
	@echo "     version = \"0.0.1\""
	@echo "     requires-python = \">=3.14\""
	@echo ""
	@echo "4. Write tests as .sage files (test_*.sage / *_test.sage) so the"
	@echo "   preparser converts integer literals to Sage Integer/Rational."
	@echo "   Sage mypy requires sageparse.build in Sage's Python (tree-sitter-sage)."
	@echo "   NEVER commit generated *.sage.py preparse artifacts; add"
	@echo "   '*.sage.py' to .gitignore. QC preparses into a tempdir itself."
	@echo ""
	@echo "5. Tests run under the Sage interpreter's own Python. It needs pytest:"
	@echo "     \"\$(dirname \"\$SAGE_BIN\")/python\" -m pip install pytest"
	@echo "   The package must be importable there (PYTHONPATH via .envrc, or"
	@echo "   installed into Sage's python)."
	@echo ""
	@echo "6. Local commit/push checks inspect staged/outgoing syntax only."
	@echo "   CI owns Sage tests, typing, scanners, coverage and full acceptance."
	@echo "   Correctness failures block development CI; quality debt remains diagnostic."

_sage-qc-files:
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
	if rg --files \
		-g '*.sage' \
		-g '!*.sage.py' \
		"${exclude_args[@]}"; then
		:
	else
		status=$?
		if [ "$status" -ne 1 ]; then
			exit "$status"
		fi
	fi

_sage-vulture-files:
	#!/usr/bin/env bash
	set -euo pipefail
	if ! mapfile -t sage_files < <(just --justfile {{justfile()}} -d . _sage-qc-files 2>/dev/null); then :; fi
	for sage_file in "${sage_files[@]}"; do
		case "$sage_file" in
			scripts/*|*/scripts/*) continue ;;
		esac
		printf '%s\n' "$sage_file"
	done

_sage-test-files:
	#!/usr/bin/env bash
	set -euo pipefail
	sage_files_output="$(just --justfile {{justfile()}} -d . _sage-qc-files)"
	sage_files=()
	if [ -n "$sage_files_output" ]; then
		mapfile -t sage_files <<<"$sage_files_output"
	fi
	for sage_file in "${sage_files[@]}"; do
		case "$sage_file" in
			tests/acceptance/*) continue ;;
		esac
		case "${sage_file##*/}" in
			test_*.sage|*_test.sage) printf '%s\n' "$sage_file" ;;
		esac
	done

_sage-python-test-files:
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
	if rg --files \
		-g 'tests/**/test_*.py' \
		-g 'tests/**/*_test.py' \
		-g '!*.sage.py' \
		-g '!tests/acceptance/**' \
		"${exclude_args[@]}"; then
		:
	else
		status=$?
		[ "$status" -eq 1 ] || exit "$status"
	fi

_sage-preflight:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: Sage QC wiring preflight ==="
	echo "# Validates SAGE_BIN, pyproject.toml, and absence of committed preparse artifacts"
	failed=0
	if [ "${SAGE_BIN+x}" != x ] || [ ! -x "${SAGE_BIN:-}" ]; then
		echo "ERROR: SAGE_BIN is unset or not executable (current: '${SAGE_BIN:-<unset>}')."
		echo "       FIX: export it from the repo's tracked .envrc (it is a path, not a secret):"
		echo "         export SAGE_BIN=\"\${SAGE_BIN:-/path/to/sage-venv/bin/sage}\""
		echo "       then run: direnv allow"
		failed=1
	fi
	if [ ! -f pyproject.toml ]; then
		echo "ERROR: no pyproject.toml in the Sage project root ($(pwd -P))."
		echo "       QC installs the project editable for mypy/pytest. FIX: create a minimal one:"
		echo "         [project]"
		echo "         name = \"<project-name>\""
		echo "         version = \"0.0.1\""
		echo "         requires-python = \">=3.14\""
		failed=1
	fi
	tracked_generated="$(git ls-files -- '*.sage.py' 2>/dev/null || true)"
	if [ -n "$tracked_generated" ]; then
		echo "ERROR: git-tracked *.sage.py preparse artifacts found. These are generated from"
		echo "       .sage sources with the Sage environment's preparser; QC uses a tempdir, so"
		echo "       committed copies are duplicate state that pollutes Python QC."
		echo "       FIX: git rm --cached -- '*.sage.py'  and add '*.sage.py' to .gitignore"
		printf '%s\n' "$tracked_generated" | sed 's/^/         /'
		failed=1
	fi
	if [ "$failed" -ne 0 ]; then
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	echo "Sage QC wiring OK"

_doctor-preflight:
	#!/usr/bin/env bash
	set -euo pipefail
	uv run --project {{infra}} ai-review-ci doctor-preflight --target .

_sage-bin:
	#!/usr/bin/env bash
	set -euo pipefail
	if [ "${SAGE_BIN+x}" != x ]; then
		echo "ERROR: SAGE_BIN must be set to the Sage executable path." >&2
		"{{artifacts}}/scripts/emit-triage-directive.sh" >&2
		exit 1
	fi
	if [ ! -x "$SAGE_BIN" ]; then
		echo "ERROR: configured SAGE_BIN is not executable: $SAGE_BIN" >&2
		"{{artifacts}}/scripts/emit-triage-directive.sh" >&2
		exit 1
	fi
	printf '%s\n' "$SAGE_BIN"

_sage-python:
	#!/usr/bin/env bash
	set -euo pipefail
	if [ -n "${SAGE_PYTHON_BIN:-}" ]; then
		if [ ! -x "$SAGE_PYTHON_BIN" ]; then
			echo "ERROR: configured SAGE_PYTHON_BIN is not executable: $SAGE_PYTHON_BIN" >&2
			exit 1
		fi
		printf '%s\n' "$SAGE_PYTHON_BIN"
		exit 0
	fi
	sage_bin="$(just --justfile {{justfile()}} -d . _sage-bin)"
	if [ "$(readlink -f "$sage_bin")" = "${HOME}/ai-review-ci/scripts/sage-docker" ]; then
		printf '%s\n' "${HOME}/.local/bin/sage-docker-python"
		exit 0
	fi
	sage_python="$("$sage_bin" -c 'import sys; print(sys.executable)')"
	if [ ! -x "$sage_python" ]; then
		echo "ERROR: Sage virtual-environment Python is not executable: $sage_python" >&2
		"{{artifacts}}/scripts/emit-triage-directive.sh" >&2
		exit 1
	fi
	printf '%s\n' "$sage_python"

_sage-preparse-bin:
	#!/usr/bin/env bash
	set -euo pipefail
	if [ -n "${SAGE_PREPARSE_BIN:-}" ]; then
		if [ ! -x "$SAGE_PREPARSE_BIN" ]; then
			echo "ERROR: configured SAGE_PREPARSE_BIN is not executable: $SAGE_PREPARSE_BIN" >&2
			exit 1
		fi
		printf '%s\n' "$SAGE_PREPARSE_BIN"
		exit 0
	fi
	sage_python="$(just --justfile {{justfile()}} -d . _sage-python)"
	if [ "$(basename "$sage_python")" = sage-docker-python ]; then
		printf '%s\n' "${HOME}/.local/bin/sage-docker-preparse"
		exit 0
	fi
	sage_preparse="$(dirname "$sage_python")/sage-preparse"
	if [ ! -x "$sage_preparse" ]; then
		echo "ERROR: Sage virtual-environment preparser is not executable: $sage_preparse" >&2
		"{{artifacts}}/scripts/emit-triage-directive.sh" >&2
		exit 1
	fi
	printf '%s\n' "$sage_preparse"

_sage-syntax:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: Sage syntax validation ==="
	echo "# Preparses .sage files and byte-compiles the generated Python to catch syntax errors early"
	sage_files_output="$(just --justfile {{justfile()}} -d . _sage-qc-files)"
	sage_files=()
	if [ -n "$sage_files_output" ]; then
		mapfile -t sage_files <<<"$sage_files_output"
	fi
	if [ "${#sage_files[@]}" -eq 0 ]; then
		echo "ERROR: Sage syntax validation: no .sage files found in a Sage project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

	sage_python="$(just --justfile {{justfile()}} -d . _sage-python)"
	sage_preparse="$(just --justfile {{justfile()}} -d . _sage-preparse-bin)"

	if [ "$(basename "$sage_python")" = sage-docker-python ]; then
		sage_staging_root="${SAGE_QC_STAGING_ROOT:-${HOME}/.cache/sage-docker-tmp}"
	else
		sage_staging_root="${SAGE_QC_STAGING_ROOT:-${TMPDIR:-/tmp}}"
	fi
	mkdir -p "$sage_staging_root"
	sage_preparse_dir="$(mktemp -d "$sage_staging_root/qc-sage-syntax.XXXXXX")"
	trap 'if [ -e "$sage_preparse_dir" ]; then rm -rf -- "$sage_preparse_dir"; fi' EXIT
	echo "# Preparsing and compiling ${#sage_files[@]} Sage file(s)"
	copied_sage_files=()
	compile_args=()
	failed=0
	for sage_file in "${sage_files[@]}"; do
		target="$sage_preparse_dir/$sage_file"
		mkdir -p "$(dirname "$target")"
		cp "$sage_file" "$target"
		generated_file="$target.py"
		copied_sage_files+=("$sage_file")
		compile_args+=("$sage_file" "$generated_file")
	done

	(
		cd "$sage_preparse_dir"
		if [ "$(basename "$sage_preparse")" = sage-docker-preparse ]; then
			"$sage_preparse" "${copied_sage_files[@]}" >/dev/null
		else
			"$sage_python" "$sage_preparse" "${copied_sage_files[@]}" >/dev/null
		fi
	)

	for sage_file in "${sage_files[@]}"; do
		generated_file="$sage_preparse_dir/$sage_file.py"
		if [ ! -f "$generated_file" ]; then
			echo "ERROR: Sage preparse did not produce $generated_file for $sage_file"
			failed=1
		fi
	done
	if [ "$failed" -ne 0 ]; then
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

	if ! "$sage_python" - "${compile_args[@]}" <<'PY'
	import py_compile
	import sys

	args = sys.argv[1:]
	failed = False
	for index in range(0, len(args), 2):
	    original = args[index]
	    generated = args[index + 1]
	    try:
	        py_compile.compile(generated, doraise=True)
	    except py_compile.PyCompileError as exc:
	        print(exc.msg, file=sys.stderr, end="" if exc.msg.endswith("\n") else "\n")
	        print(f"ERROR: Sage syntax validation failed for {original}", file=sys.stderr)
	        failed = True

	raise SystemExit(1 if failed else 0)
	PY
	then
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

_normalize-common:
	#!/usr/bin/env bash
	set -euo pipefail
	just -f {{justfiles}}/shared.just -d . _normalize-common

_vulture: _sage-qc-files
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: vulture dead code detection (Sage-aware) ==="
	echo "# Finds unused code in Python and Sage files"
	all_python_files_output="$(QC_TIER=ambient just -f {{justfiles}}/python.just -d . _python-qc-files)"
	all_python_files=()
	if [ -n "$all_python_files_output" ]; then
		mapfile -t all_python_files <<<"$all_python_files_output"
	fi
	all_sage_files_output="$(QC_TIER=ambient just --justfile {{justfile()}} -d . _sage-qc-files)"
	all_sage_files=()
	if [ -n "$all_sage_files_output" ]; then
		mapfile -t all_sage_files <<<"$all_sage_files_output"
	fi
	python_files_output="$(QC_TIER=ambient just -f {{justfiles}}/python.just -d . _python-vulture-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	sage_files_output="$(QC_TIER=ambient just --justfile {{justfile()}} -d . _sage-vulture-files)"
	sage_files=()
	if [ -n "$sage_files_output" ]; then
		mapfile -t sage_files <<<"$sage_files_output"
	fi
	generated_sage_python_files=()
	whitelist_file="{{artifacts}}/vulture_whitelist.py"
	if [ "${#all_python_files[@]}" -eq 0 ] && [ "${#all_sage_files[@]}" -eq 0 ]; then
		echo "ERROR: vulture: no Python or Sage files found in a Sage project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if [ "${#python_files[@]}" -eq 0 ] && [ "${#sage_files[@]}" -eq 0 ]; then
		echo "# No Python or Sage files eligible for vulture after excluding scripts/."
		exit 0
	fi

	if [ "${#sage_files[@]}" -gt 0 ]; then
		sage_python="$(just --justfile {{justfile()}} -d . _sage-python)"
		sage_preparse="$(just --justfile {{justfile()}} -d . _sage-preparse-bin)"

		sage_preparse_dir="$(mktemp -d "${TMPDIR:-/tmp}/qc-vulture-sage.XXXXXX")"
		trap 'if [ -e "$sage_preparse_dir" ]; then rm -rf -- "$sage_preparse_dir"; fi' EXIT
		echo "# Preparsing ${#sage_files[@]} Sage file(s) for vulture"
		copied_sage_files=()
		for sage_file in "${sage_files[@]}"; do
			target="$sage_preparse_dir/$sage_file"
			mkdir -p "$(dirname "$target")"
			cp "$sage_file" "$target"
			copied_sage_files+=("$sage_file")
			generated_sage_python_files+=("$target.py")
		done
		(
			cd "$sage_preparse_dir"
			if [ "$(basename "$sage_preparse")" = sage-docker-preparse ]; then
			"$sage_preparse" "${copied_sage_files[@]}" >/dev/null
		else
			"$sage_python" "$sage_preparse" "${copied_sage_files[@]}" >/dev/null
		fi
		)
		for generated_file in "${generated_sage_python_files[@]}"; do
			if [ ! -f "$generated_file" ]; then
				echo "ERROR: Sage preparse did not produce $generated_file"
				"{{artifacts}}/scripts/emit-triage-directive.sh"
				exit 1
			fi
		done
	fi

	uv run --no-project --python 3.14 --with vulture python "{{artifacts}}/scripts/vulture-frameworks.py" \
		--config {{configs}}/pyproject.toml \
		"${python_files[@]}" \
		"${generated_sage_python_files[@]}" \
		"$whitelist_file"

_sage-pytest:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: pytest on Sage test files ==="
	echo "# Collects .sage tests in place as Sage scripts (qc_sage_session), so the"
	echo "# project's conftests and pytest configuration apply."

	sage_test_files_output="$(just --justfile {{justfile()}} -d . _sage-test-files)"
	sage_test_files=()
	if [ -n "$sage_test_files_output" ]; then
		mapfile -t sage_test_files <<<"$sage_test_files_output"
	fi
	py_test_files_output="$(just --justfile {{justfile()}} -d . _sage-python-test-files)"
	py_test_files=()
	if [ -n "$py_test_files_output" ]; then
		mapfile -t py_test_files <<<"$py_test_files_output"
	fi

	if [ "${#sage_test_files[@]}" -eq 0 ] && [ "${#py_test_files[@]}" -eq 0 ]; then
		echo "ERROR: pytest: no test files found (.sage or .py)."
		"{{artifacts}}/scripts/emit-test-writing-directive.sh"
		exit 1
	fi

	test_paths=()
	for test_file in "${sage_test_files[@]:-}" "${py_test_files[@]:-}"; do
		[ -n "$test_file" ] && test_paths+=("$test_file")
	done
	just --justfile {{justfile()}} -d . _sage-pytest-run -p qc_unique_inventory "${test_paths[@]}"

_sage-acceptance-shard file name shard shards:
	#!/usr/bin/env bash
	set -euo pipefail
	out=".ai-review-ci/acceptance/{{name}}-{{shard}}"
	mkdir -p "$out"
	printf '*\n' >.ai-review-ci/.gitignore
	git rev-parse HEAD >"$out/commit"
	sage_python="$(just --justfile {{justfile()}} -d . _sage-python)"
	export PATH="$(dirname "$sage_python"):$PATH"
	export PYTHONPATH="{{artifacts}}/pytest_plugins${PYTHONPATH:+:$PYTHONPATH}"
	timeout --signal=INT 345m "$sage_python" -c "import sage.all, sys, pytest; sys.exit(pytest.main(sys.argv[1:]))" \
		-p qc_sage_session -p qc_test_history --qc-history-dir .ai-review-ci/sage/pytest-history "tests/acceptance/{{file}}" --runxfail -rA --tb=long \
		--shard-id={{shard}} --num-shards={{shards}} --junitxml="$out/junit.xml" 2>&1 | tee "$out/log"

[positional-arguments]
[private]
sage-pytest-focus +pytest_args:
	@just --justfile {{justfile()}} -d . _sage-pytest-run "$@"

[positional-arguments]
[private]
sage-pytest-history *substrings:
	@uv run {{artifacts}}/scripts/pytest_history.py .ai-review-ci/sage/pytest-history "$@"

[positional-arguments]
_sage-pytest-run +pytest_args:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	sage_python="$(just --justfile {{justfile()}} -d . _sage-python)"
	export PATH="$(dirname "$sage_python"):$PATH"
	if ! "$sage_python" -m pytest --version >/dev/null 2>&1; then
		echo "ERROR: pytest is not available in the Sage interpreter's Python."
		echo "       FIX: \"$sage_python\" -m pip install pytest"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	mkdir -p .ai-review-ci/sage/pytest-history
	printf '*\n' >.ai-review-ci/.gitignore
	pytest_args=(-p qc_sage_session -p qc_xfail_issues -p qc_test_history --qc-history-dir .ai-review-ci/sage/pytest-history --durations=20 "$@")
	export PYTHONPATH="{{artifacts}}/pytest_plugins${PYTHONPATH:+:$PYTHONPATH}"

	if "$sage_python" -c "import sage.all, sys, pytest; sys.exit(pytest.main(sys.argv[1:]))" "${pytest_args[@]}"; then
		:
	else
		ec=$?
		echo "ERROR: pytest failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_sage-pytest-coverage:
	#!/usr/bin/env bash
	set -euo pipefail
	source "{{artifacts}}/scripts/heavy-gate-lock.sh"
	echo "============================="
	echo "=== Running: pytest with coverage under the Sage interpreter ==="
	echo "# Same in-place collection as _sage-pytest, run under coverage.py inside Sage's"
	echo "# Python (uvx CPython cannot import sage.*); emits coverage.xml for diff-cover."
	sage_python="$(just --justfile {{justfile()}} -d . _sage-python)"
	export PATH="$(dirname "$sage_python"):$PATH"
	sage_test_files_output="$(just --justfile {{justfile()}} -d . _sage-test-files)"
	sage_test_files=()
	if [ -n "$sage_test_files_output" ]; then
		mapfile -t sage_test_files <<<"$sage_test_files_output"
	fi
	py_test_files_output="$(just --justfile {{justfile()}} -d . _sage-python-test-files)"
	py_test_files=()
	if [ -n "$py_test_files_output" ]; then
		mapfile -t py_test_files <<<"$py_test_files_output"
	fi
	if [ "${#sage_test_files[@]}" -eq 0 ] && [ "${#py_test_files[@]}" -eq 0 ]; then
		echo "ERROR: pytest/coverage: no test files found (.sage or .py)."
		"{{artifacts}}/scripts/emit-test-writing-directive.sh"
		exit 1
	fi
	if ! "$sage_python" -m pytest --version >/dev/null 2>&1; then
		echo "ERROR: pytest is not available in the Sage interpreter's Python."
		echo "       FIX: \"$sage_python\" -m pip install pytest"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if ! "$sage_python" -m coverage --version >/dev/null 2>&1; then
		echo "ERROR: coverage is not available in the Sage interpreter's Python."
		echo "       FIX: \"$sage_python\" -m pip install coverage"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	mkdir -p .ai-review-ci/sage/pytest-history
	printf '*\n' >.ai-review-ci/.gitignore
	pytest_args=(-p qc_sage_session -p qc_xfail_issues -p qc_unique_inventory -p qc_test_history --qc-history-dir .ai-review-ci/sage/pytest-history)
	for test_file in "${sage_test_files[@]:-}" "${py_test_files[@]:-}"; do
		[ -n "$test_file" ] && pytest_args+=("$test_file")
	done
	if [ -n "${QC_TEST_SHARD:-}" ]; then
		uv pip install --python "$sage_python" pytest-split
		pytest_args+=(--splits "${QC_TEST_SHARD#*/}" --group "${QC_TEST_SHARD%/*}" --splitting-algorithm least_duration)
	fi
	export PYTHONPATH="{{artifacts}}/pytest_plugins${PYTHONPATH:+:$PYTHONPATH}"
	project_root="$(pwd -P)"
	export PYTHONPATH="$project_root:$PYTHONPATH"
	project_slug="$(printf '%s' "$project_root" | sed 's#[^A-Za-z0-9._-]#_#g')"
	coverage_root="${XDG_CACHE_HOME:-$HOME/.cache}/quality-control/coverage/$project_slug"
	mkdir -p "$coverage_root"
	export COVERAGE_FILE="$coverage_root/.coverage"
	export COVERAGE_RCFILE="{{configs}}/coverage-sage.ini"
	coverage_driver="$coverage_root/run-under-sage.py"
	cat >"$coverage_driver" <<'DRIVER'
	import sys

	import sage.all
	import pytest

	sys.exit(pytest.main(sys.argv[1:]))
	DRIVER
	if env -u QC_PART -u QC_TEST_SHARD -u QC_COVERAGE_DIR "$sage_python" -m coverage run "$coverage_driver" "${pytest_args[@]}"; then
		:
	else
		ec=$?
		echo "ERROR: pytest failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi
	if "$sage_python" -m coverage xml -o "$coverage_root/coverage.xml"; then
		:
	else
		ec=$?
		echo "ERROR: coverage XML generation failed."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi
	echo "Coverage XML report: $coverage_root/coverage.xml"
	bash "{{artifacts}}/scripts/coverage-shards.sh" save sage "$coverage_root/coverage.xml"

_sage-diff-cover:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: diff-cover against main branch (Sage flavor) ==="
	echo "# Reports coverage gaps on code changed since main branch to ensure new code is tested"
	project_root="$(pwd -P)"
	project_slug="$(printf '%s' "$project_root" | sed 's#[^A-Za-z0-9._-]#_#g')"
	coverage_xml="${XDG_CACHE_HOME:-$HOME/.cache}/quality-control/coverage/$project_slug/coverage.xml"
	reports_output="$(bash "{{artifacts}}/scripts/coverage-shards.sh" list sage "$coverage_xml")"
	mapfile -t reports <<<"$reports_output"
	if [ ! -f "${reports[0]}" ]; then
		echo "ERROR: diff-cover: no coverage.xml at $coverage_xml — coverage step did not produce output."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi
	if uvx --from diff-cover diff-cover "${reports[@]}" --compare-branch ${DIFF_COVER_BASE:-main}; then
		:
	else
		ec=$?
		echo "ERROR: diff-cover found coverage gaps in changed code."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

_sage-mypy:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: mypy static type analysis (Sage-aware) ==="
	echo "# Type checks Python and preparsed Sage files; test files are never targets"
	source "{{artifacts}}/scripts/test-file-paths.sh"
	python_files_output="$(just -f {{justfiles}}/python.just -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	sage_files_output="$(just --justfile {{justfile()}} -d . _sage-qc-files)"
	sage_files=()
	if [ -n "$sage_files_output" ]; then
		mapfile -t sage_files <<<"$sage_files_output"
	fi
	mypy_targets=()
	for pf in "${python_files[@]}"; do
		[ -n "$pf" ] || continue
		is_test_file "$pf" && continue
		mypy_targets+=("$pf")
	done
	if [ "${#mypy_targets[@]}" -eq 0 ] && [ "${#sage_files[@]}" -eq 0 ]; then
		echo "mypy: no Python or Sage files to check."
		exit 0
	fi
	sage_python="$(just --justfile {{justfile()}} -d . _sage-python)"
	export PATH="$(dirname "$sage_python"):$PATH"
	export MYPYPATH="{{infra}}/typings${MYPYPATH:+:$MYPYPATH}"
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_dirs=()
	if [ -n "$exclude_dirs_output" ]; then
		mapfile -t exclude_dirs <<<"$exclude_dirs_output"
	fi
	if [ "${#sage_files[@]}" -gt 0 ]; then
		sage_preparse_dir="$(mktemp -d "${TMPDIR:-/tmp}/qc-mypy-sage.XXXXXX")"
		trap 'if [ -e "$sage_preparse_dir" ]; then rm -rf -- "$sage_preparse_dir"; fi' EXIT
		echo "# Lowering ${#sage_files[@]} Sage file(s) for mypy"
		if ! "$sage_python" "{{artifacts}}/scripts/lower_sage_sources.py" --check; then
			echo "ERROR: Sage mypy requires sageparse.build from tree-sitter-sage in the configured Sage Python." >&2
			exit 1
		fi
		git ls-files --stage -z | while IFS=$'\t' read -r -d '' entry source; do
			case "$entry" in 160000\ *) continue ;; esac
			cp --no-dereference --parents -t "$sage_preparse_dir" -- "$source"
		done
		for sage_file in "${sage_files[@]}"; do
			target="$sage_preparse_dir/$sage_file"
			mkdir -p "$(dirname "$target")"
			cp "$sage_file" "$target"
		done
		if [ "$(basename "$sage_python")" = sage-docker-python ]; then
			startup_file="${SAGE_STARTUP_FILE:-${DOT_SAGE:-$HOME/.sage}/init.sage}"
			startup_source=""
			if [ -e "$startup_file" ]; then startup_source="$(realpath "$startup_file")"; fi
		else
			startup_source="$("$sage_python" -c 'from pathlib import Path; from sage.env import SAGE_STARTUP_FILE; print(Path(SAGE_STARTUP_FILE).resolve() if SAGE_STARTUP_FILE else "")')"
		fi
		"$sage_python" "{{artifacts}}/scripts/lower_sage_sources.py" "$sage_preparse_dir" "$startup_source" "${sage_files[@]}"
		for sage_file in "${sage_files[@]}"; do
			if is_test_file "$sage_file"; then
				sed -i '1i # mypy: ignore-errors' "$sage_preparse_dir/${sage_file%.sage}.py"
				continue
			fi
			mypy_targets+=("${sage_file%.sage}.py")
		done
		while IFS= read -r -d '' python_file; do
			is_test_file "$python_file" || continue
			sed -i '1i # mypy: ignore-errors' "$sage_preparse_dir/$python_file"
		done < <(git ls-files -z -- '*.py')
		for dir in "${exclude_dirs[@]}"; do
			while IFS= read -r -d '' excluded_file; do
				[ -f "$sage_preparse_dir/$excluded_file" ] || continue
				sed -i '$a # mypy: ignore-errors' "$sage_preparse_dir/$excluded_file"
			done < <(cd "$sage_preparse_dir" && find . -path "*/$dir/*" \( -type f -o -type l \) \( -name '*.py' -o -name '*.pyi' \) -print0)
		done
	fi
	if [ "${#mypy_targets[@]}" -eq 0 ]; then
		echo "mypy: no Python or Sage files to check."
		exit 0
	fi
	effective_config="{{configs}}/mypy-sage.ini"
	plugin_packages="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" sage-plugin-packages .)"
	if [ -n "$plugin_packages" ]; then
		plugin_config_dir="$(mktemp -d "${TMPDIR:-/tmp}/qc-mypy-config.XXXXXX")"
		effective_config="$plugin_config_dir/mypy-sage.ini"
		awk -v packages="$plugin_packages" '
			/^packages =$/ { print; n = split(packages, p, "\n"); for (i = 1; i <= n; i++) print "    " p[i]; skip = 1; next }
			skip && /^[ \t]/ { next }
			{ skip = 0; print }
		' "{{configs}}/mypy-sage.ini" >"$effective_config"
	fi
	mypy_run_dir="."
	mypy_flags=()
	original_pythonpath="${PYTHONPATH:-}"
	if [ -n "${sage_preparse_dir:-}" ]; then
		mypy_run_dir="$sage_preparse_dir"
		mypy_flags+=(--explicit-package-bases --cache-dir=/dev/null)
		package_roots="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" package-source-roots .)"
		while IFS= read -r package_root; do
			if [ -d "$sage_preparse_dir/$package_root" ]; then
				export MYPYPATH="$sage_preparse_dir/$package_root${MYPYPATH:+:$MYPYPATH}"
				export PYTHONPATH="$sage_preparse_dir/$package_root${PYTHONPATH:+:$PYTHONPATH}"
			fi
		done <<< "$package_roots"
		relocated_targets="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" relocate-named-packages . "$sage_preparse_dir" "${mypy_targets[@]}")"
		mapfile -t mypy_targets <<< "$relocated_targets"
		if [ -d "$sage_preparse_dir/.qc-package-dirs" ]; then
			export MYPYPATH="$sage_preparse_dir/.qc-package-dirs${MYPYPATH:+:$MYPYPATH}"
		fi
		if [ -d "$sage_preparse_dir/typings" ]; then
			export MYPYPATH="$sage_preparse_dir/typings${MYPYPATH:+:$MYPYPATH}"
		fi
	fi
	mypy_env="$(mktemp -d "${TMPDIR:-/tmp}/qc-mypy-env.XXXXXX")"
	cleanup_mypy() {
		for d in "${sage_preparse_dir:-}" "${plugin_config_dir:-}" "$mypy_env"; do
			if [ -n "$d" ] && [ -e "$d" ]; then rm -rf -- "$d"; fi
		done
	}
	trap cleanup_mypy EXIT
	run_in_sage() {
		"$sage_python" -c 'import os, sys; os.execvp(sys.argv[1], sys.argv[1:])' "$@"
	}
	native_sage_python="$("$sage_python" -c 'import sys; print(sys.executable)')"
	run_in_sage uv venv --quiet --allow-existing --python "$native_sage_python" "$mypy_env"
	typing_groups_output="$(uv run --no-project python "{{artifacts}}/scripts/python_qc_metadata.py" dependency-group-names .)"
	if [ -n "$typing_groups_output" ]; then
		typing_group_args=()
		mapfile -t typing_groups <<<"$typing_groups_output"
		for group in "${typing_groups[@]}"; do
			typing_group_args+=(--only-group "$group")
		done
		lock_env=()
		if [ -n "${UV_LOCKED+x}" ]; then lock_env+=("UV_LOCKED=$UV_LOCKED"); fi
		if [ -n "${UV_FROZEN+x}" ]; then lock_env+=("UV_FROZEN=$UV_FROZEN"); fi
		run_in_sage env "UV_PROJECT_ENVIRONMENT=$mypy_env" "${lock_env[@]}" \
			uv sync --project "$(pwd -P)" --python "$native_sage_python" --no-editable "${typing_group_args[@]}"
	fi
	run_in_sage bash "{{artifacts}}/scripts/qc-python-environment.sh" tools "$mypy_env/bin/python" mypy \
		"sage-mypy-category-plugin @ git+https://github.com/dzackgarza/sagemath-mypy-plugin@main"
	sage_site="$("$sage_python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
	overlay_site="$(run_in_sage "$mypy_env/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
	"$sage_python" -c 'import sys; print("import site; site.addsitedir(" + repr(sys.argv[1]) + ")")' \
		"$sage_site" >"$overlay_site/zz-sage-environment.pth"
	if [ -n "${sage_preparse_dir:-}" ]; then
		python_discovery="$mypy_env/python-discovery"
		printf '#!/usr/bin/env bash\nexport PYTHONPATH=%q\nexec %q "$@"\n' "$original_pythonpath" "$mypy_env/bin/python" > "$python_discovery"
		chmod +x "$python_discovery"
		mypy_flags+=(--python-executable "$python_discovery")
	fi
	if [ -z "${sage_preparse_dir:-}" ] && [ "${#exclude_dirs[@]}" -gt 0 ]; then
		excluded_pathspecs=()
		for dir in "${exclude_dirs[@]}"; do
			excluded_pathspecs+=(":(glob)**/$dir/**/*.py" ":(glob)**/$dir/**/*.pyi")
		done
		git ls-files -z --deduplicate --cached --others --exclude-standard -- "${excluded_pathspecs[@]}" > "$mypy_env/excluded-sources"
		while IFS= read -r -d '' excluded_file; do
			[ -f "$excluded_file" ] || continue
			shadow="$mypy_env/shadow-${#mypy_flags[@]}"
			{ cat -- "$excluded_file"; printf '\n# mypy: ignore-errors\n'; } > "$shadow"
			mypy_flags+=(--shadow-file "$excluded_file" "$shadow")
		done < "$mypy_env/excluded-sources"
		if [ "${#mypy_flags[@]}" -gt 0 ]; then
			mypy_flags+=(--cache-dir=/dev/null)
		fi
	fi
	if (cd "$mypy_run_dir" && run_in_sage "$mypy_env/bin/python" -m mypy \
		--config-file "$effective_config" \
		"${mypy_flags[@]}" \
		"${mypy_targets[@]}"); then
		:
	else
		ec=$?
		echo "ERROR: Sage mypy failed (exit $ec); inspect the diagnostics above."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit $ec
	fi

[private]
test-commit:
    @just -f {{justfiles}}/shared.just -d . _local-check staged

_sage-file-length:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: repository file length ==="
	linecheck_root="${XDG_CACHE_HOME:-$HOME/.cache}/ai-review-ci/linecheck-1.2.1"
	linecheck_bin="$linecheck_root/bin/linecheck"
	if [ ! -x "$linecheck_bin" ]; then
		cargo install --locked --version 1.2.1 --root "$linecheck_root" linecheck
	fi
	exclude_dirs_output="$(uv run {{artifacts}}/scripts/read_qc_excludes.py {{configs}}/qc-excludes.toml)"
	exclude_dirs=()
	if [ -n "$exclude_dirs_output" ]; then
		mapfile -t exclude_dirs <<<"$exclude_dirs_output"
	fi
	exclude_pathspecs=()
	for dir in "${exclude_dirs[@]}"; do
		exclude_pathspecs+=(":(exclude,glob)**/$dir/**")
	done
	git ls-files -z --cached --others --exclude-standard -- "${exclude_pathspecs[@]}" | \
		python3 {{infra}}/scripts/source-paths.py | \
		xargs -0 -r -- "$linecheck_bin" --config {{configs}}/linecheck.yml --

[private]
test-push:
    @just -f {{justfiles}}/shared.just -d . _local-check push

_sage-ast-grep:
	#!/usr/bin/env bash
	set -euo pipefail
	echo "============================="
	echo "=== Running: ast-grep duck-typing audit (Sage-aware) ==="
	echo "# Bans runtime type introspection (hasattr/getattr/setattr/delattr, type(x) comparisons,"
	echo "# __class__/__dict__ probing). Sage research code must declare the mathematical objects it"
	echo "# expects through the type system, not discover them at runtime."
	python_files_output="$(just -f {{justfiles}}/python.just -d . _python-qc-files)"
	python_files=()
	if [ -n "$python_files_output" ]; then
		mapfile -t python_files <<<"$python_files_output"
	fi
	sage_files_output="$(just --justfile {{justfile()}} -d . _sage-qc-files)"
	sage_files=()
	if [ -n "$sage_files_output" ]; then
		mapfile -t sage_files <<<"$sage_files_output"
	fi
	scan_files=("${python_files[@]}")
	if [ "${#python_files[@]}" -eq 0 ] && [ "${#sage_files[@]}" -eq 0 ]; then
		echo "ERROR: ast-grep duck-typing audit: no Python or Sage files found in a Sage project."
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

	if [ "${#sage_files[@]}" -gt 0 ]; then
		sage_python="$(just --justfile {{justfile()}} -d . _sage-python)"
		sage_preparse="$(just --justfile {{justfile()}} -d . _sage-preparse-bin)"

		sage_preparse_dir="$(mktemp -d "${TMPDIR:-/tmp}/qc-astgrep-sage.XXXXXX")"
		trap 'if [ -e "$sage_preparse_dir" ]; then rm -rf -- "$sage_preparse_dir"; fi' EXIT
		echo "# Preparsing ${#sage_files[@]} Sage file(s) for ast-grep"
		copied_sage_files=()
		for sage_file in "${sage_files[@]}"; do
			target="$sage_preparse_dir/$sage_file"
			mkdir -p "$(dirname "$target")"
			cp "$sage_file" "$target"
			copied_sage_files+=("$sage_file")
		done
		(
			cd "$sage_preparse_dir"
			if [ "$(basename "$sage_preparse")" = sage-docker-preparse ]; then
			"$sage_preparse" "${copied_sage_files[@]}" >/dev/null
		else
			"$sage_python" "$sage_preparse" "${copied_sage_files[@]}" >/dev/null
		fi
		)
		for sage_file in "${sage_files[@]}"; do
			generated_file="$sage_preparse_dir/$sage_file.py"
			if [ ! -f "$generated_file" ]; then
				echo "ERROR: Sage preparse did not produce $generated_file"
				"{{artifacts}}/scripts/emit-triage-directive.sh"
				exit 1
			fi
			scan_files+=("$generated_file")
		done
	fi

	findings_file=$(mktemp)
	trap 'if [ -e "$findings_file" ]; then rm -f "$findings_file"; fi; if [ -e "${sage_preparse_dir:-}" ]; then rm -rf -- "$sage_preparse_dir"; fi' EXIT
	npx -y --package @ast-grep/cli ast-grep scan \
		--config {{configs}}/sage-sgconfig.yml \
		--report-style short \
		"${scan_files[@]}" | tee "$findings_file"
	if [ -s "$findings_file" ]; then
		echo "Blocking just test-ci: POLICY.NO_TYPE_ESCAPE"
		"{{artifacts}}/scripts/emit-triage-directive.sh"
		exit 1
	fi

[private]
test-ci:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" sage

[private]
ambient:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" sage --tier ambient

[doc("Run one Sage test file or an exact case in that file.")]
[positional-arguments]
test-file file case="":
    #!/usr/bin/env bash
    set -eu
    path=$(realpath -e --relative-to=. -- "$1")
    case "$path" in
        ../*|*.sage.py) exit 2 ;;
        *.sage|*.py) test -f "$path" ;;
        *) exit 2 ;;
    esac
    exec timeout --kill-after=5s 60s just --justfile {{justfile()}} -d . _sage-pytest-run -- "./${path}${2:+::${2}}"
