qc-type := "qc-tooling"
repo := justfile_directory()
global_hooks_source_dir := repo / "repo-hooks"
repo_hooks_source_dir := repo / "repo-hooks"
scaffold_source_dir := repo / "src" / "ai_review_ci" / "scaffolds"
skills_source_dir := repo / "skills"

import "justfiles/agent-temps.just"
import "justfiles/graphify.just"

[doc("Show available recipes.")]
[private]
default:
    @just --list

[doc("Normalize infrastructure files before parse checks inspect them")]
_normalize:
    just -f {{repo}}/justfiles/shared.just -d . _format-structured-text

[doc("Parse-check every infrastructure source: workflow YAML, runner justfile, shell wrappers")]
[private]
check: _normalize
    uv run --project {{repo}} python -c "import ast, pathlib; [ast.parse(p.read_text()) for p in pathlib.Path('src').rglob('*.py')]; [ast.parse(p.read_text()) for p in pathlib.Path('tests').rglob('*.py')]; [ast.parse(p.read_text()) for p in pathlib.Path('scripts').rglob('*.py')]"
    uv run --project {{repo}} python -c "import yaml, pathlib; [yaml.safe_load(p.read_text()) for p in pathlib.Path('.github/workflows').glob('*.yml')]; [yaml.safe_load(p.read_text()) for p in pathlib.Path('src/ai_review_ci/templates').glob('*.yml')]"
    just -f ci/runner.just --list >/dev/null
    just -f justfiles/shared.just --list >/dev/null
    just -f justfiles/python.just --list >/dev/null
    just -f justfiles/qc-tooling.just --list >/dev/null
    just -f justfiles/bun.just --list >/dev/null
    just -f justfiles/rust.just --list >/dev/null
    just -f justfiles/sage.just --list >/dev/null
    just -f justfiles/lean.just --list >/dev/null
    bash -n tool-artifacts/scripts/emit-test-writing-directive.sh
    sh -n repo-hooks/pre-commit
    sh -n repo-hooks/pre-push
    sh -n repo-hooks/hook-timing.sh
    sh -n repo-hooks/lfs-hooks.sh
    sh -n repo-hooks/lfs-post-hook

[doc("Compile the tool of the file-length recipe, whose tests compiled it in two CI jobs of every push.")]
[private]
_ci-linecheck:
    @"{{repo}}/tool-artifacts/scripts/linecheck-bin.sh"

[doc("Check that skill markdown links are checkout-relative and resolvable.")]
[private]
check-skill-links:
    uv run tool-artifacts/scripts/check_skill_links.py

[doc("Time the Lean commit and push tiers of this checkout on a copy of a prepared Lake project; record each run and print the push budget. It builds the project and takes minutes.")]
[private]
measure-lean-tiers dir *options:
    python3 "{{repo}}/scripts/measure_lean_tiers.py" {{quote(dir)}} {{options}}

[doc("Prepare the Mathlib cache of the timing fixture; Lake reuses a cache that is already there.")]
[private]
_prepare-mathlib-fixture:
    cd "{{repo}}/tests/fixtures/mathlib-project" && lake exe cache get

[doc("Acceptance of milestone 005 v1.1a: the timing and line-form tests, then a measurement of the fixture project.")]
[private]
_accept-005-v1-1a:
    just test-file tests/test_measure_lean_tiers.py
    just test-file tests/test_local_feedback.py
    just measure-lean-tiers tests/fixtures/mathlib-project
    uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q -rP tests/test_local_lean_environment.py -m lean_boundary -k "slow_build or held"

[doc("Acceptance of milestone 005 v1.2a: the Lean boundary tests, then the push output of a nested consumer package.")]
[private]
_accept-005-v1-2a:
    uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q tests/test_local_lean*.py -m lean_boundary
    uv run --no-project --python 3.14 --with pytest==9.1.1 python -m pytest -q -rP tests/test_local_lean_packages.py -m lean_boundary -k test_nested_consumer_is_named

[doc("Acceptance of milestone 005 v1.2b: the cases of the declaration linters, then the Lean boundary tests and the cases on the Mathlib fixture.")]
[private]
_accept-005-v1-2b:
    just test-file tests/test_declaration_lint.py
    just _test-marked "lean_boundary or mathlib_boundary" tests/test_local_lean*.py tests/test_declaration_lint.py

[doc("Compare the guarded repositories with the pins in pins/ and print the findings; nothing is pinned and no issue is opened.")]
[private]
_watch-dry-run:
    python3 "{{repo}}/scripts/watch.py" all --dry-run

[doc("Acceptance of milestone 005 v1.1b: the tests of the append-only check and of the watch, then the watch on the live repositories.")]
[private]
_accept-005-v1-1b:
    just test-file tests/test_append_only.py
    just test-file tests/test_watch.py
    just _watch-dry-run

