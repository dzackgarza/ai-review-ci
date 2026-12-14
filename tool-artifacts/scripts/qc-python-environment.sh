#!/usr/bin/env bash
set -euo pipefail

provision_tools() (
    local python="$1"
    shift
    local inventory
    inventory="$(mktemp -d)" || return
    trap 'rm -rf -- "$inventory"' EXIT
    uv pip list --python "$python" --format freeze >"$inventory/versions" || return
    uv pip freeze --python "$python" >"$inventory/before" || return
    uv pip install --python "$python" --constraint "$inventory/versions" "$@" || return
    uv pip freeze --python "$python" >"$inventory/after" || return
    LC_ALL=C sort -o "$inventory/before" "$inventory/before" || return
    LC_ALL=C sort -o "$inventory/after" "$inventory/after" || return
    local changed
    changed="$(LC_ALL=C comm -23 "$inventory/before" "$inventory/after")" || return
    if [ -n "$changed" ]; then
        printf 'ERROR: QC tool provisioning replaced native dependency identities:\n%s\n' "$changed" >&2
        return 1
    fi
)

case "$1" in
    project)
        shift
        python="$(uv run --project . --all-groups --exact python -c 'import sys; print(sys.executable)')"
        if provision_tools "$python" "$@" >&2; then
            printf '%s\n' "$python"
        else
            status=$?
            env -u UV_LOCKED uv sync --project . --all-groups --frozen >&2
            exit "$status"
        fi
        ;;
    tools)
        shift
        provision_tools "$@"
        ;;
    *)
        printf 'ERROR: expected project or tools environment mode.\n' >&2
        exit 2
        ;;
esac
