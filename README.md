# ai-review-ci

[Architecture map](ARCHITECTURE.md) — implemented subsystems, source references, diagrams and machine-readable model.

`ai-review-ci` owns deterministic quality control for the repositories it governs.
It supplies fast local checks and separate CI diagnostics.
Development CI blocks on correctness failures and retains quality-debt failures as nonblocking evidence.

Development is the default phase; see [CONTRIBUTING.md](./CONTRIBUTING.md) for the later stabilization policy.

## Install into a repository

Run this command from the target repository:

```bash
uvx --from git+https://github.com/dzackgarza/ai-review-ci \
  ai-review-ci install \
  --branch main \
  --profile python
```

Supported profiles are `python`, `bun`, `bun-playwright`, `bun-python`, `docs-and-configs`, `haskell`, `rust`, and `sage`.

For Sage, the reusable workflow runs `test-ci` inside `ghcr.io/dzackgarza/sage:develop` (Python 3.14) and installs the consuming project into its Sage interpreter.
A caller's `setup_recipe` runs inside that container, with bun and node installed, and uses the image's Sage.
Sage `ambient` runs whole-tree Semgrep on the Ubuntu runner and requires no Sage installation.

`_qc.yml` runs everything in one job by default. A repository whose push run takes longer splits it with the `parts` input:

```yaml
with:
  tier: test-ci
  profile: python
  parts: '["checks", "tests-1-of-3", "tests-2-of-3", "tests-3-of-3"]'
```