[doc("Run one literal test file or exact case (pytest for .py, bun test for .ts) with a 60-second default budget.")]
test-file file test_case="":
    @python3 "{{repo}}/scripts/test-focus.py" --runner {{if file =~ '\.ts$' { "bun" } else { "pytest" } }} --file {{quote(file)}} {{if test_case == "" { "" } else { "--case " + quote(test_case) }}}

[private]
_check-venv:
    @if test -L "{{repo}}/.venv"; then echo "This command can change a shared .venv. Prepare a separate environment for this checkout." >&2; exit 1; fi

[doc("Prepare the locked .venv that test-file runs pytest with.")]
[private]
_prepare-test: _check-venv
    UV_PROJECT_ENVIRONMENT="{{repo}}/.venv" uv sync --locked --project "{{repo}}"

[doc("Commit gate: syntax, correctness and slop checks of the staged change; the host-boundary tests when a staged file is one that they guard.")]
[private]
[script("bash")]
test-commit:
    set -euo pipefail
    just -f {{repo}}/justfiles/qc-tooling.just -d . test-commit
    guarded=$(printf '%s\n' scripts/sage-docker scripts/sage-cloud.py scripts/check_open_run.py repo-hooks/pre-commit; git grep -l 'pytest.mark.host_boundary' -- tests || true)
    if git diff --cached --name-only | grep -qxF "$guarded"; then
        just -f {{repo}}/justfile -d . test-host-boundary
    fi

[doc("Host-boundary gate: run the tests of this host's Sage launchers and host tools, which CI runners cannot provide.")]
[private]
test-host-boundary: _check-venv
    "{{repo}}/.venv/bin/python" -m pytest -q -m host_boundary

[doc("Run the tests of the given files that carry the marker expression, which the default options deselect.")]
[private]
_test-marked marker +files:
    "{{repo}}/.venv/bin/python" -m pytest -q -m "{{marker}}" {{files}}

[doc("Push gate: the commit checks on the outgoing commits, then the tests of the change within the time budget.")]
[private]
test-push:
    just -f {{repo}}/justfiles/qc-tooling.just -d . test-push

[doc("CI runs full suites and independent quality checks; the development workflow enforces correctness.")]
[private]
test-ci:
    just -f {{repo}}/justfiles/qc-tooling.just -d . test-ci

[doc("Ambient gate: full-repo deferred-debt audit, run on a schedule (ambient.yml), never in the PR/push gate. Delegates to the qc-tooling profile.")]
[private]
ambient:
    just -f {{repo}}/justfiles/qc-tooling.just -d . ambient

[doc("gh-boundary gate: run this repository's real GitHub API tests through the canonical Python profile; _qc.yml scopes GH_TOKEN to this recipe's step alone.")]
[private]
test-gh-boundary:
    just -f {{repo}}/justfiles/python.just -d . test-gh-boundary

[doc("Refresh this checkout's installed Sage launchers or provision a target repository with QC arguments.")]
[private]
[script("bash")]
[positional-arguments]
install *args:
    if (( $# )); then
        exec just install-qc "$@"
    fi
    if [[ "$HOME/.local/bin/sage" -ef "{{repo}}/scripts/sage-docker" ]]; then
        exec just install-sage-launchers
    fi

[doc("Install the complete QC enforcement surface into a target repo.")]
[private]
install-qc repo branch profile target=".":
    uv run ai-review-ci install --target {{target}} --repo {{repo}} --branch {{branch}} --profile {{profile}}

[doc("Create/update the canonical label taxonomy on a target repo (idempotent).")]
[private]
install-labels repo:
    uv run ai-review-ci install-labels --repo {{repo}}

[doc("Prepare the scanner environment once and install globally managed Git hooks.")]
[private]
install-global-hooks:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "${GIT_GLOBAL_HOOKS_DIR+x}" != x ]]; then
        echo "ERROR: GIT_GLOBAL_HOOKS_DIR must be set to the global Git hooks directory."
        exit 1
    fi
    global_hooks_dir="$GIT_GLOBAL_HOOKS_DIR"
    just --justfile "{{repo}}/justfile" _prepare-test

    for hook in pre-commit pre-push post-checkout post-commit post-merge; do
        source="{{ global_hooks_source_dir }}/$hook"
        if [[ ! -x "$source" ]]; then
            echo "Error: missing executable global hook source: $source"
            exit 1
        fi
    done

    mkdir -p "$global_hooks_dir"

    for hook in pre-commit pre-push post-checkout post-commit post-merge; do
        source="{{ global_hooks_source_dir }}/$hook"
        target="$global_hooks_dir/$hook"
        if [[ -e "$target" && ! -L "$target" ]]; then
            echo "Error: refusing to replace non-symlink global hook: $target"
            exit 1
        fi
        ln -snf "$source" "$target"
    done

    git config --global core.hooksPath "$global_hooks_dir"
    git config --global merge.generated.name "Generated file: take the upstream side of a conflict, then generate it again"
    git config --global merge.generated.driver "git merge-file --ours %A %O %B"
    git config --global core.hooksPath

