#!/usr/bin/env bash
set -euo pipefail

action="$1"
suite="$2"
report="$3"

case "$action" in
    save)
        if [ -n "${QC_TEST_SHARD:-}" ]; then
            mkdir -p "$QC_COVERAGE_DIR"
            # The reader's checkout can stand at another path than a job container's.
            sed "s#$(pwd -P)/##g" "$report" >"$QC_COVERAGE_DIR/$suite-${QC_TEST_SHARD/\//-of-}.${report##*.}"
        fi
        ;;
    list)
        if [ -z "${QC_COVERAGE_DIR:-}" ]; then
            printf '%s\n' "$report"
            exit 0
        fi
        shopt -s nullglob
        shards=("$QC_COVERAGE_DIR/$suite"-*-of-*."${report##*.}")
        if [ "${#shards[@]}" -eq 0 ]; then
            printf 'ERROR: no test shard left a %s coverage report in %s.\n' "$suite" "$QC_COVERAGE_DIR" >&2
            exit 1
        fi
        count="${shards[0]##*-of-}"
        count="${count%.*}"
        if [ "${#shards[@]}" -ne "$count" ]; then
            printf 'ERROR: %s of %s test shards left a %s coverage report:\n' "${#shards[@]}" "$count" "$suite" >&2
            printf '  %s\n' "${shards[@]##*/}" >&2
            exit 1
        fi
        printf '%s\n' "${shards[@]}"
        ;;
    *)
        printf 'ERROR: expected save or list.\n' >&2
        exit 2
        ;;
esac
