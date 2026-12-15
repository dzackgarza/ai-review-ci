ai_review_ci_schema_version := "1"
ai_review_ci_profile := "sage"
ai_review_ci_ref := "main"
ai_review_ci_release_channel := "main"
ai_review_ci_workflow_template_version := "1"
ai_review_ci_local_delegation := "global-justfile"
ai_review_ci_default_branch := "main"

[doc("List available recipes.")]
[private]
default:
    @just --list

[doc("Run commit-tier SageMath QC through the central implementation.")]
[private]
test-commit:
    @just -f ~/ai-review-ci/justfiles/sage.just -d . test-commit

[doc("Run the full SageMath test suite before pushing.")]
[private]
test-push:
    @just -f ~/ai-review-ci/justfiles/sage.just -d . test-push

[doc("Run CI acceptance QC through the central implementation.")]
[private]
test-ci:
    @just -f ~/ai-review-ci/justfiles/sage.just -d . test-ci

[doc("Run the scheduled whole-tree audit (semgrep and debt scans) through the central implementation.")]
[private]
ambient:
    @just -f ~/ai-review-ci/justfiles/sage.just -d . ambient

[doc("Run one Sage test file or an exact case in that file.")]
test-file file case="":
    @just -f ~/ai-review-ci/justfiles/sage.just -d . test-file {{quote(file)}} {{quote(case)}}

[private]
setup-fixture:
    #!/usr/bin/env bash
    set -euo pipefail
    test "$(git -C "$HOME/ai-review-ci" rev-parse HEAD)" = 859e3981a05d3fc2eb5255178d0d148df47bbcba
    test -S /run/ai-review-ci/native-build.sock
    test ! -S /var/run/docker.sock
    test ! -S /run/docker.sock
    mkdir -p "$HOME/.cache/qc-reusable-fixture" .fixture-cache test-results
    if [ -f "$HOME/.cache/qc-reusable-fixture/marker" ] || [ -f .fixture-cache/marker ]; then
        test "$(cat "$HOME/.cache/qc-reusable-fixture/marker")" = fixture-547
        test "$(cat .fixture-cache/marker)" = fixture-547
        printf 'hit\n' > test-results/setup-cache.txt
    else
        printf 'fixture-547\n' > "$HOME/.cache/qc-reusable-fixture/marker"
        printf 'fixture-547\n' > .fixture-cache/marker
        printf 'miss\n' > test-results/setup-cache.txt
    fi
    cp tests/fixture.sage.in tests/test_generated.sage
    printf 'QC_FIXTURE_PROVISIONED=1\n' >> "$GITHUB_ENV"
    printf 'SAGE_BIN=%s\n' "${SAGE_BIN:-$(command -v sage)}" >> "$GITHUB_ENV"
    uv build --wheel --out-dir "$RUNNER_TEMP/fixture-wheel"
    python -c 'import pathlib,sys,zipfile; (wheel,) = pathlib.Path(sys.argv[1]).glob("*.whl"); assert "hook-marker.toml" in zipfile.ZipFile(wheel).namelist()' "$RUNNER_TEMP/fixture-wheel"