[doc("Link current skills and prune dangling links owned by this checkout.")]
[private]
install-skills:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "${AI_SKILLS_DIR+x}" != x ]]; then
        echo "ERROR: AI_SKILLS_DIR must be set to your skills directory (e.g. ~/ai/opencode/skills). Set it in ~/.envrc."
        exit 1
    fi
    skills_dir="$AI_SKILLS_DIR"
    source_dir="$(realpath -m -- "{{ skills_source_dir }}")"
    mkdir -p "$skills_dir"
    shopt -s nullglob

    for skill in "$source_dir"/*/; do
        skill="${skill%/}"
        name="$(basename "$skill")"
        target="$skills_dir/$name"
        if [[ -L "$target" ]]; then
            resolved="$(realpath -m -- "$target")"
            skill_path="$(realpath -m -- "$skill")"
            if [[ "$resolved" == "$skill_path" ]]; then
                continue
            fi
            if [[ "$resolved" != "$source_dir/"* ]]; then
                echo "Error: refusing to replace skill link owned by another source: $target" >&2
                exit 1
            fi
        elif [[ -e "$target" ]]; then
            echo "Error: refusing to replace non-symlink skill: $target"
            exit 1
        fi
        ln -snf -- "$skill" "$target"
        echo "$target -> $skill"
    done

    shopt -s dotglob
    for target in "$skills_dir"/*; do
        if [[ -L "$target" && ! -e "$target" ]]; then
            resolved="$(realpath -m -- "$target")"
            if [[ "$resolved" == "$source_dir/"* ]]; then
                rm -- "$target"
                echo "Pruned deleted skill link: $target"
            fi
        fi
    done

[doc("Link this machine's Docker-backed Sage launchers into ~/.local/bin.")]
[private]
install-sage-launchers:
    @"{{repo}}/scripts/sage-docker" --install-launchers

[doc("Prepare the scanner environment once and install repo-local hook symlinks.")]
[private]
install-repo-hooks target=".":
    #!/usr/bin/env bash
    set -euo pipefail

    target_repo="{{target}}"
    just --justfile "{{repo}}/justfile" _prepare-test
    hooks_dir="$(git -C "$target_repo" rev-parse --git-path hooks)"
    case "$hooks_dir" in
        /*) ;;
        *) hooks_dir="$target_repo/$hooks_dir" ;;
    esac
    mkdir -p "$hooks_dir"

    for hook in pre-commit pre-push; do
        source="{{ repo_hooks_source_dir }}/$hook"
        if [[ ! -x "$source" ]]; then
            echo "Error: missing executable repo hook source: $source"
            exit 1
        fi
        target_path="$hooks_dir/$hook"
        if [[ -e "$target_path" && ! -L "$target_path" ]]; then
            echo "Error: refusing to replace non-symlink repo hook: $target_path"
            exit 1
        fi
        ln -snf "$source" "$target_path"
    done

    echo "$hooks_dir"

[doc("Copy a repo-local QC delegation scaffold into a target repository.")]
[private]
install-qc-scaffold profile target=".":
    #!/usr/bin/env bash
    set -euo pipefail

    profile={{ quote(profile) }}
    source_root="{{ scaffold_source_dir }}"
    target_repo={{ quote(target) }}

    if [[ -z "$profile" || "$profile" == */* || "$profile" == "." || "$profile" == ".." || ! -d "$source_root/$profile" ]]; then
        available="$(find "$source_root" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | LC_ALL=C sort | paste -sd ',' | sed 's/,/, /g')"
        echo "Error: profile must be one of: $available"
        exit 1
    fi
    source_dir="$source_root/$profile"
    if [[ ! -d "$target_repo" ]]; then
        echo "Error: target repository directory does not exist: $target_repo"
        exit 1
    fi

    while IFS= read -r -d '' source_file; do
        relative_path="${source_file#$source_dir/}"
        target_path="$target_repo/$relative_path"
        if [[ -e "$target_path" ]]; then
            echo "Error: refusing to overwrite existing scaffold target: $target_path"
            exit 1
        fi
    done < <(find "$source_dir" -type f -print0)

    cp -R "$source_dir/." "$target_repo/"
    echo "$target_repo"
