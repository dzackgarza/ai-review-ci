# ai-review-ci

`ai-review-ci` owns deterministic quality control for the repositories it governs.
It supplies fast local syntax checks and separate CI diagnostics.
Development CI blocks on correctness failures and retains quality-debt failures as nonblocking evidence.
A stabilized release may additionally enforce all findings through PR review and branch protection.

Development is the default phase; see [CONTRIBUTING.md](./CONTRIBUTING.md) for the later stabilization policy.

## Install into a repository

Run this command from the target repository:

```bash
uvx --from git+https://github.com/dzackgarza/ai-review-ci \
  ai-review-ci install \
  --repo owner/repo \
  --branch main \
  --profile python
```

Supported profiles are `python`, `bun`, `bun-playwright`, `bun-python`, `docs-and-configs`, `rust`, and `sage`.

For Sage, the reusable workflow runs `test-ci` inside `ghcr.io/dzackgarza/sage:develop` (Python 3.14) and installs the consuming project into its Sage interpreter.
A caller's `setup_recipe` runs inside that container, with bun and node installed, and uses the image's Sage.
Sage `ambient` runs whole-tree Semgrep on the Ubuntu runner and requires no Sage installation.

A Sage repository's `tests/acceptance/` suite runs in neither `test-push` nor `test-ci`. It runs on every push in the reusable `.github/workflows/_acceptance.yml`, each file sharded across hosted-runner jobs; its header shows the caller workflow.
The doctor fails a repository that has `tests/acceptance/` and no `.github/workflows/acceptance.yml` calling it.

The default installer writes a root justfile, a push-triggered development.yml workflow, an optional scheduled ambient.yml workflow, and the CI scanner configuration.
The default does not install a pull-request review workflow, PR policy template or branch protection.

Only an explicit --phase stabilized installs those release-era controls.
The caller must decide to freeze a baseline and address existing quality debt before adopting that phase.

Existing repository-owned files are not overwritten.
Use `--skip-scaffold` when a repository already has a root `justfile`.

For a new repository on the `bun-python` profile, especially one with a Tauri crate, read [RUST-TAURI-SETUP.md](RUST-TAURI-SETUP.md) first: it lists every layout, script, installer and CI-tier expectation the gates enforce, in the order that lands the first CI run green.

## QC contract

Each governed repository declares its profile and release reference in the root `justfile`:

```justfile
ai_review_ci_schema_version := "1"
ai_review_ci_profile := "python"
ai_review_ci_ref := "main"
ai_review_ci_release_channel := "main"
ai_review_ci_workflow_template_version := "1"
ai_review_ci_local_delegation := "global-justfile"
ai_review_ci_default_branch := "main"

test-commit:
    @just -f ~/ai-review-ci/justfiles/python.just -d . test-commit

test-push:
    @just -f ~/ai-review-ci/justfiles/python.just -d . test-push

test-ci:
    @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci
```

Run `doctor` to inspect this contract:

```bash
ai-review-ci doctor --target .
ai-review-ci doctor --target . --json
```

The doctor checks the development workflow and delegation without requiring branch protection or label alignment.
For every ai-review-ci reusable workflow job it checks the caller's `with:` keys against
the callee's `workflow_call.inputs`, reporting missing required inputs and undeclared
inputs. For `@main` it uses the canonical workflows from the installed tool version
(the source checkout for an editable install); other refs are resolved through
`gh api` at the specified ref. An unresolvable contract is an error, not a successful check.
Stabilized installations retain the stricter release checks.

## Global Git hooks

Install the hooks once:

```bash
just install-global-hooks
```

The pre-commit hook runs exactly the repository's `just test-commit`, and the pre-push hook runs exactly its `just test-push` for QC. Every central profile's `test-commit` and `test-push` call the private `_local-check` recipe in `justfiles/shared.just`, which runs `scripts/local-check.py` to parse the candidate Git index at commit and every outgoing ref at push.

