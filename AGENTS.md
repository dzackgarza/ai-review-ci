> **Planning migration — Spec Kit and itree**
>
> Select the work-unit issue with itree. Use Spec Kit to plan and execute the work.
> The issue body and comments hold the current plan, tasks, progress and evidence.
> Earlier instructions that assign this work to vault cards or a separate task list
> identify records to migrate. Match each obligation to its owning issue. Preserve
> task IDs, order, prerequisites, acceptance criteria and evidence. Verify the transfer
> on the issue before retiring the old tracker. An open obligation stays open.
>
> The Spec Kit constitution is `.specify/memory/constitution.md`; it makes the
> rules in this file, CONTRIBUTING.md and README.md binding. `specs/000-feedback-loop`
> specifies this repository's own feedback loop and `specs/002-qc-contract` the
> contract governed repositories rely on.

# Agent Rules

## Development is the default phase

Produce the intended executable capability and its acceptance behavior first.
Do not open PRs, write policy prohibitions, profile, optimize, reorganize,
deduplicate, reduce LOC, refactor styles, or fix unrelated type errors as an
alternative to completing the active implementation. A CI finding is evidence
for a later maintenance phase, not a command to interrupt the current one.

Local commit and push hooks are the fast feedback loop. They run any reasonable
check that fits their time budget and guides the work (constitution R5). Push hooks read the outgoing committed trees, rather than an empty post-commit index. Run
focused tests for the behavior being implemented as needed. Checks that do not
fit the budget or do not guide the work run on GitHub CI and are retained in
independently inspectable logs.

## QC Delegation

Shared diagnostic implementations remain centralized; consumers delegate
their local checks and CI diagnostics here. Local and CI intentionally
have different enforcement standards.

- The gates cover reusable code that someone must maintain. One-off computations (computation reports, exploratory scripts, notebooks) are out of scope and are excluded in `tool-configs/qc-excludes.toml`. When a consumer gets findings in a directory of one-off computations, add the directory to that file. Do not fix the code.

- Treat `~/ai-review-ci` as the authoritative QC implementation.
  Downstream repositories carry only thin `test-commit`, `test-push`, and `test-ci` gate recipes that delegate to this repo.

- Every command that loads a central justfile from another repository must preserve the caller repository with `-d .`:

  ```justfile
  test-commit:
      @just -f ~/ai-review-ci/justfiles/python.just -d . test-commit

  test-push:
      @just -f ~/ai-review-ci/justfiles/python.just -d . test-push

  test-ci:
      @just -f ~/ai-review-ci/justfiles/python.just -d . test-ci
  ```

- Apply the same caller-root rule to nested central calls.
  Language justfiles calling `shared.just`, and Sage calling Python QC, must include `-d .` on every nested `just -f` invocation.

- Do not patch a downstream repository first when a shared QC command runs in the wrong directory.
  Fix the central scaffold or central language justfile in this repository, then reinstall or recopy downstream only if the downstream file itself is stale.

- Treat gate recipe changes as an atomic central-and-downstream migration.
  Updating the central justfiles, scaffolds, doctor, or global hooks is incomplete until every governed downstream default branch provides the same private gates.
  `install-qc-scaffold` intentionally refuses to overwrite repo-owned justfiles, so a scaffold edit updates new installations only; explicitly roll the thin delegation block out to existing downstream repositories before a global hook begins calling the new recipe names.

- Prove caller-root fixes with a red test before editing the scaffold or justfile.
  Use a real temporary target repository whose target-specific preflight failure differs from the failure produced in `~/ai-review-ci/justfiles`.

## Testing Central QC Changes

- Do not run central QC recipes against `~/ai-review-ci` as proof of behavior.
  This repository owns the checkers, rules, and justfiles; self-scanning the checker implementation is not the boundary those recipes are meant to prove.

- Proper proof for central QC behavior uses repo-owned canonical fixtures.
  Add or update "bad" target-code fixtures that intentionally violate the policy under test, then run the relevant justfile recipes against those fixture repositories or fixture worktrees.

- The fixture suite must prove the downstream caller contract: the recipe receives a caller repository with `-d .`, scans that caller's target files, reports the expected finding, and does not diagnose `~/ai-review-ci` implementation files as the subject under review.

- Treat self-QC findings as invalid proof until the target boundary is established.
  For example, a rule that bans `try` statements may itself contain code or text about `try`; diagnosing that self-reference starts a false triage loop, not a real product failure.

## False-Positive Triage: Whitelist vs Boundary Typing

