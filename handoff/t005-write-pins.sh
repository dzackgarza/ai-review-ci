#!/usr/bin/env bash
# Writes pins/ of ai-review-ci from the current state of the four guarded repositories.
# Run in the root of an ai-review-ci checkout; AI names the checkout of dzackgarza/ai (default ~/ai), whose protect.py must exist.
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p pins
: > pins/workflows.tsv
: > pins/history.tsv
printf 'tag\tcommit\ttree\n' > pins/suites.tsv
for name in cas-dsl lean-categories lean-cas-dsl-leaf-contracts lean-cas-dsl-leaves; do
    git clone --quiet "https://github.com/dzackgarza/$name.git" "$work/$name"
    main=$(git -C "$work/$name" rev-parse --verify 'refs/heads/main^{commit}')
    printf '%s\t%s\n' "$name" "$main" >> pins/history.tsv
    git -C "$work/$name" ls-tree -r --name-only "$main" -- .github/workflows/ | LC_ALL=C sort | while IFS= read -r path; do
        printf '%s\t%s\t%s\n' "$name" "$path" "$(git -C "$work/$name" cat-file blob "$main:$path" | sha256sum | cut -d' ' -f1)" >> pins/workflows.tsv
    done
done
python3 "${AI:-$HOME/ai}/spec-kit/workflows/protect.py" export > pins/rulesets.json
