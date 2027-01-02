---
name: quality-control
description: "Use when wiring or changing the shared QC hooks, focused test command, CI recipes or scanner configuration."
---

# Quality Control

For agents implementing a project or maintaining the shared QC system.
The implementation lives in this repository; downstream projects use thin recipes.
Read [[policy-index/SKILL|policy-index]] before changing QC rules.
[[test-guidelines/SKILL|test-guidelines]] owns proof quality, while
[[tool-provisioning-and-environment-hygiene/SKILL|tool-provisioning-and-environment-hygiene]]
owns environment preparation.

## Choose the required feedback

For cleanup, remove the disposable material and the code producing it directly.
Skip the failing-test step and verify the retained operation.

For a defect in a retained capability, establish the requested behavior with its smallest
real failing test, commit that regression, repair it, and run the selected case again.
Use one literal case or one file. The shared runner defaults to a 60-second process
budget, preserves the full output and native JUnit report, rejects zero-test selections,
and prevents overlapping focused runs in one repository.

Prepare dependencies once using the project's setup recipe. Focused execution does
not install packages, synchronize environments, rebuild applications, or run the full
suite. Reuse evidence for the same source and selected behavior; a new turn does not
make it stale. Broaden verification only for a named remaining risk or required final
check. Do not stack a full suite, type check, build and manual hook run after a passing
selected test.

Use the project's thin recipe:

```sh
just test-file path/to/test_file.py exact_test_name
just test-file path/to/test_file.py
```

Its shared command is available from a prepared installation:

```sh
ai-test-focus --runner pytest --file tests/test_parser.py --case test_invalid_header
ai-test-focus --runner bun --file tests/parser.test.ts --case 'rejects an invalid header'
```

An existing checkout can run the same implementation without installation:

```sh
python3 ~/ai-review-ci/scripts/test-focus.py --runner pytest --file tests/test_parser.py
```

Use `--python PATH` only when selecting another prepared Python interpreter.
Otherwise the runner uses `AI_REVIEW_CI_TEST_PYTHON` when set, or the caller's
`.venv/bin/python`. A missing runtime fails; provision it once, then retry.
`--case` is literal: pytest uses a node suffix, and the script runners match a test
title with as many of its group titles before it as you give, so that a title inside
`describe.each` selects its test in every repeat. Exit 5 means that nothing matched. Do not turn several names into a regex union. `--junit-report PATH` selects
the native report destination; the default is beside the retained log in Git metadata.
`--timeout SECONDS` changes an explicitly justified budget. Timeout terminates
the owned process group and returns 124. Native test failure statuses stay nonzero.

## Gate boundaries

The three QC gate recipes keep their existing names:

| Recipe | Actual work | Meaning of success |
| --- | --- | --- |
| `test-commit` | Parse the staged files, then run Ruff, the ast-grep house rules and Biome's correctness rules on them. Compile and lint the staged Lean files and their direct importers with Lake. | The change introduces no finding of these checks. |
| `test-push` | The same checks on the outgoing commits, with all importers of a changed Lean file. Then run the fewest test cases that together can refute the changed lines and names. | The change introduces no finding, and the tests with a printed result pass. What is printed as `Not run` has a result only in CI. |
| `test-ci` | Full project suites and the profile's independent type, coverage, architecture, policy and other quality checks. | Read each check's result and the workflow's enforcement setting. |

Local syntax parsers cover Python, Sage, JSON and TOML. Sage requires the prepared
Sage runtime when a changed Sage blob needs parsing. Files that no check examines,
such as Rust source, are reported as not checked. One gate has a budget of 60
seconds, and so have the tests of one push. A check that does not finish, or a test that does not run, is printed as `No result` and refuses the change;
it is not evidence. `ERROR: check unavailable` for Lean names the command that
prepares the locked dependencies; run it, then repeat the gate. A line that starts with `advice:` names a policy finding that the
change introduces; it does not block, but correct it when the policy applies. No local result claims that types or the full suite pass.
The tests run through the repository's `test-file` recipe. In a repository without that
recipe a push runs no test: the gate prints how many it left out, and only CI tests the change.

The installed pre-commit hook also checks the staged source-comment policy using
the prepared central interpreter. It reads the actual index, including Git's
temporary index for pathspec commits; it does not normalize or restage files.
Installers prepare this environment once. Hooks never install it during commits.
Git LFS handling and timing records remain part of the installed hooks.

The comment guard preserves the exact upstream assets installed by Specify 1.4.4
with the generic integration and Bash scripts. The central path and SHA-256 table
is verified against GitHub Spec Kit commit
`c8133f463a586879e3af6dfd2864beb8995a8764`, including its native command-name
rendering in `src/specify_cli/shared_infra.py`. The guard compares the staged blob
with those bytes. It does not trust a consumer's manifest or exclude `.specify/`.
Modified assets and authored files in that directory remain subject to the rule.
For a new upstream release, verify the release source and native installation
before updating the central table; preserve the rejecting regression cases.

Git invokes the appropriate hook during the actual commit or push. Do not invoke
the same hook recipe manually immediately before that operation. Do not bypass
hooks. A hook success does not require repeating its check or manually running
the full suite.

Development CI enforces correctness failures and retains quality-debt findings in
separate complete diagnostics. Keep every required CI check and the selected enforcement intact.
Focused local feedback is not permission to suppress tests, weaken assertions,
add skips, omit tools, hide failures or reduce final acceptance.

