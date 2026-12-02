import "./shared.just"

_check-links:
    #!/usr/bin/env bash
    set -euo pipefail

    if ! command -v lychee >/dev/null 2>&1; then
        echo "FATAL: docs-and-configs QC requires lychee; install it from https://github.com/lycheeverse/lychee" >&2
        exit 1
    fi

    mapfile -d '' -t doc_files < <(git ls-files -z -- '*.md' '*.html' '*.htm' ':(glob,exclude)**/tests/**' ':(glob,exclude)**/test/**' ':(glob,exclude)**/__tests__/**')
    if [ "${#doc_files[@]}" -eq 0 ]; then
        exit 0
    fi

    lychee --no-progress --include-fragments "${doc_files[@]}"

[doc("Check supported staged syntax and report every unexamined file kind.")]
[private]
test-commit:
    @just -f {{infra}}/justfiles/shared.just -d . _local-check staged

[doc("Check supported outgoing committed syntax and report every unexamined file kind.")]
[private]
test-push:
    @just -f {{infra}}/justfiles/shared.just -d . _local-check push

[doc("Run the full profile correctness and quality checks in CI.")]
[private]
test-ci:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" docs-and-configs
