infra := justfile_directory() / ".."
justfiles := infra / "justfiles"

_commit-recipes := "_normalize _python-syntax _mypy"
_push-recipes := "_pytest"
_ci-recipes := "_pytest_with_coverage _diff-cover _deptry _import-linter"

[doc("Check supported staged syntax and report every unexamined file kind.")]
[private]
test-commit:
    @just -f {{justfiles}}/shared.just -d . _local-check staged

[doc("Check supported outgoing committed syntax and report every unexamined file kind.")]
[private]
test-push:
    @just -f {{justfiles}}/shared.just -d . _local-check push

[doc("Run the full profile correctness and quality checks in CI.")]
[private]
test-ci:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" qc-tooling

[doc("Report whole-repository quality debt on the scheduled audit.")]
[private]
ambient:
    @python3 "{{justfile_directory()}}/../scripts/ci-triage.py" qc-tooling --tier ambient