A CI workflow that runs on push or pull request finishes in less than 10 minutes, in as
little time as its checks allow. Hard computations and exhaustive combinatorial tests
that need longer are ongoing regression tests: they run in their own workflow on a
schedule (and by manual dispatch), never on push or pull request. A long scheduled
workflow is not a defect; a long push workflow is.

## Commit a red proof

A syntactically valid failing test can be committed normally with active hooks.
The commit gate runs no tests. A push that changes only tests reports the failing
test and does not block. Do not mark the test expected-failing to make a push succeed.

For an issue-tagged proof, use:

```sh
ai-review-ci red-commit --issue 123 \
  --test-command 'just test-file tests/test_parser.py test_invalid_header' \
  -m 'test: reproduce invalid header handling'
```

The command tests the exact staged snapshot in a temporary Git worktree.
It must exit 1 and produce a fresh native JUnit report with a failing test case
and no runner errors. Missing, stale, malformed and zero-test reports do not prove
a behavioral failure. Broken invocation, collection, import, fixture setup and
timeout errors do not authorize a red commit.

The shared runner consumes `AI_REVIEW_CI_JUNIT_REPORT`, set by red-commit to its
fresh report destination. Other runners must receive their native report option
in `--test-command`, matching `--junit-report` (default `red-proof.xml`).
Commands are argument vectors, not shell pipelines. The source checkout's prepared
Python interpreter is exposed through `AI_REVIEW_CI_TEST_PYTHON`; test source
comes from the staged snapshot. Ignored environments are not copied or linked
into that snapshot.

Vitest also requires its native JSON output at `JUNIT_PATH.json`; the shared
runner emits it automatically. Direct invocations add `--reporter=json` and
`--outputFile.json=red-proof.xml.json`, adjusting the path for a different JUnit
destination. This distinguishes actual failed test records from synthetic JUnit
cases produced for collection errors. Both native reports must be fresh; file
errors and disagreement between the reports reject the proof.

A verified proof gets an issue trailer and the actual command/result, then uses
ordinary `git commit` with hooks active. Proof-time mutations stay in the
temporary worktree. HEAD and the staged tree must still match the verified
candidate. Full logs and native reports stay under Git metadata.
On the owner's GitHub projects `red-commit` pushes the verified revision to
`origin/main` and checks remote history. If publication fails, finish the push
of that same commit before continuing. Use `red_committed` for a published
checkpoint. In a repository using native Git stages, choose `red_verified`
instead and leave the commit and push to Spec Kit. Land the fix next.

## Wire a project

Select the language profile declared by the project. Install the shared commands
once with `uv tool install --editable /path/to/ai-review-ci`. The local tiers can
use the installed command directly; the full CI profile preserves the caller
repository with `-d .`:

```justfile
test-commit:
    @ai-review-ci local-check --scope staged

test-push:
    @ai-review-ci local-check --scope push

test-ci:
    @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci
```

Existing `just -f ~/ai-review-ci/justfiles/PROFILE.just -d . test-commit|test-push`
delegation uses the same syntax-check implementation. The doctor accepts only
the matching installed scope at each local tier; CI requires the full profile.

Keep focused test and explicit preparation recipes separate from these hooks.
A domain-specific acceptance command belongs in the required CI/acceptance path;
do not attach a full compiler, build or broad suite to a local commit or push.
Use the existing Sage-focused runner for Sage semantics and the native framework
entrypoint for other prepared test environments.

Shared tool versions, invocation, scanner rules and configuration belong here.
Do not reimplement global QC in each consumer or add per-repository suppressions.
Any repository containing a `Cargo.toml` must invoke `ai-review-ci rust-sweep --target .`
(or `just -f ~/ai-review-ci/justfiles/rust.just -d . _rust-sweep` / `_rust-build`) from every
Rust build recipe; `doctor`, `doctor-preflight`, `check-justfile`, and CI's `rust-build-cleanup`
check fail if any Rust build recipe omits it.
The global pre-push hook runs the repository sweep on every push, before any
exemption or gate, so a repository needs no cleanup recipe of its own. It removes
Git-ignored entries of scratch, cache and build output directories (the list is
`src/ai_review_ci/repo_sweep.py`) that have not changed for seven days; in `dist`,
`build`, `release` and `_site` only when a newer build sits beside them.
Language-specific checks stay in the appropriate profile; shared checks must not
require unrelated languages. A required tool, test set or report being absent is
an actual failed check, not a reason to return success.

When a source change affects a private gate recipe, update the central implementation
and every governed consumer that calls it. The scaffold installer does not overwrite
existing project-owned justfiles, so editing scaffolds alone does not migrate them.
See [README](../../README.md) for installation, profile contracts and CI behavior.

## Repair and verify the owner

Reproduce an observed checker defect through a real temporary downstream repository.
The fixture must exercise the shipped recipe with the caller's cwd, index or
outgoing refs and the actual tool. A self-scan of this infrastructure repository
does not prove downstream behavior. Preserve the failing regression before fixing
the owner, then run the selected case or file.

For a false positive, establish why the source is valid before changing a rule.
External framework dispatch facts belong in the shared rule or whitelist; downstream
type and architecture defects are repaired downstream. Do not lower a threshold,
hide a directory, remove a required scanner or add an ignore merely to obtain green.
Use the policy index and relevant review skill for policy-sensitive findings.

Read complete failure output and the native report. Repair the owned defect.
CI diagnostic output does not redirect an implementation task into unrelated
cleanup, and it does not itself order a new review or delegation. Keep the original
requested behavior and final acceptance obligations.
