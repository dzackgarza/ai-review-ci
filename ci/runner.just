set shell := ["bash", "-eu", "-o", "pipefail", "-c"]

control_repo := env_var("GITHUB_WORKSPACE")
infra := justfile_directory() / ".."

[private]
install-gate-tools:
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh

opencode_version := "2.4.3"

[doc("Install the pinned OpenCode 2 CLI and export it to subsequent CI steps.")]
[private]
setup-opencode:
    curl -fsSL https://opencode.ai/v2/install | bash -s -- --version {{opencode_version}}
    printf '%s\n' "$HOME/.opencode/bin" >> "$GITHUB_PATH"
    test "$("$HOME/.opencode/bin/opencode" --version)" = "opencode v{{opencode_version}}"

[doc("Prepare installed QC commands and export them to subsequent CI steps.")]
[private]
setup-infra:
    uv sync --locked --project "{{infra}}"
    printf '%s\n' "{{infra}}/.venv/bin" >> "$GITHUB_PATH"

[private]
check-semantic-diff base_ref:
    #!/usr/bin/env bash
    set -euo pipefail
    cd {{control_repo}}
    DIFF_COVER_BASE="origin/{{base_ref}}" just -f "{{infra}}/justfiles/shared.just" -d . _semgrep

[private]
setup-profile profile:
    #!/usr/bin/env bash
    set -euo pipefail
    uv run --project {{infra}} ai-review-ci check-profile \
      --target "{{control_repo}}" \
      --profile "{{profile}}"
    case "{{profile}}" in
      docs-and-configs)
        ;;
      python)
        uv sync --project "{{control_repo}}"
        ;;
      bun)
        cd "{{control_repo}}"
        bun install --frozen-lockfile
        ;;
      bun-python)
        uv sync --project "{{control_repo}}"
        cd "{{control_repo}}"
        bun install --frozen-lockfile
        ;;
      bun-playwright)
        cd "{{control_repo}}"
        bun install --frozen-lockfile
        bunx playwright install --with-deps
        ;;
      rust)
        cd "{{control_repo}}"
        cargo fetch
        ;;
      sage)
        if [ "${SAGE_BIN+x}" != x ]; then
          echo "ERROR: SAGE_BIN must be set for sage profile." >&2
          exit 1
        fi
        if [ ! -x "$SAGE_BIN" ]; then
          echo "ERROR: configured SAGE_BIN is not executable: $SAGE_BIN" >&2
          exit 1
        fi
        sage_python="$("$SAGE_BIN" -c 'import sys; print(sys.executable)')"
        "$sage_python" -c 'import sys, sage.all; assert sys.version_info >= (3, 14); print(sys.version)'
        uv pip install --python "$sage_python" --editable "{{control_repo}}" pytest coverage
        ;;
      *)
        echo "ERROR: unsupported project profile: {{profile}}" >&2
        exit 1
        ;;
    esac

[private]
check-delegation profile:
    uv run --project {{infra}} ai-review-ci check-delegation \
      --target "{{control_repo}}" \
      --profile "{{profile}}"

[private]
check-qc-doctor:
    #!/usr/bin/env bash
    set -euo pipefail

    doctor_payload="{{control_repo}}/.ai-review-ci-doctor.json"
    if uv run --project {{infra}} ai-review-ci doctor-ci \
      --target "{{control_repo}}" \
      --json > "$doctor_payload"; then
        doctor_status=0
    else
        doctor_status=$?
    fi

    printf '```ai-review-ci-doctor-json\n'
    cat "$doctor_payload"
    printf '\n```\n'
    exit "$doctor_status"

[private]
check-pr-description pr_number:
    uv run --project {{infra}} ai-review-ci check-pr-description \
      --repo "${GITHUB_REPOSITORY}" \
      --pr-number "{{pr_number}}" \
      --repo-root "{{control_repo}}"

[private]
check-app-boot profile:
    uv run --project {{infra}} ai-review-ci check-app-boot \
      --target "{{control_repo}}" \
      --profile "{{profile}}"

[doc("Select the next ready itree issue and run OpenCode until clean committed work lands.")]
[private]
run-itree-worker:
    #!/usr/bin/env bash
    set -uo pipefail
    mkdir -p "${WORKER_ARTIFACT_DIR}"
    stderr_log="${WORKER_ARTIFACT_DIR}/worker-stderr.log"
    uv run --project {{infra}} ai-review-ci run-itree-worker \
      --repo "${GITHUB_REPOSITORY}" \
      --target "{{control_repo}}" \
      --artifact-dir "${WORKER_ARTIFACT_DIR}" \
      --model "${WORKER_MODEL}" \
      --max-attempts "${WORKER_MAX_ATTEMPTS}" \
      --turn-timeout-seconds "${WORKER_TURN_TIMEOUT_SECONDS}" \
      --publish-mode "${WORKER_PUBLISH_MODE}" \
      --branch "${GITHUB_REF_NAME}" 2> "$stderr_log"
    status=$?
    cat "$stderr_log" >&2
    if (( status != 0 )) && [ ! -s "${WORKER_ARTIFACT_DIR}/summary.md" ]; then
      {
        printf '## OpenCode itree worker crashed\n\nThe worker exited with status %s before it wrote a summary. Last lines of `worker-stderr.log`:\n\n```\n' "$status"
        tail -n 20 "$stderr_log"
        printf '```\n'
      } > "${WORKER_ARTIFACT_DIR}/summary.md"
      cat "${WORKER_ARTIFACT_DIR}/summary.md" >> "${GITHUB_STEP_SUMMARY}"
    fi
    exit "$status"