The staged comment check distinguishes Haskell compiler pragmas from ordinary
comments. It recognizes complete GHC pragma delimiters and known directive names
([GHC pragmas](https://downloads.haskell.org/ghc/latest/docs/users_guide/exts/pragmas.html)).
It also preserves an unchanged, already tracked leading Haddock module header
containing structured copyright and recognized license fields, including Pandoc's
GPL notice. Compare the header against the prior Git blob, not the working tree:
new or modified mixed prose headers do not qualify. All other ordinary comments,
including pre-existing upstream explanatory prose, remain subject to the same
staged comment rule; there is no Haskell or fork-wide exemption.

At push, the hook sets `AI_REVIEW_CI_PRE_PUSH_REMOTE` and passes Git's ref list on stdin for that recipe.

Global hooks also preserve Git LFS behavior.
When Git LFS is installed, the pre-push hook gives the unchanged ref list and original remote arguments to `git lfs pre-push` after QC succeeds (or immediately in a QC-exempt repo).
Failure in either check prevents publishing refs.
The global post-checkout, post-commit, and post-merge hooks forward Git's arguments to their native LFS counterparts, including in QC-exempt repos.
If LFS filters are configured but the executable is missing, the hook reports the broken installation rather than silently skipping LFS.

The staged comment check recognizes canonical LFS pointers with
[`git lfs pointer --check --strict`](https://github.com/git-lfs/git-lfs/blob/main/docs/man/git-lfs-pointer.adoc).
It reads the exact staged object from Git LFS's reported local media directory and verifies its size and SHA-256 identity,
following the [Git LFS object layout](https://github.com/git-lfs/git-lfs/blob/main/docs/spec.md).
It then checks the payload using the original source filename; unstaged working-tree changes cannot hide or introduce a staged finding.
Pointers with [LFS extensions](https://github.com/git-lfs/git-lfs/blob/main/docs/extensions.md) are decoded by Git LFS before checking.
A missing or corrupt local object fails the check before any smudge operation, without fetching from a remote.
Pointer metadata is never treated as source code, and LFS tracking does not exempt source comments from the check.

On machines using LFS, configure its filters with `git lfs install --skip-repo` so LFS does not replace the managed hooks.
Existing global installations should rerun `just install-global-hooks` to install the three post hooks.

A project adds its own cheap checks as extra lines in its root `test-commit` and `test-push` recipes, after the delegated line.

For an intentionally failing commit gate, `ai-review-ci red-commit --issue <number> -m "<message>"` tests the staged candidate in a temporary Git worktree.
The route rejects exempt repositories, missing or unavailable gates, and passing candidates without running formatters in the original checkout.
An isolated failure with ignored local checkout content (such as a virtual environment) omitted is not a red verdict: use a clean checkout with the gate runtime provisioned outside it. Ignored local content is never linked into the candidate, where a mutating recipe could modify it.
A failing candidate commits the original staged content with the issue's `Red-Proof` trailer; unstaged changes and gate-generated edits are not included.
Use an ordinary commit for a failing test that nevertheless passes the development syntax gate.
There is no side-channel script.
The hooks have no tool installation step.
Full suites and broad diagnostics remain in CI.

### Hook timing

Every run of the global `pre-commit` and `pre-push` hooks appends one JSON line to `<git-common-dir>/ai-review-ci/timing/hooks.jsonl` in the repository that ran it.
A commit runs the pre-commit checks and a push runs the pre-push checks, so the record's duration is the time those checks took.
Timing is unconditional: repositories the gate exempts still record how long the check they ran took, and linked worktrees write into the shared common directory.
No threshold is applied -- the log holds raw measurements.

At exit each hook also prints the duration to standard error, for example `pre-commit: checks took 2.3s`, so a commit or push shows how long its checks took.

Each record has:

| Field | Meaning |
| --- | --- |
| `schema` | record format version |
| `hook` | `pre-commit` or `pre-push` |
| `started_at` | hook start, ISO 8601 UTC |
| `duration_ms` | wall-clock hook duration, milliseconds |
| `exit_code` | hook exit status |
| `worktree` | absolute worktree the hook ran in, or null outside one |

The log lives under `.git/`, so Git never tracks it.
`repo-hooks/hook-timing.sh` does the timing; `scripts/hook-timing.py` writes the record.

The tiers are:

- test-commit: validate staged Python, Sage, JSON and TOML syntax; test-push: validate outgoing committed changes only, with no type checker, formatter, external dependency installation, test suite, code-style scanner, or performance restriction.
  Changed .sage blobs are preparsed and syntax-compiled (never executed) using the installed Sage launcher: SAGE_BIN if set, otherwise sage on PATH. No Sage invocation is needed when no .sage blob changed.
  Lean, Rust and Bun source is not subjected to a compile or type gate locally.

- test-ci: run the complete project test suite and individual correctness and code-quality checks on CI; retain each result as a JSON record, individual log, and GitHub job summary.
  Recognized test failures and source-location diagnostics receive stable finding IDs in results.json; unrecognized tool output remains a check-level failure linked to its full log.
  A branch-scoped prior CI snapshot is cached to produce burndown.json with newly failing, persistent, resolved, and currently open check IDs.
  A missing baseline is explicitly reported as unavailable, not treated as zero failures.
  In development, correctness failures block publication.
  Quality-debt failures remain failures in the report without blocking publication.

- ambient: scheduled full-tree maintenance diagnostics, also recorded rather than block publication.

Bun complexity checks compare warnings in changed authored files against the
common ancestor of HEAD and `DIFF_COVER_BASE`. For local runs without that
input, the comparison ref is the locally known remote default (`origin/HEAD`),
`origin/main`, or local `main`, in that order. Set `DIFF_COVER_BASE` explicitly
for other targets; an unresolvable comparison fails rather than silently
passing. The working tree, including non-ignored untracked source, is checked
against that ancestor. The ambient tier continues to report all complexity
warnings throughout the tree.

During implementation, use narrowly targeted tests for the active capability.
Complete suites are CI work.
Refactoring, typing, optimization, deduplication and style cleanup are later roadmap phases, executed by fresh agents rather than interrupting implementation.

### Bun implementation details

The central Bun justfile owns tool configuration and exclusions from
`qc-excludes.toml`. Configuration filename checks follow the tools' own
discovery rules (Biome's `ConfigName::BIOME_JSON`, ESLint's
`FLAT_CONFIG_FILENAMES`, Knip's configuration documentation and lint-staged's
`CONFIG_FILE_NAMES`); Knip and lint-staged can also read package.json keys.
ESLint plugins are installed next to the central flat config because ESM
imports resolve relative to that file, not NODE_PATH or global installs.
Other tools run ephemerally through Bun or uv.

Bun CI runs the suite once through the coverage recipe, including in composed
language profiles. A project with separate test scripts may select its full
suite through `test:ci`; the script must produce the root `lcov.info`.
A failing suite still delivers measured coverage to diff-cover and retains
its own failure status. Playwright projects prove coverage through the
app-boot end-to-end run instead of unit lcov. Source discovery distinguishes
ripgrep's empty selection (exit 1) from actual errors. The slop-scan recipe
places the central configuration at the scan root and evaluates its JSON
output, since the scan command itself has no fail-on flag; scanner errors
remain visible.

### Pytest timing history

Keep timing history out of Git: timings are observations of executions, not
source files. Local runs accumulate independently in the caller's ignored
`.ai-review-ci/python/pytest-history/` and `.ai-review-ci/sage/pytest-history/`
directories; they remain there until removed locally. CI distributes its own
records as GitHub Actions artifacts, not as repository commits or branch caches.

This covers the Python and bun-python profiles, the Sage profile (including
coverage and focused runs), the optional Python GitHub-boundary test step
regardless of caller profile, and Sage acceptance shards. Other profiles and
tiers do not gain a pytest run merely by enabling history retention.

The reusable workflows `.github/workflows/_qc.yml` and
`.github/workflows/_acceptance.yml` publish the JSONL records from the central
pytest recipes after testing, including after test failures when the upload
step can execute. QC artifacts are named
`RUN_ID-RUN_ATTEMPT-TIER-PROFILE-python-pytest-history` or
`RUN_ID-RUN_ATTEMPT-TIER-PROFILE-sage-pytest-history`.
Acceptance shards publish
`RUN_ID-RUN_ATTEMPT-sage-pytest-history-SHARD_NAME-SHARD_INDEX` independently
of the JUnit summary artifacts. The requested retention period is 90 days,
subject to GitHub's repository and organization limits and earlier deletion.
No artifact is created if no history was produced. Cancellation, runner
failure or upload failure can prevent retention.

From a fresh checkout, find the consuming repository's workflow run for the
revision of interest (for push runs, filter by the tested commit):

```bash
gh run list --repo OWNER/REPO --commit SHA
# Select RUN_ID and the exact history artifact name from the run's Artifacts.
history="$(mktemp -d)"
gh run download RUN_ID --repo OWNER/REPO --name ARTIFACT_NAME --dir "$history"
uv run "$HOME/ai-review-ci/tool-artifacts/scripts/pytest_history.py" "$history"
```

Download the other relevant artifacts into the same history directory to
compare runs; the reader accepts optional test-node substrings after the
directory argument. The Actions run page identifies the run and attempt;
for a pull request the actual checkout can be a merge commit rather than
the PR head. Check the full `commit` in each JSONL session record to identify
the tested revision. A dirty session records its base HEAD, not a unique
identity for the modified tree; an unversioned session has no commit.
An interrupted session lacks a finish record. Neither dirty runs nor
unfinished tests establish a complete result for an exact revision.
Compare durations under comparable runner, dependency and test-selection
conditions: the history itself does not establish environment equivalence.

This is a finite cross-checkout retention policy, not a permanent archive:
local-only runs, runs before adoption, and expired or deleted CI artifacts
cannot be retrieved through this mechanism. Keep a downloaded copy outside
Git if longer retention is needed.

### Lean QC prerequisites

`lean-no-sorry` and the composed `lean-qc` require ripgrep (`rg`) on `PATH`.
The reusable `_qc.yml` workflow installs ripgrep; callers outside that workflow must provide it themselves.
The shared `lean-no-sorry` recipe checks this dependency before discovery, including when invoked through `lean-qc`.
Missing ripgrep and discovery errors are operational failures, not clean scans.
Keep this check at the scanner entry point, rather than adding a global installation requirement to local syntax-only gates that do not run the scanner.

## Canonical operations

Install or update the label taxonomy:

```bash
ai-review-ci install-labels --repo owner/repo
```

Only after an explicit stabilized-phase baseline, apply required branch protection:

```bash
ai-review-ci protect-branch --repo owner/repo --branch main --profile python
```

Inspect deterministic policy tripwires:

```bash
ai-review-ci tripwire-index
ai-review-ci check-tripwire-index
```

## Repository layout

```text
.github/workflows/_qc.yml       reusable QC workflow
.github/workflows/_gates.yml    reusable deterministic PR gates
ci/runner.just                  workflow-side deterministic commands
justfiles/                      central profile recipes
scaffolds/                      root justfiles installed into consumers
src/ai_review_ci/               installer, doctor, gates, labels, and tripwires
tool-configs/                   central deterministic tool configuration
tool-artifacts/                 scripts and rules used by QC recipes
```

The policy index lives in [`automated-reviews`](https://github.com/dzackgarza/automated-reviews).

## Development

Create focused commits.
The Git hooks run the applicable QC tier.
Use targeted tests only during iteration.

The central recipes must inspect the caller repository passed with `-d .`. Tests for a recipe must use a real temporary caller repository.
