#!/usr/bin/env bash
set -euo pipefail

if ! git cat-file -e "$DIFF_COVER_BASE^{commit}" 2>/dev/null; then
  default_branch="$1"
  git config --global --add safe.directory "$GITHUB_WORKSPACE"
  git fetch --no-tags origin "+refs/heads/${default_branch}:refs/remotes/origin/${default_branch}"
  if git show-ref --verify --quiet "refs/remotes/origin/${default_branch}"; then
    if merge_base="$(git merge-base HEAD "origin/${default_branch}")"; then
      DIFF_COVER_BASE="$merge_base"
    elif git rev-parse HEAD^ >/dev/null 2>&1; then
      DIFF_COVER_BASE="$(git rev-parse HEAD^)"
    else
      echo "No usable base commit for CI diff analysis" >&2
      exit 1
    fi
  elif git rev-parse HEAD^ >/dev/null 2>&1; then
    DIFF_COVER_BASE="$(git rev-parse HEAD^)"
  else
    echo "No usable base commit for CI diff analysis" >&2
    exit 1
  fi
  echo "DIFF_COVER_BASE=$DIFF_COVER_BASE" >> "$GITHUB_ENV"
fi
