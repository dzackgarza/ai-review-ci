#!/usr/bin/env bash
set -euo pipefail
root="${XDG_CACHE_HOME:-$HOME/.cache}/ai-review-ci/linecheck-1.2.1"
if [ ! -x "$root/bin/linecheck" ]; then
	cargo install --locked --version 1.2.1 --root "$root" linecheck >&2
fi
printf '%s\n' "$root/bin/linecheck"