Static dead-code detection (vulture) is resolution-free token matching: a name is "used" iff the token appears in a use position in the scanned corpus.
It has no scopes, types, or inheritance, so it cannot see framework dispatch — and the shared whitelist is its designed input channel for exactly those facts, the same way type stubs are the type checker's channel.
That analogy is the triage rule: classify every claimed false positive by *whose fact* it is before touching any suppression surface.

1. **First prove it is not a true positive.** A finding on an accepted-but-ignored parameter, an orphaned helper, or a dead branch is the gate working.
   Fix the downstream code; never suppress.
   (Precedent: `research#48`, the sole true positive among 23 findings.)

2. **External-framework dispatch facts → shared whitelist or class rule, here.** If an external framework calls the name by protocol or reflection (Sage coercion hooks `_neg_`/`_add_`, category machinery `ElementMethods`/`super_categories`, pydantic validators, pytest hooks), no downstream convention can ever make the use visible — the caller is outside any scannable corpus.
   These are version-stable, write-once facts.
   Prefer class mechanisms over name enumeration: `ignore_decorators` for decorator-marked declarations, `exclude` patterns for whole-file non-runtime fixtures (`*_typecheck.py`), name entries in `tool-artifacts/vulture_whitelist.py` only when no class mechanism exists.
   Requests arrive as issues on this repo with dispatch evidence; the fix is an owner commit here.

3. **Downstream type facts → fix the boundary, not the whitelist.** If the finding exists because the downstream repo patched types at the use site — a `TYPE_CHECKING`-only method declaration compensating for a loose stub, a declared contract living outside the repo's declared-interface convention, stub parameter names — the correct fix is downstream: extend the repo's stub subtree so the base class declares the member (an override of an upstream-declared name needs no suppression under any resolution-aware tool, and the use-site patch that vulture trips on disappears), and keep declared contracts in the repo's single declaration convention (`@abstract_method` / stub files).
   Whitelist entries for such findings are provisional debt: admissible only to unblock, recorded with the downstream fix that retires them, and removed once it lands.

4. **Never create per-repo suppression surfaces.** A repo-writable whitelist, ignore file, or override hook is self-service validator silence: the gated agent appends its own finding and pushes.
   All suppression stays in this repo, owner-gated.
   `ai-review-ci doctor` reports tracked live suppression files it names (`QC_SUPPRESSION_FILES` in `src/ai_review_ci/doctor.py`) as `qc_suppression` errors.
   Frozen original source records under the root `archives/provenance/` directory are historical evidence, not live suppression configuration; the shared QC scan already excludes `archives`. Other paths, including ordinary excluded scan directories, remain subject to the suppression check.
   The boundary-crossing friction is the control.

The one-line test: *if the fact is about an external framework's dispatch, declare it here once; if the fact is about the downstream repo's own types, the repo fixes its types.*

## First-Party Dependencies Are Not Defects

Every component of this system is bespoke, single-user and pre-launch, and internal
dependencies are routed through GitHub rather than a package index by design. A requirement
spelled `name @ git+https://github.com/dzackgarza/...`, or a plugin absent from PyPI, is the
house pattern working as intended — not an unreleased dependency to be removed, pinned to a
registry, or vendored.

Generic open-source packaging hygiene does not transfer here. "This package is not
published", "this depends on an unreleased plugin", and "a shared config references a
first-party tool" are observations about a deliberate architecture, not findings. Before
writing any of them up, establish that something actually broke.

Do not open an issue that names no observed failure. An issue against QC configuration
needs the command, the output, and the downstream symptom. Reading a config line and
inferring a problem from where the package lives is not a finding, and it costs an owner
the triage that discovers there was never anything to fix.

Establish that the surface is live before proposing changes to it. A config file with no
reference anywhere in this repository injects nothing into any downstream, whatever it
contains.

Precedent: `#406` proposed removing a first-party Sage mypy plugin from
`tool-configs/mypy-sage.ini` as an "unreleased" dependency. It recorded no error, no
reproducer and no downstream symptom; the plugin is a first-party tool correctly sourced
from git; and `mypy-sage.ini` turned out to be referenced by nothing, so the injection it
described could not occur. Closed invalid after twelve days open. The live defect on that
same path, found by running the gate and reading its output, is `#409`.

## Semgrep Findings

- Separate Semgrep rule provenance from finding ownership.
  Paths under `~/ai-review-ci/tool-configs/` identify the rule config; the finding target path identifies the code being checked.

- Do not conclude that QC scanned its own files because output mentions `tool-configs/semgrep.yml`. Confirm the process cwd, the target paths, and the target count before diagnosing wrong-repo scanning.

