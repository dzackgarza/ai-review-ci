#!/usr/bin/env bash
# Canonical per-project QC artifact paths.
#
# One directory per project (keyed by $PWD), one log file per gate,
# OVERWRITTEN on every run: the latest run's full detail is always at the
# same predictable location, so a failed gate never needs a rerun just to
# see what went wrong, and the file doubles as a self-updating work queue.
#
# Usage:
#   qc-log-path.sh <gate-name>        -> prints the gate's log file path
#   qc-log-path.sh --dir              -> prints the project's artifact dir
set -euo pipefail
project_id="$(printf '%s' "$PWD" | tr '/ ' '__')"
dir="${TMPDIR:-/tmp}/ai-review-ci-logs/${project_id}"
mkdir -p "$dir"
if [ "${1:?usage: qc-log-path.sh <gate-name>|--dir}" = "--dir" ]; then
	printf '%s\n' "$dir"
else
	printf '%s/%s.log\n' "$dir" "$1"
fi
