# Implementation Plan: Measured Lean tiers and a guard for sealed test suites

**Spec**: [spec.md](spec.md) | **Records**: [records/v1.1.md](records/v1.1.md), [records/v1.2.md](records/v1.2.md), [records/v1.13.md](records/v1.13.md), [records/v1.16.md](records/v1.16.md)

## Summary

Seven pushes. `v1.1a` measures the Lean tiers and sets the push budget. `v1.1b` adds the append-only check, the reusable workflow and the hourly watch. `v1.2a` limits the Lean tiers to the importing files that see a change. The push of `lean-categories` 010 T042 waits for it, so it is done directly after `v1.1a`. `v1.2b` follows it and adds the declaration linters to both tiers. `v1.2c` writes the first pins, after cas-dsl has its workflow files. `v1.13` and `v1.16` pin the programs with which cas-dsl judges its own work, each after the last task that changes them.

## Technical context

- Python 3.14 with the standard library; pytest through `just test-file FILE`.
- Lean and Lake only for the measurement, on a host with a prepared Mathlib checkout. Tests that need Lean carry the marker `lean_boundary`.
- Recipes, hooks and checks take no Spec Kit run. The integration role commits each task directly.

## Constitution check

The checks are central and the consumers stay thin (R2). No consumer can silence a finding (R3): the guard reads its script from this repository and its pins from here. The commit budget is unchanged (R5). Each check is proved on temporary repositories (R6). The hash format is that of `sha256sum`, and the comparison uses `git show` and `git ls-tree` (R9).

## Design

### Importing files (T010)

`examine()` in `src/ai_review_ci/local_lean.py` follows the import lines from the changed modules through all tracked Lean files and groups the files by the nearest Lake configuration. A nested package that imports the library therefore becomes a part of the check. The `lake-manifest.json` of such a package says where it takes the library from: an entry of `type` `path` is the candidate itself, an entry of `type` `git` is a locked published revision. Only in the first case does a compilation of the importing file test the change. A package without a manifest whose Lake file requires packages is not prepared, and the tier refuses with the preparation command; one without a manifest and without a `require` cannot see the library and is left out. The other files are left out and named on a `Not checked` line. The nested package is checked when its own files change.

The same task corrects two effects of nested packages: a configuration file in an excluded directory no longer adds a package or ends the comparison with the base, and the files outside a library are found with one Lake call for each unknown name and not with one for each file.

### Timing (T003)

`scripts/measure_lean_tiers.py DIR` copies the project without `.lake/packages`, links the packages directory, and commits the copy as the base in a scratch repository with a local bare `origin`. For each run it appends a new `public` theorem to the leaf file. An exported declaration changes what importers see, so Lake builds the importers again, as for an ordinary change of a statement; a private theorem or a changed proof in a file with `module` would rebuild only the leaf. It then times, with `just -f <this checkout>/justfiles/lean.just -d <copy>`, the candidate's own `just test-commit` with the change staged. For the push tier it commits the change and times `just test-push` with the largest budget, 600 seconds, so that the work is measured and not the present limit. The original directory is only read.

The budget is a constant in `justfiles/lean.just`, set by the same task from the recorded medians. The recipe exports `AI_REVIEW_CI_LOCAL_BUDGET` for the push tier when the caller has not set it. `src/ai_review_ci/local_feedback.py` reads that variable already.

A `No result` line from an ended budget ends with `(<elapsed> s of <limit> s)`. `<elapsed>` is the time of the step that stopped, counted from that step's own start (`run()` in `local_feedback.py`, the Lean step's `started` in `local_lean.py`); `<limit>` is the budget in seconds. The checks of one tier share one deadline, so a step that starts after earlier checks shows how much of the limit they used.

### Declaration linters (T009)

After a finished build, `local_lean.py` writes a temporary Lean file that imports the changed modules and calls `#lint- only … in <module>` for each. The command takes every declaration of the environment whose module name begins with the given name, so no other declaration is examined. The findings go through the same comparison with the base as those of the compiler.

### Append-only check (T004)

`scripts/append_only.py BASE HEAD --sealed PATH --expected PATH --green PATH` reads the three files at both revisions with `git show`. The key of a seal line is its path, a missing path and a changed hash are different messages. The key of an expected row and of a passing row is the whole line, because one file can have several rows with the same outcome under different manifests.

The reusable workflow has the inputs `sealed`, `expected`, `green` and `infra_ref`, checks out the caller with full history and tags, this repository at `infra_ref` and `dzackgarza/ai` at `main`. The caller is a workflow file of its own, `.github/workflows/suite-guard.yml`. It is not a job of the caller's `ci.yml`: the doctor expects one common revision for all uses of this repository in that file, and the guard is pinned to a commit while the quality-control job follows `main`.

### Watch (T005)

`scripts/watch.py` has the subcommands `callers`, `rulesets`, `suites`, `history` and `all`. It clones the four public repositories, and `callers` from v1.13 on also `ai`, or reads local checkouts given with `--checkout NAME=DIR`.

| File in `pins/` | Columns or content |
| --- | --- |
| `workflows.tsv` | `repository`, `path`, `sha256` |
| `rulesets.json` | the output of `protect.py export` of the `ai` repository |
| `suites.tsv` | `tag`, `commit`, `tree` (the tree of `tests/`) |
| `history.tsv` | `repository`, `start`: the commit after which the role check begins |

The job has the permissions `contents: write` (the pin of a new suite tag) and `issues: write`, both for this repository only.

## Order

T003, T011, T010, T009, T004, T005, T006, T007, T008; the prerequisites of each task are in `tasks.md`.