- A downstream report that “Semgrep found issues about CI files” is a cwd/provenance triage problem until target paths prove otherwise.
  Reproduce the run from the target repository and inspect the exact reported paths before editing rules or suppressions.

## Hook and CI boundaries

- test-commit reads the staged files and test-push the outgoing commits. A check belongs there when it
  fits the time budget and tells the agent if the code is correct, or maintainable and free of slop
  (constitution R5). Full mypy on each commit does not: it steers the work toward the type checker.
- This repository's own test-commit also runs `test-host-boundary` (pytest `-m host_boundary`)
  when a staged file is `scripts/sage-docker`, `scripts/sage-cloud.py`,
  `scripts/check_open_run.py`, `repo-hooks/pre-commit` or a test file with that marker. Those tests need this host's
  Sage container (`sudo -n /usr/bin/nerdctl --namespace sage`), JupyterLab, rclone, `~/gitclones` checkouts, `~/ai` and the
  `specify` CLI, which CI runners do not have, so the default pytest options deselect them.
- The pre-commit hook first requires an open Spec Kit workflow run in the working tree, in every
  repository. A commit with `SPECKIT_TRIVIAL=1` in its environment declares a trivial task and
  passes with no run. `scripts/check_open_run.py` owns the check and
  `specs/001-commit-run-gate/spec.md` gives its requirements.
- Every push first removes stale scratch, cache and build output that Git ignores in the
  caller repository, before any exemption or gate. `src/ai_review_ci/repo_sweep.py` owns the rule
  and the directory list; `repo-hooks/pre-push` runs it through `scripts/repo-sweep.py`, so forks,
  documentation-only pushes and repositories with no recipes get it too.
- A commit or push that changes only Markdown documents runs no check and needs no open run.
  `scripts/check_docs_only.py` decides it from the staged paths or the outgoing commits; a
  commit or push made by a workflow still passes the workflow guard.
- A successful hook run also prints the hook's agent directive: pre-commit prints
  `hooks/pre-commit.md` and pre-push prints `hooks/pre-push.md` from the ai vault
  repository (`~/ai`). The directives are version-controlled there; the hooks only
  print them. A missing document is reported loudly but does not change the gate's
  verdict. The directives follow the active task phase and final acceptance;
  they do not require repeating complete reviews after every routine push.
  Hooks do not run those reviews locally.
- Every hook run, in every repository including exempt ones, prints how long its
  checks took for that one commit or push and appends the measured duration and
  exit code to `<git-common-dir>/ai-review-ci/timing/hooks.jsonl`.
  `repo-hooks/hook-timing.sh` and `scripts/hook-timing.py` own this. A failure to
  record fails the hook.
- test-ci runs independent checks and full suites. Development CI enforces
  correctness failures and retains quality-debt findings in structured diagnostic
  artifacts; ambient reports scheduled debt checks.
- CI diagnostic output is evidence, not a workstream instruction. Failure
  emitters must not order implementation agents to pivot into remediation,
  spawn subagents, dump raw logs to users, or seek policy exceptions.
- Do not remediate unrelated CI debt during a feature implementation. A
  distinct cleanup/refactoring phase with a fresh agent owns it.

<!-- agent-memory:start -->
# Agent memory

This repository uses the central agent memory vault at `/home/dzack/.agent-memory-vault`.

Project memory key: `projects/github.com__dzackgarza__ai-review-ci/index`.

Repository `.agents` and `.hermes` paths are symlinks to the same vault-owned project directory.

Before changing architecture, search both project and global memory:

```bash
agent-memory search --scope both "<task or subsystem>"
```

Record durable repo-specific lessons with:

```bash
agent-memory add --scope project --type decision --title <title> --content <content>
agent-memory add --scope project --type trap --title <title> --content <content>
agent-memory add --scope project --type advice --title <title> --content <content>
agent-memory add --scope project --type context --title <title> --content <content>
agent-memory add --scope project --type reference --title <title> --content <content>
```

Use Spec Kit to plan each itree work unit. Its GitHub issue owns the current plan, tasks and progress.

Use `agent-memory retrieve <key>`, `agent-memory update <key>`, and `agent-memory delete <key>` for memory CRUD.

The vault should be committed at all times.
Treat staged or unstaged vault changes as an ephemeral error state.
Before normal memory work resumes, load the bundled vault-maintenance skill with `agent-memory maintain skill vault-maintenance` and follow its referenced check, repair, and commit workflows.

Move reusable lessons during maintenance with:

```bash
agent-memory maintain move <key> --to global/advice
```
<!-- agent-memory:end -->