`tests` holds the test suites with their coverage reports and `checks` holds every other check. `tests-I-of-N` runs shard I of N of each suite, and a last job then reports the coverage of the changed lines from all the shards together, so the parts run the same checks as one job.
In a Sage repository, `checks-static` and `checks-sage` split `checks` once more: `checks-static` holds the checks that need no Sage installation and runs on the plain runner, without the container; `checks-sage` holds the four that preparse or import Sage code. `with-sage` holds `checks-sage` and `tests` in one job: two jobs in the container each download the Sage image, which takes three to five minutes, for about a minute of checks.
[pytest-split](https://jerry-git.github.io/pytest-split/) selects the tests of a Python or Sage shard, and `--shard` those of [bun test](https://bun.com/docs/test) and [Vitest](https://vitest.dev/guide/improving-performance.html#sharding). A `test:ci`, `coverage` or `test` package script reads its shard as `INDEX/COUNT` from `QC_TEST_SHARD`.
The caller's `test-ci` and `setup_recipe` get the part's name in `QC_PART`, so a repository can add parts of its own that its recipe handles.
`sage_image` replaces the container of the Sage profile, for example with a smaller tag. The other profiles run in no container; [SAGE-CONTAINER.md](SAGE-CONTAINER.md#use-the-image) names the image for a job of your own that needs TeX, pandoc or Lean.
A repository with a `Cargo.lock` keeps its compiled dependencies between runs, one cache for the shards of a suite and one for each other part ([rust-cache](https://github.com/Swatinem/rust-cache)).

A Sage repository's `tests/acceptance/` suite runs in neither `test-push` nor `test-ci`. It runs on every push in the reusable `.github/workflows/_acceptance.yml`, each file sharded across hosted-runner jobs; its header shows the caller workflow.
The doctor fails a repository that has `tests/acceptance/` and no `.github/workflows/acceptance.yml` calling it.

The installer writes a root justfile, a push-triggered development.yml workflow, a scheduled ambient.yml workflow for every profile except `docs-and-configs`, and the CI scanner configuration.

The `audit-closures` command reconciles a completed issue closure against the committing diff of the closer (commit or merged pull request), then posts a coverage-confirming comment or reopens the issue with a per-ask ledger. A null or non-code closer is never treated as a diff: the auditor looks for exactly one independently attributable commit or pull-request reference in the issue's pre-closure comments, and otherwise records every ask as unverified. Not-planned and duplicate closures are untouched.

The reusable auditor is the composite action `actions/issue-close-audit/action.yml` in this repository. `install` writes the thin downstream trigger `.github/workflows/issue-close-audit.yml`, which runs the auditor on `issues.closed` and on an hourly schedule; the trigger only passes the repository, event issue, lookback and ref to the centrally owned action. The scheduled sweep is the backstop for closures made while the event could not run, such as a disabled workflow or a cross-machine change.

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
    @ai-review-ci local-check --scope staged

test-push:
    @ai-review-ci local-check --scope push

test-ci:
    @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci
```

Run `doctor` to inspect this contract:

```bash
ai-review-ci doctor --target .
ai-review-ci doctor --target . --json
```

The doctor checks the development workflow and delegation without requiring label alignment.
It reports each public recipe that declares no parameter: a public recipe is a focused check whose parameter selects one file or one case, and every other recipe is `[private]` (Just also treats a name that starts with `_` as private).
It reports a `pre-commit` or `pre-push` hook, as Git resolves it for the repository, that is not the file `repo-hooks/NAME` at the top level of a checkout of `dzackgarza/ai-review-ci`; `install-global-hooks` installs links to those files. `ai-review-ci install` ends with the doctor, so it fails on a machine where the shared hooks are not installed.
It reports a `test-commit` or `test-push` whose delegation to `ai-review-ci/justfiles/NAME.just` names the recipe of another tier.
Two kinds of repository that the shared hooks do not gate have the state `exempt` and no findings about the repository, and `exemption` gives the reason: a wiki repository (the directory name or `origin` ends in `.wiki` or `.wiki.git`), or an `origin` that is not under the `dzackgarza` account.
For every ai-review-ci reusable workflow job it checks the caller's `with:` keys against the callee's `workflow_call.inputs`, reporting missing required inputs and undeclared inputs.
For `@main` it uses the canonical workflows from the installed tool version (the source checkout for an editable install); other refs are resolved through `gh api` at the specified ref.
An unresolvable contract is an error, not a successful check.
The doctor also rejects tracked consumer-owned QC suppression files. Root-relative `archives/provenance/` is reserved for frozen source history: preserved copies of configuration there are evidence, not active suppression files. Other excluded scan directories do not exempt suppression files from the doctor.

The doctor also checks its own installation. When the running `ai-review-ci` package comes from a Git checkout (`src/ai_review_ci` under the checkout's top level) and that checkout has a fetched `origin/main` that `HEAD` does not contain, it reports an `installation` error naming the checkout and its ahead and behind counts. Every target repository on that host then shows the finding, exempt ones too, because each runs the same stale central QC; the status is `misconfigured` and the doctor exits 1. Without it, an exempt report has the status `current`. A wheel install, or a checkout without a fetched `origin/main`, gives no such finding. `ai-review-ci install` ends with the doctor, so it fails from a stale checkout.

### Local Graphify index

Run these commands in a checkout, or pass `--target PATH` to operate on a different
worktree. They resolve the Git root, so a subdirectory selects the whole checkout.

```sh
ai-review-ci graphify-setup
ai-review-ci graphify-check
ai-review-ci graphify-refresh
```

`graphify-setup` uses the [Graphify](https://github.com/Graphify-Labs/graphify)
CLI on PATH. If it is missing, setup uses `uv tool install` to install
`graphifyy[leiden,mcp]`. It prepares a private, Git-ignored `graphify-out/`
and runs `graphify update .` locally. Setup preserves existing scan settings.
For new configurations it maps Python stubs and Sage files to the Python parser
when those extensions occur in the checkout.

`graphify-refresh` indexes the files on disk, including uncommitted edits.
Use `--force` to allow a smaller graph after deletions. Use `--rebuild` to
save a damaged graph as `graph.json.<timestamp>.bak` and rebuild without merging it.
The commands leave Git hooks and agent instructions alone.

`ai-review-ci doctor --target .` reports a `graphify` warning on governed
checkouts when the CLI or graph is missing, unreadable or empty. The text
output gives a repair command and `--json` includes it in `remediation_commands`.
This local warning leaves the QC verdict unchanged. To require a usable graph,
run `ai-review-ci graphify-check`. It returns a nonzero exit code on failure
and works on exempt checkouts too. Hosted `doctor-ci`, preflight and the
installation proof do not require a local index.

The same three names are private recipes in the central justfile and
`justfiles/shared.just`. For example, from a consumer checkout, run
`just -f ~/ai-review-ci/justfiles/shared.just -d . graphify-refresh`.
From the central checkout, run `just graphify-setup /path/to/consumer`.

## Global Git hooks

Install the hooks once.
This prepares the central scanner environment; commit and push execution then uses prepared tools:

```bash
just install-global-hooks
```

The pre-commit hook first requires an open Spec Kit workflow run in the working tree: a run in `.specify/workflows/runs/` whose status is not `completed` or `aborted`. With no open run it refuses the commit and prints the `speckit-flow start` command. A commit with `SPECKIT_TRIVIAL=1` in its environment declares a trivial task and passes with no run. `scripts/check_open_run.py` owns this check. A commit whose staged paths are all Markdown documents (`.md`) passes with no check at all, and so does a push to an existing branch whose outgoing commits change only such documents; a commit or push that a workflow makes itself still passes the workflow guard. `scripts/check_docs_only.py` decides this. When the remote branch has commits that the clone lacks, the pre-push hook refuses the push before any check, because Git calls the hook first and then refuses such a push itself. For QC the pre-commit hook then runs exactly the repository's `just test-commit`, and the pre-push hook runs exactly its `just test-push`. The installed `ai-review-ci local-check --scope staged|push` command parses the candidate Git index at commit and outgoing refs at push. A rejected `test-commit` retains its complete output and prints the shared failure directive from `~/ai/hooks/pre-commit-failed.md`, recommending existing reasoning skills without changing the gate verdict.
Install it once with `uv tool install --editable /path/to/ai-review-ci`. Existing central profiles delegate through `scripts/local-check.py` to the same package implementation.
Both interfaces retain Git's temporary index and pre-push ref input.
CI still delegates to the complete declared profile.

The staged comment check distinguishes Haskell compiler pragmas from ordinary comments.
It recognizes complete GHC pragma delimiters and known directive names ([GHC pragmas](https://downloads.haskell.org/ghc/latest/docs/users_guide/exts/pragmas.html)). It also preserves an unchanged, already tracked leading Haddock module header containing structured copyright and recognized license fields, including Pandoc's GPL notice.
Compare the header against the prior Git blob, not the working tree: new or modified mixed prose headers do not qualify.
In `.py` source it preserves Sage's complete GPL-2.0-or-later notice block only when the prior tracked blob carries the identical notice as Python comments.
The eight pinned Spec Kit 1.4.4 scaffold assets are recognized only at their exact upstream paths and SHA256 contents; altered assets, forged manifests and authored copies remain checked.
A file that the change only moves, with no change of content, keeps its comments, because the change does not write them. A move that also edits the file, a copy, and a move that puts the file under other comment rules, such as from `.md` to `.lean`, are checked like a new file.
Markdown documents and BibTeX bibliographic data (`.bib`) are not program source; generated Better BibTeX headers and quality reports remain untouched.
Other ordinary comments in source, including upstream explanatory prose, remain subject to the staged comment rule; there is no source-language or repository exemption.

At push, the hook sets `AI_REVIEW_CI_PRE_PUSH_REMOTE` and passes Git's ref list on stdin for that recipe.

### One push to main at a time

The checks of a push take a while, and a push that lands meanwhile makes Git refuse the first one, so two clones that push often can keep each other from landing.
A repository opts in with a branch `push-turn` on its remote: `python3 scripts/push_turn.py open origin`, run in a clone of that repository, makes it.
From then on the pre-push hook takes the turn before the checks of a push to main and gives it back after them, also when they fail.
A push that finds the turn taken waits. When main moved meanwhile, the hook runs no check, keeps the turn for that clone, and names the commands that bring it up to date.
The turn is the one commit of that branch, and Git's `--force-with-lease` lets one of two clones replace it. The holder renews it while its checks run, so the turn of a process that is gone ends by itself.
A program that pushes without this hook takes a turn with `python3 scripts/push_turn.py run origin COMMAND`.

### Conflicts in generated files

`just install-global-hooks` also defines the Git merge driver `generated`. A repository names it for a file that a program writes, with `PATH merge=generated` in `.gitattributes`.
A merge or rebase then takes the upstream side where both sides changed the same lines, because no hand can settle such a conflict. Generate the file again afterwards; the check that compares it with its sources refuses a push without this.

Global hooks also preserve Git LFS behavior.
When Git LFS is installed, the pre-push hook gives the unchanged ref list and original remote arguments to `git lfs pre-push` after QC succeeds (or immediately in a QC-exempt repo).
Failure in either check prevents publishing refs.
The global post-checkout, post-commit, and post-merge hooks forward Git's arguments to their native LFS counterparts, including in QC-exempt repos.
If LFS filters are configured but the executable is missing, the hook reports the broken installation rather than silently skipping LFS.

The staged comment check recognizes canonical LFS pointers with [`git lfs pointer --check --strict`](https://github.com/git-lfs/git-lfs/blob/main/docs/man/git-lfs-pointer.adoc).
It reads the exact staged object from Git LFS's reported local media directory and verifies its size and SHA-256 identity, following the [Git LFS object layout](https://github.com/git-lfs/git-lfs/blob/main/docs/spec.md).
It then checks the payload using the original source filename; unstaged working-tree changes cannot hide or introduce a staged finding.
Pointers with [LFS extensions](https://github.com/git-lfs/git-lfs/blob/main/docs/extensions.md) are decoded by Git LFS before checking.
A missing or corrupt local object fails the check before any smudge operation, without fetching from a remote.
Pointer metadata is never treated as source code, and LFS tracking does not exempt source comments from the check.

On machines using LFS, configure its filters with `git lfs install --skip-repo` so LFS does not replace the managed hooks.
Existing global installations should rerun `just install-global-hooks` to install the three post hooks.

A project adds its own cheap checks as extra lines in its root `test-commit` and `test-push` recipes, after the delegated line.

A syntactically valid failing test can be committed normally with active hooks.
For an issue-tagged proof, supply the focused command explicitly:

```sh
ai-review-ci red-commit --issue 123 \
  --test-command 'just test-file tests/test_parser.py test_invalid_header' \
  -m 'test: reproduce invalid header handling'
```

The command runs without a shell against the exact staged snapshot in a temporary Git worktree.
It must exit 1 and produce a fresh native JUnit report containing an actual failing test case and no runner errors.
Passing tests, broken invocation, collection/import/setup errors, timeouts, and missing, stale or zero-test reports do not authorize a red proof.

The shared focused runner receives its report path through `AI_REVIEW_CI_JUNIT_REPORT`. For another runner, include its native report option in the command and use the matching `--junit-report PATH` (default `red-proof.xml`, relative to the isolated worktree).
The source checkout's prepared `.venv/bin/python` is exposed through `AI_REVIEW_CI_TEST_PYTHON`; test source comes from the staged snapshot.
Ignored environments are not copied or linked into that snapshot.

Vitest requires its native JSON report beside JUnit at `JUNIT_PATH.json`. The shared focused runner emits both automatically.
A direct Vitest invocation must also use `--reporter=json --outputFile.json=red-proof.xml.json` (adjust the path to match `--junit-report`). JUnit alone can describe a collection error as a synthetic failing testcase.
The validator requires actual native test records and rejects file errors or disagreement between those records and JUnit.
Both reports must be fresh and are retained with the complete command output.

A successful proof records the issue, command and result, then runs ordinary `git commit` with the installed hooks active.
Proof-time writes stay in the temporary worktree; unstaged source and the original index are preserved.
The complete log and JUnit report remain under `<git-common-dir>/ai-review-ci/red-commit/`. A failure of the commit gate still blocks the commit.
Land the green fix next.

The hook lists each file that it parsed and each file that it did not examine, such as Rust source.
A successful hook makes no claim about the full suite or type checking. A linter or a test of the change that does not run, or does not finish within its budget, is printed as `No result` and refuses the commit or push.
Complete suites and broad diagnostics remain in CI.

## Focused development tests

Prepare project dependencies once.
Run one literal file or exact test name with a 60-second default process budget:

```sh
ai-test-focus --runner pytest --file tests/test_parser.py --case test_invalid_header
ai-test-focus --runner bun --file tests/parser.test.ts --case 'rejects an invalid header'
```

Install the command once from the existing shared checkout with `uv tool install --editable /path/to/ai-review-ci`, or run the identical implementation with `python3 /path/to/ai-review-ci/scripts/test-focus.py`. The root `just test-file FILE [CASE]` recipe uses that implementation for this repository.
Consumer recipes should forward their file and optional exact case.

Bun, Mocha, Vitest and Playwright match a literal test title, with as many of its group titles before it as you give; pytest uses a literal node suffix.
Mocha accepts a prepared `--launcher`, `--require MODULE` and `--node-import MODULE` so existing project setup stays at its owner.
Vitest and Playwright run one worker; Playwright disables retries and retains browser traces.
All adapters use prepared dependencies, preserve the invoking package directory, and never install packages or build application artifacts.

A standalone Node assertion script uses `--runner node-script --file FILE`, with `--node-import tsx` when required by its project.
This reports the native process status and retained output; it has no case selector, framework count or JUnit proof.

Directories, invalid selectors and zero-test selections fail.
The runner preserves native failure statuses and the entire output, retains each test framework's native JUnit report, and takes a nonblocking repository lock.
A timeout kills its owned process group and returns 124. Logs include the exact command, working directory, budget, exit status and elapsed time.
Logs and reports are retained under `<git-common-dir>/ai-review-ci/test-focus/`. Native fixtures can write child-process logs and screenshots to the supplied `AI_REVIEW_CI_ARTIFACTS_DIR`; Playwright uses that directory for its traces.
Use `--junit-report PATH` for an explicit native report path and `--timeout SECONDS` for a justified longer budget.

Python defaults to the prepared `.venv/bin/python`, or `AI_REVIEW_CI_TEST_PYTHON` when red-commit supplies the source interpreter.
`--python PATH` explicitly selects another prepared interpreter.
The runner performs no dependency installation, synchronization or build.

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

- test-commit and test-push: the fast feedback loop, on the staged files and on the outgoing commits. Any reasonable check that fits the time budget and guides the work may run there (constitution R5).
  Both parse Python, Sage, JSON and TOML files, then run Ruff (undefined names, invalid calls, swallowed exceptions), the ast-grep house rules, and Biome's correctness rules for TypeScript and JavaScript. They report only the findings that the change introduces; older findings in a changed file do not block. Findings of the ast-grep house rules and broad exception handlers are printed as `advice` and do not block, because CI also reports them as debt.
  Both compile the changed Lean files with Lake, incrementally, and report Lean's errors and linter warnings, then the findings of Batteries' linters for finished declarations on the changed modules (see "Lean QC").
  test-push then runs, through the repository's `test-file` recipe, the fewest test cases that together can refute the change. CI runs the complete suite for every push, so a push check that also runs most of the suite tells the agent the same thing twice and makes the agent wait for it (see [feedback loops](https://github.com/dzackgarza/ai/blob/main/docs/feedback-loops.md)).
  - A case of a changed test file can refute the lines that it states anew, and the new lines of each definition of its file that it reaches. A line that a changed test file of the base already has only moved, and a line that several cases gain is run once.
  - A case in a test file that imports or names a changed source file, or that is named after it, can refute that file, and each name on its changed lines that the case reaches. The test file named after the source file comes first.
  - The recipe `test-file FILE CASE` receives the native name of the case. A whole file runs when its cases have no literal name in the source, when the new lines are in none of its named cases, or when the recipe takes no case.
  - Each related test file or number of cases that is not needed for this, and each test that is not started because the time ended, is printed as `Not run`. That line is no evidence: only CI has the result.

  - A test that passed is not run again while nothing that it reads has changed, so a push that is repeated after a rebase runs only the tests that the new base can affect. The gate keeps one empty file for each test that passed, named by the digest of its inputs, in `<git-common-dir>/ai-review-ci/passed`, and prints `Test passed earlier`. The inputs are all tracked files, or, where the repository has a recipe `test-inputs FILE`, the files that match the Git pathspecs that it prints (one on a line), with the test file and the justfile. Such a recipe may leave out only files that the test does not read; CI runs the test in any case. A result is kept only when the worktree equals the commit in these files before and after the test. A failed test or a test without a result is always run again.

  A push that changes only tests may contain a failing test, because it reproduces a defect. A timing record that a workflow checkpoint publishes with the tests (a `.jsonl` file below `records/timing/` at the root of the repository) reports runs and changes no behaviour, so such a push still changes only tests; any other file of that directory is a change like any other. The Lean rule of "Lean QC" reads "only tests" the same way.
  The recipe belongs to the repository, because only the repository knows the environment of its tests. A repository whose test-push calls a shared profile therefore has a `test-file` recipe that runs every kind of test file it tracks (`test_*.py`, `*_test.py`, `*.test.*`, `*.spec.*`), for example with the shared selector of "Focused development tests" and an interpreter that exists there. A recipe that refuses a tracked test file makes every push that touches the file fail. A recipe that exits 0 without running the tests lets a push pass that nobody tested. A test that does not run gives no evidence, so its exit status refuses the push: 5 when every test is deselected (name one that runs), 127 when the interpreter is missing (prepare it), 75 when another focused test runs (wait, then push again). A repository without a `test-file` recipe has no push tests, because constitution R2 requires only `test-commit`, `test-push` and `test-ci`; the gate prints `Not run` with the number of tests that it left out, and CI is their only run. A marker that keeps tests out of the default suite (`lean_boundary`, `sage_boundary`) says that they need a prepared tool, not that a change may go without them: the shared selector runs a file or case that is named to it also when the default pytest options deselect it, and a missing tool then fails the test by name.
  The budget is 60 seconds for the syntax checks, linters and Lean compilation of one gate, which run before the tests, 60 seconds for each test of a push, and no further test starts when the tests of the push have used 60 seconds (`AI_REVIEW_CI_LOCAL_BUDGET` sets another number of seconds for all three). A linter or test that does not finish is printed as `No result` and refuses the change: a hook never accepts code that it did not finish checking. The line ends with `(<elapsed> s of <limit> s)`, the time of the step that stopped from its own start and the budget; such a line is not evidence, and a task then names a focused command that gives a result. A test file that needs more than its budget is split.
  This repository's own test-commit also runs test-host-boundary when a staged file is one that the host-boundary tests guard (see AGENTS.md "Hook and CI boundaries").
  Changed .sage blobs are preparsed and syntax-compiled (never executed) using the installed Sage launcher: SAGE_BIN if set, otherwise sage on PATH. No Sage invocation is needed when no .sage blob changed.
  If the Sage launcher fails or the syntax helper does not complete, the gate fails with a runtime diagnostic, marks the Sage blobs unexamined, and asks the operator to repair the environment or wait for its rebuild and retry. A runtime failure is not a source syntax error.
  The shared recipes run no check of Rust source, and no type checker for any language.

- test-ci: run the complete project test suite and individual correctness and code-quality checks on CI; retain each result as a JSON record, individual log, and GitHub job summary.
  Recognized test failures and source-location diagnostics receive stable finding IDs in results.json; unrecognized tool output remains a check-level failure linked to its full log.
  A branch-scoped prior CI snapshot is cached to produce burndown.json with newly failing, persistent, resolved, and currently open check IDs.
  A missing baseline is explicitly reported as unavailable, not treated as zero failures.
  In development, correctness failures block publication.
  Quality-debt failures remain failures in the report without blocking publication.

- ambient: scheduled full-tree maintenance diagnostics, also recorded rather than block publication.

Bun complexity checks compare warnings in changed authored files against the common ancestor of HEAD and `DIFF_COVER_BASE`. For local runs without that input, the comparison ref is the locally known remote default (`origin/HEAD`), `origin/main`, or local `main`, in that order.
Set `DIFF_COVER_BASE` explicitly for other targets; an unresolvable comparison fails rather than silently passing.
The working tree, including non-ignored untracked source, is checked against that ancestor.
The ambient tier continues to report all complexity warnings throughout the tree.

During implementation, use narrowly targeted tests for the active capability.
Complete suites are CI work.
Refactoring, typing, optimization, deduplication and style cleanup are later roadmap phases, executed by fresh agents rather than interrupting implementation.

### Bun implementation details

The central Bun justfile owns tool configuration and exclusions from `qc-excludes.toml`. Configuration filename checks follow the tools' own discovery rules (Biome's `ConfigName::BIOME_JSON`, ESLint's `FLAT_CONFIG_FILENAMES`, Knip's configuration documentation and lint-staged's `CONFIG_FILE_NAMES`); Knip and lint-staged can also read package.json keys.
ESLint plugins are installed next to the central flat config because ESM imports resolve relative to that file, not NODE_PATH or global installs.
Other tools run ephemerally through Bun or uv.

Bun CI runs the suite once through the coverage recipe, including in composed language profiles.
A project with separate test scripts may select its full suite through `test:ci`; the script must produce the root `lcov.info`. A failing suite still delivers measured coverage to diff-cover and retains its own failure status.
Playwright projects prove coverage through the app-boot end-to-end run instead of unit lcov.
Source discovery distinguishes ripgrep's empty selection (exit 1) from actual errors.
The slop-scan recipe places the central configuration at the scan root and evaluates its JSON output, since the scan command itself has no fail-on flag; scanner errors remain visible.

### Pytest timing history

Keep timing history out of Git: timings are observations of executions, not source files.
Local runs accumulate independently in the caller's ignored `.ai-review-ci/python/pytest-history/` and `.ai-review-ci/sage/pytest-history/` directories; they remain there until removed locally.
CI distributes its own records as GitHub Actions artifacts, not as repository commits or branch caches.

This covers the Python and bun-python profiles, the Sage profile (including coverage and focused runs), the optional Python GitHub-boundary test step regardless of caller profile, and Sage acceptance shards.
Other profiles and tiers do not gain a pytest run merely by enabling history retention.

The reusable workflows `.github/workflows/_qc.yml` and `.github/workflows/_acceptance.yml` publish the JSONL records from the central pytest recipes after testing, including after test failures when the upload step can execute.
QC artifacts are named `RUN_ID-RUN_ATTEMPT-TIER-PROFILE-python-pytest-history` or `RUN_ID-RUN_ATTEMPT-TIER-PROFILE-sage-pytest-history`, with `-PART` after the profile in a split run. Acceptance shards publish `RUN_ID-RUN_ATTEMPT-sage-pytest-history-SHARD_NAME-SHARD_INDEX` independently of the JUnit summary artifacts.
The requested retention period is 90 days, subject to GitHub's repository and organization limits and earlier deletion.
No artifact is created if no history was produced.
Cancellation, runner failure or upload failure can prevent retention.

From a fresh checkout, find the consuming repository's workflow run for the revision of interest (for push runs, filter by the tested commit):

```bash
gh run list --repo OWNER/REPO --commit SHA
# Select RUN_ID and the exact history artifact name from the run's Artifacts.
history="$(mktemp -d)"
gh run download RUN_ID --repo OWNER/REPO --name ARTIFACT_NAME --dir "$history"
uv run "$HOME/ai-review-ci/tool-artifacts/scripts/pytest_history.py" "$history"
```

Download the other relevant artifacts into the same history directory to compare runs; the reader accepts optional test-node substrings after the directory argument.
The Actions run page identifies the run and attempt; for a pull request the actual checkout can be a merge commit rather than the PR head.
Check the full `commit` in each JSONL session record to identify the tested revision.
A dirty session records its base HEAD, not a unique identity for the modified tree; an unversioned session has no commit.
An interrupted session lacks a finish record.
Neither dirty runs nor unfinished tests establish a complete result for an exact revision.
Compare durations under comparable runner, dependency and test-selection conditions: the history itself does not establish environment equivalence.

This is a finite cross-checkout retention policy, not a permanent archive: local-only runs, runs before adoption, and expired or deleted CI artifacts cannot be retrieved through this mechanism.
Keep a downloaded copy outside Git if longer retention is needed.

### Infrastructure QC profile

The `qc-tooling` profile reuses the Python correctness, coverage, dependency and import checks for repositories whose product is QC infrastructure.
It omits the downstream product shape checks and product slop/style/duplication scanners: this repository owns the central configurations that consumers may not override.
That distinction does not exempt the infrastructure from its own tests or CI.

### Lean QC

For feedback on one working file, use `just -f ~/ai-review-ci/justfiles/lean.just -d . check-file path/to/Module.lean` in the consumer repository.
This public check runs Lean with the package options and prepared imports. It shows the native diagnostics and exit status.
A missing toolchain or dependency and an import that needs rebuilding stop the check. The workflow prepares those inputs separately.
A standalone source uses Lean directly. A `lakefile.lean` uses the installed Lake plugin to check its declarations without fetching its packages.
The file check does not score warnings or visit importers. The following private tiers run at their own boundaries.

| Recipe | What Lake compiles | What blocks |
| --- | --- | --- |
| `test-commit` | the staged Lean files and their direct importers that see the change | errors, `sorry`, deprecated names, linter warnings and findings of the declaration linters that the change introduces |
| `test-push` | the outgoing Lean files and all their importers that see the change | the same |
| `test-ci` | the default targets from the locked dependencies | a failed build or axiom audit; every linter warning, `sorry` and semgrep finding is recorded as debt |

An importing file sees the change when it lies in the Lake package of the module that it imports, or when the `lake-manifest.json` of its package takes that package by path; a package without a manifest that requires packages is unprepared and refused. A package that locks this repository by git compiles against a published revision, so its files are checked when they change themselves. Each importing file that is left out is named on a line that begins with `Not checked` and gives the reason, and importing files in a directory that the shared exclusions name are counted for each such directory; a Lake configuration file in such a directory changes nothing.
The local gates use Lake's own build, so a file whose inputs are unchanged is not compiled again. A change of the Lake configuration also builds the default targets.
When the Lean files of the working tree equal the candidate, the gate builds in the working tree, and the build serves the next edit. Otherwise it builds a snapshot of the candidate that starts from the working tree's build.
Lean's linters run during compilation; a project enables more of them in its Lake configuration (`weak.linter.*` options). A finding that the base already has is not reported. `linter.style.*` findings are printed as `advice` and do not block.
The linters of Batteries for finished declarations do not run during compilation. After the build, both tiers run `simpNF`, `simpComm`, `checkType`, `synTaut`, `unusedHavesSuffices`, `impossibleInstance` and `nonClassInstance` on the changed library modules that compiled, of a package whose `lake-manifest.json` names `batteries`, through `#lint- only … in <module>` in a temporary file, within the same budget. A finding is printed as `<path>:0: linter.declaration.<linter>: <declaration>: <message>` (the command gives no position) and blocks when the change introduces it. A repository that audits its whole library keeps that audit at its push: a `simp` lemma of one module can make a lemma of another module reducible, and only the library as a whole shows it. A linter skips a declaration with `@[nolint <linter>]`; adding that attribute to pass the gate silences QC, which constitution R3 forbids, and [#599](https://github.com/dzackgarza/ai-review-ci/issues/599) adds its report.
The dependencies must be prepared: every Git package at its locked revision and Mathlib with its compiled files. If they are not, or `lake` is missing, the gate stops with `check unavailable` and names the command that prepares them, `just -f ~/ai-review-ci/justfiles/lean.just -d . _lean-build`. The gate itself never downloads or compiles a dependency.
A push that changes only tests may contain a Lean failure, because it reproduces a defect. Compilation that exceeds the budget, or that waits for another heavy gate for the whole budget, is `No result`, and the Lean step refuses the change; the messages printed before the limit still count. So is a budget that ends before the declaration linters finish. Each such line ends with `(<elapsed> s of <limit> s)`, counted from the start of the Lean step. A build of a snapshot (the Lean files of the worktree differ from the candidate) keeps nothing, so a retry from such a checkout needs a larger `AI_REVIEW_CI_LOCAL_BUDGET` or the other edits set aside.

`test-commit` keeps the budget of 60 seconds. The Lean `test-push` uses 80 seconds when `AI_REVIEW_CI_LOCAL_BUDGET` is unset, and that budget also bounds each test file of the push. `just measure-lean-tiers DIR` times both tiers of this checkout on a copy of a prepared project, appends each run to `records/tier-timing.tsv`, and derives the push budget as `min(600, max(60, 10 * ceil(2 * median / 10)))` of the push median. A project whose three runs do not fit one command is measured in pieces, `just measure-lean-tiers DIR --runs 1 --first-run N` for `N` from 1 to 3, and its budget is the rule applied to the median of its push rows at the last recorded revision. The 80 seconds come from `lean-cas-dsl-leaf-contracts` at 022ba4d: with the declaration linters its medians are 30.4 s for the commit and 38.5 s for the push, of which the linters take 2 to 4 s on the one changed module. The Mathlib fixture `tests/fixtures/mathlib-project` gives 60: with the declaration linters its medians are 3.4 s for the commit and 3.2 s for the push, of which the linters take 1.4 s on the one changed module.
`specs/000-feedback-loop/spec.md` specifies the feedback loop and its timing (constitution E2); `specs/005-lean-tiers-and-suite-guard/spec.md` specifies the Lean push budget, the form of the Lean `No result` lines and `records/tier-timing.tsv`.

Lean CI builds the target, runs Lean's linters and the lint driver that the project configures, and runs the shared no-sorry, semgrep and target-supplied kernel-axiom audit.
The target provides `_lean-axiom-audit` for its root modules and rejects declarations outside the standard kernel axiom budget.
Sanctioned `*.conjecture*` sources are excluded from the no-sorry scan and must never be imported or compiled into the library.
Mathlib's cache is fetched before the build and retained by its cache tool by file hash.

`lean-no-sorry` and the composed `lean-qc` require ripgrep (`rg`) on `PATH`. The reusable `_qc.yml` workflow installs ripgrep; callers outside that workflow must provide it themselves.
The shared `lean-no-sorry` recipe checks this dependency before discovery, including when invoked through `lean-qc`. Missing ripgrep and discovery errors are operational failures, not clean scans.
Keep this check at the scanner entry point, rather than adding a global installation requirement to local syntax-only gates that do not run the scanner.

### Sealed test suites

A repository whose test suite is sealed has a seal with one `sha256sum` line for each test file, a table of expected results and a list of passing tests. It adds the caller `.github/workflows/suite-guard.yml`:

```yaml
name: Suite guard
on:
  push: {}
permissions:
  contents: read
jobs:
  suite-guard:
    uses: dzackgarza/ai-review-ci/.github/workflows/suite-guard.yml@<commit>
    with:
      sealed: tests/sealed.sha256
      expected: tests/expected.tsv
      green: tests/green.txt
      infra_ref: <commit>
```

`<commit>` is a full commit of `main` of this repository, the same in `uses:` and in `infra_ref`: the first selects the workflow and the second the revision of `scripts/append_only.py` that it runs. The three paths are those of the caller. The caller is a file of its own and not a job of the development workflow, because the doctor expects one revision for all uses of this repository in that file.

At each push the workflow runs `scripts/append_only.py` against the state before the push and against the latest tag `suite-*`, and the role check `check_role_diff.py` of `dzackgarza/ai` on the pushed commits. It fails when a sealed file is changed or missing, when a line of the seal, an expected row or a passing row is changed or removed, or when a commit changes a path outside its role; each message names the file or the row. The first push of a new branch has no state before it and is compared with the latest suite tag only; a repository without a suite tag is compared with the state before the push only. The local hooks can be skipped with `--no-verify`; this check runs from here, so no commit of the guarded repository changes it.

### Hourly watch of the guards

The workflow `watch.yml` runs `scripts/watch.py all` at minute 17 of every hour. It reads the four repositories `cas-dsl`, `lean-categories`, `lean-cas-dsl-leaf-contracts` and `lean-cas-dsl-leaves` from here, so no commit in them can switch it off, and compares them with the files in `pins/`:

| Pin | Holds | Check |
| --- | --- | --- |
| `pins/workflows.tsv` | repository, path and SHA-256 of each workflow file and of each other pinned file at `main`; no header line | `callers` |
| `pins/rulesets.json` | the output of `protect.py export` of `dzackgarza/ai`: name, target, enforcement, conditions and rules of each ruleset | `rulesets` |
| `pins/suites.tsv` | tag, commit and tree of `tests/` of each tag `suite-*` of cas-dsl | `suites` |
| `pins/history.tsv` | repository and the commit after which the role check begins; no header line | `history` |

`history` runs `check_role_diff.py` of `dzackgarza/ai` on the commits since the pin and `scripts/append_only.py` from each suite tag to `main`. A finding is a line such as `workflow missing: cas-dsl/.github/workflows/suite-guard.yml`; it fails the run and opens one issue with the label `suite-guard`, whose title is the finding. While that issue is open, later runs open no second one. `just _watch-dry-run` prints the findings without opening an issue.

A pin changes by a commit in this repository that names the task that changed the guarded object, for example the task that edited a workflow file or applied a ruleset; the commit replaces the row or the ruleset with the new state. A change that no task explains is the finding, and its pin stays. The one pin that the watch writes itself is the row of a suite tag that it sees for the first time: when the tag is on `main`, holds every line of the tag before it in version order and loses none to the tag after it, the run commits the row with the message `Pin <tag> [skip ci]`.

## Canonical operations

### Agent temporary files on Linux

Inside a wrapped Codex or Claude session, use `just -g clean-agent-temps`
to preview disposable scratch and `just -g clean-agent-temps delete`
to unlink it permanently. The central recipe is also available from a checkout.

```sh
just -f ~/ai-review-ci/justfiles/shared.just -d . clean-agent-temps
just -f ~/ai-review-ci/justfiles/shared.just -d . clean-agent-temps delete
```

The global post-commit hook invokes the delete mode after successful commits
in wrapped sessions. Checkout and merge events leave scratch untouched.

Each launch has its own tmpfs. The launcher sets `TMPDIR` to
`/tmp/agent-scratch` and marks its device and inode on that private mount.
Cleanup skips sessions without a matching private directory. It checks file
ownership and takes a Linux write lease before deleting a closed file. Open
or mapped files, links, sockets, lock files, Git trees and nested mounts stay
in place. Use a project directory for anything you intend to keep across commits.

### Labels and tripwires

Install or update the label taxonomy:

```bash
ai-review-ci install-labels --repo owner/repo
```

Inspect deterministic policy tripwires:

```bash
ai-review-ci tripwire-index
ai-review-ci check-tripwire-index
```

## Shared OpenCode `itree` worker workflow

Governed repositories can call `.github/workflows/_opencode.yml` on a schedule or through `workflow_dispatch`. Each run gives the next ready `itree` work-unit issue to OpenCode's built-in goal mode:

```yaml
name: Issue worker
on:
  schedule:
    - cron: '0 */6 * * *'
  workflow_dispatch: {}
jobs:
  work:
    uses: dzackgarza/ai-review-ci/.github/workflows/_opencode.yml@main
    permissions:
      contents: write
      issues: write
      actions: write
    with:
      profile: python
```

The caller grants these permissions. The `work` job, which runs the agent, keeps only `contents: write` and `issues: read`, so the agent cannot write issues. The `handoff` job keeps only `issues: write` and `actions: write`.

| Permission | Use |
| --- | --- |
| `contents: write` | the agent pushes the issue branch and lands it on `main`; the worker pushes a handoff branch |
| `issues: write` | the `handoff` job sets the body of a landed issue and closes it, or comments on a handed-off issue |
| `actions: write` | the handoff dispatches the next run, so the caller needs `workflow_dispatch` |

`main` must accept pushes from the workflow's `GITHUB_TOKEN`. A branch protection rule or ruleset that requires pull requests on `main` stops the agent from landing the work.

The worker, `worker/itree-worker.ts`, does these steps:

1. It runs `itree next --json <owner/repo>`. If no work unit is ready, it exits `0`.
2. It writes the `itree work` package (issue body, comments and ancestor context) to the artifact directory.
3. It records the tip of `origin/main` and checks out the branch `itree/<number>`. If that branch is on origin, the agent continues from the earlier work.
4. It starts a private `opencode serve` and sets a `/goal`. The agent squashes its verified work into one commit on top of `origin/main`, holding only the change the issue asks for (no `.pr/` bodies, retry logs or run records, and nothing `main` already has), and pushes it with `git push origin HEAD:main`; it opens no pull request. Before the push it writes the new issue body, the current body followed by an acceptance checklist with each item ticked and its evidence, to `issue-body.md` in the artifact directory. The goal is met when that checklist is ticked and `origin/main` contains `HEAD` and a commit since the recorded tip whose message contains `Closes #<number>`.
5. It follows the goal state through the OpenCode API (`rpc.opencode.goal.changed`). The run succeeds when the goal is `complete` and the work has landed on `main`. The worker then exits `0` with the issue as the job output `landed_issue`, and the `handoff` job sets the issue body from `issue-body.md` and closes the issue as completed, because GitHub does not close issues from closing keywords in commits that the workflow token pushes. A missing `issue-body.md` fails the `handoff` job and leaves the issue open.

A stop is a paused goal (for example, a provider failure or three stalled rounds), or a complete goal whose work has not landed on `main`. The worker retries a stopped goal in the same session up to 4 times, with a delay of 60 s, 120 s, 240 s, then 480 s. A stop after the last retry wedges the goal. The worker salvages a wedged goal with a new session and a new goal, which continues from the working tree, up to 3 times in one run. After the fourth wedged goal, or after 330 minutes, the run hands off:

1. The worker commits all changes as a WIP commit, pushes `itree/<number>`, and exits `0` with the issue, branch and reason as job outputs.
2. The `handoff` job comments on the issue with the branch name and the stop reason.
3. The `handoff` job starts a new run of the caller workflow, which continues from the branch with fresh bounds.

`model: auto` takes the first enabled, non-deprecated free `opencode` model from the server's model catalog. An explicit `provider/model` must be in that catalog. The optional secret `opencode_api_key` becomes `OPENCODE_API_KEY`. The uploaded artifact holds `selected-issue.json`, `work-package.md`, `objective.md`, the redacted `events.ndjson`, `summary.md` and, for a landed issue, `issue-body.md`. CI installs the pinned OpenCode 2 release through `just -f ci/runner.just setup-opencode`.

## Repository layout

```text
.github/workflows/_qc.yml       reusable QC workflow
.github/workflows/_opencode.yml reusable OpenCode itree worker workflow
ci/runner.just                  workflow-side deterministic commands
justfiles/                      central profile recipes
src/ai_review_ci/               installer, doctor, gates, labels, and tripwires
src/ai_review_ci/scaffolds/     root justfiles installed into consumers
tool-configs/                   central deterministic tool configuration
tool-artifacts/                 scripts and rules used by QC recipes
worker/                         OpenCode goal-mode itree worker (Bun)
```

The policy index lives in [`automated-reviews`](https://github.com/dzackgarza/automated-reviews).

## Development

Create focused commits.
The Git hooks run the applicable QC tier.
Use targeted tests only during iteration.

The central recipes must inspect the caller repository passed with `-d .`. Tests for a recipe must use a real temporary caller repository.

## Haskell QC profile (Stack)

The `haskell` profile uses `stack.yaml` as its project marker and delegates to `justfiles/haskell.just`. Commit and push tiers reuse the central staged/outgoing checks. CI executes `stack test`, `stack build --test --no-run-tests --ghc-options=-Wall -Werror`, HLint and Ormolu (and shared checks). The language server is editor infrastructure, not a CI check; `ghcid` provides optional continuous diagnostics, and tags are secondary to HLS semantic navigation. The profile requires a working Stack/GHC installation; it never installs dependencies inside a focused test.

### Haskell testing conventions

The Haskell profile's sample `package.yaml` uses Tasty as its single runner, with HUnit, Hedgehog, QuickCheck, golden-file and bounded exhaustive testing providers. The scaffold is a *template*, not a claim that all dependencies are already installed. Projects own their tests, generators and properties; global QC owns the standard test interface. Optional concurrency/state-machine testing (Déjà Fu, Hedgehog state machines) belongs in project test dependencies when applicable.

The scaffolded public `test-file FILE [CASE]` calls `ai-haskell-focus`: it selects a source module in `test/` or `tests/`, discovers Tasty's `--list-tests`, rejects missing/duplicate cases and runs only exact matching names under a 60-second deadline with a per-checkout lock. Each module exports a Tasty group named exactly like its source stem, e.g. `test/PlanSpec.hs` exports `testGroup "PlanSpec"`. This naming convention is part of the focus contract; a test tree not following it is rejected rather than silently running zero tests. CI runs the complete Stack suite and separately checks GHC warnings, HLint and Ormolu.

HLS, `ghcid`, HLint, Ormolu, GHC, Stack, and universal-ctags are mandatory development tools for every governed Haskell repository. The global `_haskell-toolchain` CI correctness check rejects any missing or nonfunctional tool; `prepare` is a private environment preparation recipe and never runs during focused feedback. HLS provides semantic navigation; ctags supplies a uniform tags index. The toolchain check currently validates executable health, not an end-to-end HLS editor session.

### Mandatory Haskell toolchain

All governed Haskell projects must use a pinned Stack resolver. Central `just -f ~/ai-review-ci/justfiles/haskell.just -d . prepare` provisions GHC 9.6.7, HLS, Stack, HLint, Ormolu and ghcid through GHCup/Stack and verifies universal-ctags is installed; it fails if any required tool remains unavailable. Central CI includes `_haskell-toolchain` as a correctness gate, in addition to compilation, tests, HLint and Ormolu. Tool installation is forbidden inside `test-file` or hook checks. Exact versions of auxiliary executables are reported, but not yet locked in a single machine-readable version manifest.

The Haskell `test-commit` and `test-push` recipes first invoke `_haskell-toolchain` in the caller repository, failing immediately if any mandatory tool is missing or broken. Only on success do they delegate to the existing shared staged/outgoing QC. No new hooks or admission service are introduced.
