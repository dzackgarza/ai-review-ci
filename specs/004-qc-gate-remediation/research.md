# Research: QC gate remediation

**Feature**: `specs/004-qc-gate-remediation`
**Starting revision**: `e300d0cb89ec7cae0efc011b1418cc5d6ab9dd99`

## Decisions

### D1 - Generated artifact retention (#570)

- **Decision**: Add one central cleanup entry point in the shared push
  implementation (`local_check` scope push) used by both the central
  `_local-check` recipe and the direct `ai-review-ci local-check --scope push`
  entry point, only after a successful syntax check in the caller root. Require
  the caller repository's origin identity to match an observed registered
  repository; an unregistered/foreign repository does nothing. Scope it to the
  observed generated roots for Zettlr-Pandoc releases, visual-tikz-editor test
  results, math-flashcards desktop test artifacts and inactive math-flashcards
  installed releases, with a seven-day age bound and protection for
  active/running/recent/tracked/unignored items and symlink escapes. The exact
  registered origins and roots are `dzackgarza/zettlr-pandoc` (`release/`),
  `dzackgarza/visual-tikz-editor` (`test-results/`),
  `dzackgarza/math-flashcards` (`desktop/test-artifacts/`), and XDG installed
  releases `$XDG_DATA_HOME/math-flashcards/releases/release-*` with active
  pointer `$XDG_DATA_HOME/math-flashcards/active`. Git tracked/ignored
  classification applies to repo-relative candidates only; XDG installed
  releases outside Git use recognized release shape (`bin/desktop`, `launch`,
  `dispatch`, `environment/`, `lib/`), valid active pointer resolving within
  `releases/`, no live process references and age older than seven days.
- **Rationale**: Git's `clean` documentation separates ignored paths from other
  untracked material, but blanket `git clean -fdX` also deletes caches and user
  data. `src/ai_review_ci/rust_sweep.py` already demonstrates the central owner
  and seven-day grace pattern at `DEFAULT_MAX_AGE_DAYS = 7`. The math-flashcards
  desktop README documents the active pointer and atomic replacement pattern;
  its installer creates `releases/release-*` and sets `active` as a relative
  symlink to the release directory.
- **Alternatives considered**: per-repository cleanup recipes (adds downstream
  maintenance and drift), blanket ignored cleanup (destroys caches/user data),
  backup/archive management (owner explicitly rejected; GitHub owns history).
- **Verification**: Real temporary consumer fixtures through the central push
  recipe and direct `ai-review-ci local-check --scope push`, asserting the exact
  registered origins/roots and covering stale/recent/tracked/unignored/active/
  symlink, obsolete inactive XDG release removal, foreign-origin same-named
  output and failed syntax cases.

### D2 - Just-native recipe semantics and provenance (#566)

- **Decision**: Read semantic recipe, alias, attribute and default-selection
  facts from Just's `--dump --dump-format json` representation without running
  recipe bodies. Use explicit parsed attributes for policy: `[doc("...")]` and
  `[private]`, not derived `doc` or `private` fields. Preserve the existing
  file/line contract for recipes whose locations are supported. Just 1.59.0 is
  the latest release and its JSON dump (including upstream master) omits recipe
  source tokens and import offsets; therefore doctor detects imported recipe
  violations through Just's compiled model, reports an explicit provenance gap
  rather than fabricating a root-file location, keeps the existing location
  contract, and records the upstream native provenance route as remaining debt.
  No second Just grammar is added.
- **Rationale**: The pinned CI Just version is `1.59.0` in
  `.github/workflows/ci.yml` and related workflows. The independent audit of
  Just 1.59.0 records that `Recipe` serializes `attributes`, `doc` and `private`
  independently; `private` is true for an underscore prefix or `[private]`, and
  `doc` may come from a comment. The JSON dump names recipes as strings and
  omits source tokens/import offsets, so it cannot alone supply imported
  file/line provenance. Local probing of the installed Just JSON output
  confirms the `first`, `aliases` and `attributes` shape and that recipe names
  are plain strings. Plan review confirmed Just 1.59.0 is latest and upstream
  master still skips source metadata; there is no available native provider to
  replace the location contract in this feature.
- **Alternatives considered**: using derived `doc`/`private` as policy (weakens
  the explicit-attribute rule from #508/canonical justfile skill), dropping
  file/line diagnostics for root recipes (breaks #121 contract), claiming an
  unsupported native provenance route or blocking the whole unit on an
  unreleased Just capability, retaining the handwritten parser as semantic
  authority (the duplicate grammar being removed), or writing a new location
  parser (forbidden by the issue/audit).
- **Verification**: Real fixture justfiles covering comment-only public recipes,
  underscore-only privacy, combined attributes, aliases, selected defaults,
  preserved root-recipe file/line evidence, and an imported violation reported
  without a fabricated root-file location at the actual doctor/CLI boundary.

### D3 - Downstream gate test reduction (#565)

- **Decision**: Replace the bespoke downstream gate test families with a shared
  throwaway-Git-repository fixture boundary and parameterized cases. Preserve a
  failure-class matrix, delete superseded helpers/cases, and measure the
  resulting test definitions, fixture/policy code and remaining classes.
- **Rationale**: Baseline at the starting revision is 172 top-level test
  functions (5,853 lines) in `tests/test_justfiles.py`, 24 (776 lines) in
  `tests/test_hooks.py`, and 12 (490 lines) in
  `tests/test_sage_local_check.py`: 208 functions and 7,119 lines. The issue
  explicitly requires reducing maintained downstream gate tests to 10% of
  today's test count while catching every distinct failure, and requires
  counting actual disappeared definitions, fixture code and custom policy checks.
  The 10% target applies to maintained test definitions; the fixture/policy
  deletion census is recorded as actual removed code without an extra line
  percentage floor.
- **Baseline failure-class matrix** (starting-revision #565 classes only; every
  row must map to a retained real-repository witness in the reduced suite or an
  existing test outside the reduced files, as named below):

| ID | Starting failure class and baseline witnesses | Required retained witness |
| --- | --- | --- |
| R01 | Skill installation safety: symlink every top-level skill, require `AI_SKILLS_DIR`, refuse replacing non-symlinks, prune only deleted owned links, preserve foreign link on collision (`test_install_skills_*`) | Retained skill-install fixture cases |
| R02 | Python mypy/project resolution: target uv workspace, resolution failure not type errors, dependency-group stubs, PEP723 deps/ignore, project-code selection, type errors, private mypy without preflight, metadata-only diff scoping (`test_python_mypy_*`, `test_mypy_*`, `test_python_diff_scoped_*`) | Retained parameterized Python fixture cases |
| R03 | Lean gates: push compiles nothing, CI propagates target axiom-audit failure, audit runs at target root, no-sorry flags/passes/excludes quarantine/ignores comments and strings/handles rg missing, rg discovery error and empty selection (`test_lean_*`) | Retained real-target Lean recipe fixture |
| R04 | no-bypass staged marker checks: ignores preexisting when staging other changes, blocks newly staged, accepts non-UTF8 generated assets, checks text beside generated (`test_no_bypass_*`) | Retained staged-input fixture |
| R05 | Sage runtime/script helpers: require configured executable path, propagate launcher failure, replace only reached check artifacts, Sage mypy ripgrep failure and empty selection (`test_sage_recipes_*`, `test_sage_syntax_*`, `test_sage_check_runner_*`, `test_sage_mypy_propagates_*`, `test_sage_mypy_reports_*`) | Retained Sage fixture cases (T006) |
| R06 | QC file selection/excludes: notebooks excluded, Python/Sage vulture scripts and global notebooks ignored, PEP758 parsed, authored scripts excluded, empty selection diagnosed, exclusion lookup failure, archive dirs excluded, Rust files use central excludes, conservative exclude sync (`test_qc_excludes_*`, `test_*vulture*`, `test_qc_file_selection_*`, `test_empty_qc_selection_*`, `test_archived_*`, `test_rust_qc_files_*`, `test_sync_qc_excludes_*`) | Retained file-selection fixture cases |
| R07 | Python syntax recipe isolated from Sage state (`test_python_syntax_recipe_*`) | Retained recipe fixture |
| R08 | Normalization/formatting fixtures: structured text and fixture preservation, staging after formatting, temporary commit index, multiple arg lists, scheduled corpus dirs, Python/Rust/Bun normalization, generator output preservation (`test_common_normalization_*`, `test_structured_text_*`, `test_python_normalization_*`, `test_rust_normalization_*`, `test_bun_normalize_*`) | Retained normalization fixture cases |
| R09 | ast-grep official CLI/rules: shared without markdown, excludes scripts/notebooks, Python rules/findings/dynamic import, Bun CLI, lint-staged config and Biome-before-ast-grep ordering (`test_*ast_grep*`, `test_lint_staged_*`) | Retained ast-grep fixture |
| R10 | Semgrep scan scope/autofix: defers unfixed findings, staged-only, ambient whole-tree scan (`test_ambient_tier_semgrep_scans_files_no_change_touched`), archived disclosure excluded (`test_archived_directories_are_excluded_from_qc_file_discovery_and_semgrep`), commit-input only, skips empty index, TS value defaults blocked, changed files CI, fail-loud guards allowed, test patterns, exported HTML/generated ext ignored, owned ignore symlink preserved, tracked ignore and backup failure loud (`test_semgrep_*`) | Retained Semgrep fixture |
| R11 | Vibecheck rule selection/tiers: central exclusions without persistence, G141/G22 non-matches ignored, G141 comment matches blocked, PR unchanged findings allowed, G04 member-eval ignored and bare eval blocked (`test_vibecheck_*`) | Retained Vibecheck fixture |
| R12 | Aislop: central exclusions, comma rejection, error blocking, PR unchanged allowed, Python import ownership, warnings nonblocking, unexpected schema fail-closed, repo print-debug config (`test_aislop_*`, `test_repo_aislop_config_*`) | Retained Aislop fixture |
| R13 | Slop scan: non-gating heuristics ignored, concrete findings blocked, changed authored files CI scoping, clean diff skip (`test_slop_scan_*`) | Retained Slop fixture |
| R14 | envrc/dotenv validation (`test_envrc_check_*`) | Retained fixture |
| R15 | ESLint: flat config declared tool deps, generated TS ignored/authored violation, Vue parser/security rules, React hooks scoped, batched files memory, changed authored files/lines CI (`test_eslint_*`) | Retained ESLint fixture |
| R16 | Bun lizard complexity: local/CI parity, common-ancestor base required, changed authored files only, unchanged warnings allowed, clean diff skipped (`test_bun_lizard_*`) | Retained complexity fixture |
| R17 | TypeScript tsc: AGS requirement, temp output removed, missing typecheck command fails (`test_tsc_*`) | Retained TypeScript fixture |
| R18 | Pytest/uv/coverage/diff-cover/bun coverage: dependency environment, gh-boundary isolation, coverage XML without total threshold, base ref resolution, Bun script lcov normalization, red-suite lcov status (`test_pytest_*`, `test_pytest_with_coverage_*`, `test_diff_cover_*`, `test_bun_coverage_*`) | Retained prepared Python/Bun fixture (named `test_*` cases; full dependency regression remains #567 owner) |
| R19 | Import-linter: central config without downstream override, single package vacuous, reads sources without installing runtime deps, blocks sibling imports, ignores local override when called directly (`test_import_linter_*`, `test_python_preflight_rejects_local_importlinter_*`) | Retained import-linter fixture |
| R20 | Deptry ownership: declared/import-name distributions, sageparse, pytest public/internal, shipped Sage collector deps, framework-required imports, missing dependency blocked, src/non-src first-party, multiple modules, PEP723 script-owned (`test_deptry_*`) | Retained deptry fixture |
| R21 | Scaffolds/delegation/preflight/config/failure modes: Python bare push, Bun/Bun-Playwright scaffolds, nested global delegation, public gate composition, CI suite once coverage, Bun-Python CI once, old alias removed, docs/configs route, TS/Python preflight local overrides/shared manifests/allowed pytest config/generator/stub library/global hooks env, commit gate no doctor/types, direct/CI failure mode wording, bare Just entrypoint and no routing hint (`test_scaffold*`, `test_scaffolds_*`, `test_bun_scaffold_*`, `test_bun_playwright_*`, `test_language_qc_*`, `test_public_gate_*`, `test_ci_tier_*`, `test_bun_python_ci_*`, `test_old_test_gate_*`, `test_docs_and_configs_*`, `test_ts_preflight_*`, `test_python_preflight_*`, `test_rust_preflight_*`, `test_every_generated_qc_config_*`, `test_global_stub_library_*`, `test_shared_pycodestyle_stubs_*`, `test_install_global_hooks_*`, `test_python_scaffold_bare_push_*`, `test_python_subgate_doctor_preflight_*`, `test_commit_gate_*`, `test_direct_failure_mode_*`, `test_ci_failure_mode_*`) | Retained scaffold/delegation fixture |
| R22 | Biome config/formatting: schema version, parser options on project files, structured text/fixture preservation, current worktree with nested worktree exclusion, unformatted files blocked (`test_biome_*`) | Retained Biome fixture |
| R23 | Knip dependencies/config: owned TS not blanket ignored, dependency through test helper, Svelte entries, E2E/system just binary, exact assembled PDF module ignored (`test_knip_*`) | Retained Knip fixture |
| R24 | Rust preflight/nested manifest: nested Cargo manifest accepted and missing project tests routed to the Rust profile (`test_rust_preflight_accepts_nested_cargo_manifest_and_routes_missing_tests`) | Retained Rust preflight fixture |
| H01 | Linked central worktree hook skip (`test_ai_review_ci_hooks_skip_linked_ai_review_ci_worktrees`) | Retained hook eligibility fixture |
| H02 | Downstream repo hooks run (`test_ai_review_ci_hooks_still_run_in_downstream_repos`) | Retained hook eligibility fixture |
| H03 | Pre-commit preserves pathspec temporary index across installation/fork variants (`test_pre_commit_preserves_pathspec_temporary_index`) | Retained hook index fixture |
| H04 | Wiki repositories skip hooks (`test_hooks_skip_wiki_repositories`) | Retained hook eligibility fixture |
| H05 | Non-dzackgarza repositories skip hooks (`test_hooks_skip_repos_not_under_dzackgarza`) | Retained hook eligibility fixture |
| H06 | dzackgarza repositories still gate (`test_hooks_still_gate_dzackgarza_repos`) | Retained hook eligibility fixture |
| H07 | Commit failure recommends reasoning skills (`test_commit_failure_recommends_reasoning_skills`) | Retained hook failure fixture |
| H08 | Hook fails when repo recipe fails (`test_hooks_fail_when_the_repo_recipe_fails`) | Retained hook failure fixture |
| H09 | Unwired third-party forks skip (`test_hooks_skip_unwired_forks_of_third_party_upstreams`) | Retained fork eligibility fixture |
| H10 | QC-wired third-party forks gate (`test_hooks_gate_qc_wired_third_party_forks`) | Retained fork eligibility fixture |
| H11 | Valid QC-wired third-party forks pass (`test_hooks_accept_valid_qc_wired_third_party_forks`) | Retained fork eligibility fixture |
| H12 | Incomplete fork gate config is not exempt (`test_hooks_do_not_exempt_incomplete_fork_gate_config`) | Retained fork eligibility fixture |
| H13 | Non-fork repository gates (`test_hooks_gate_a_repo_that_is_not_a_fork`) | Retained hook eligibility fixture |
| H14 | Fork of another repo in account gates (`test_hooks_gate_a_fork_of_another_repo_in_the_account`) | Retained fork eligibility fixture |
| H15 | Pre-push checks committed tree not empty index (`test_pre_push_checks_committed_tree_and_not_empty_index`) | Retained hook candidate-content fixture |
| H16 | Pre-push rejects configured LFS without executable (`test_pre_push_rejects_configured_lfs_without_executable`) | Retained LFS fixture |
| H17 | Wired candidate cannot be exempted by worktree justfile (`test_wired_candidate_cannot_be_exempted_by_worktree_justfile`) | Retained candidate-content fixture |
| H18 | Imported candidate gate cannot be replaced (`test_imported_candidate_gate_cannot_be_replaced`) | Retained candidate-content fixture |
| H19 | Outgoing wired fork ref checked when HEAD unwired (`test_outgoing_wired_fork_ref_is_checked_when_head_is_unwired`) | Retained outgoing-ref fixture |
| H20 | Pre-commit requires open Spec Kit run (`test_pre_commit_refuses_a_working_tree_with_no_open_run`) | Retained open-run fixture |
| H21 | Trivial task has no run requirement (`test_pre_commit_needs_no_run_for_a_declared_trivial_task`) | Retained open-run fixture |
| H22 | Workflow-definition edit has no run requirement (`test_pre_commit_needs_no_run_for_an_edit_of_the_workflow_definitions`) | Retained open-run fixture |
| H23 | Intake-only workflow cannot authorize commit (`test_intake_only_workflow_cannot_authorize_commit`) | Retained open-run fixture |
| H24 | Push uses actual fork destination (`test_push_uses_actual_fork_destination`) | Retained fork destination fixture |
| S01 | Sage gate checks candidate index/tree not worktree across staged/temporary-index/outgoing (`test_sage_gate_checks_candidate_not_worktree`) | Retained Sage fixture |
| S02 | Sage syntax preparses/compiles without executing source (`test_sage_syntax_preparses_without_executing`) | Retained Sage fixture |
| S03 | Missing configured Sage runtime is environment failure, not source failure (`test_sage_gate_fails_if_configured_runtime_missing`) | Retained Sage fixture |
| S04 | Unavailable launcher status distinguished from source errors with retry/not-checked output (`test_sage_gate_distinguishes_unavailable_runtime_from_source_errors`) | Retained Sage fixture |
| S05 | Native grammar highlight data not executable Sage and excluded by role (`test_native_grammar_highlight_data_is_not_executable_sage`) | Retained Sage fixture |
| S06 | Sage mypy declared package layout variants (`test_sage_mypy_declared_package_layout`) | Retained Sage typing fixture |
| S07 | Sage mypy excludes imported archive diagnostics (`test_sage_mypy_excludes_imported_archive_diagnostics`) | Retained Sage typing fixture |
| S08 | Sage mypy preserves startup cell projection (`test_sage_mypy_preserves_startup_cell_projection`) | Retained Sage typing fixture |
| S09 | Sage coverage collects caller modules (`test_sage_coverage_collects_caller_modules`) | Retained Sage coverage fixture |
| S10 | Sage mypy configured category plugin (`test_sage_mypy_configured_category_plugin`) | Retained Sage typing fixture, preserves `sage_boundary` selection |
| S11 | Sage mypy projects current snapshot resources (`test_sage_mypy_projects_current_snapshot_resources`) | Retained Sage typing fixture |
| S12 | Sage mypy native locked group overlay (`test_sage_mypy_uses_native_locked_group_overlay`) | Retained Sage typing fixture, preserves `sage_boundary` selection |

  New #570 retention behavior (registered-origin scoping, both push delegation
  entry points, foreign consumers with same-named ignored output and XDG
  installed-release protection) is proven by T001 in
  `tests/test_artifact_retention.py`, not counted as a starting #565 test
  failure class.
- **Alternatives considered**: moving the same cases into a larger table
  (retains bespoke fixture/policy code; rejected by issue), adding a new
  downstream tool/harness (adds maintenance; rejected), deleting failure classes
  to hit a count (rejected by acceptance). Sage boundary acceptance uses the
  existing hosted prepared owner in `ci.yml` job `sage-syntax-boundary`
  (container `ghcr.io/dzackgarza/sage:develop`, `just -f ci/runner.just
  setup-infra`, coverage installed into the Sage interpreter, and `pytest -m
  sage_boundary`); no local Sage preparation recipe is invented, and local
  focused `just test-file tests/test_sage_local_check.py` covers the unmarked
  missing-runtime cases while the hosted job owns the marked selection.

## Test reduction census

The authoritative census lives in this section and is updated by T004/T005/T006
with before/after counts. Counted categories are:

- **Test definitions**: top-level `def test_*` functions in
  `tests/test_justfiles.py`, `tests/test_hooks.py`, `tests/test_sage_local_check.py`
  (AST count per file).
- **Fixture code/lines**: all lines of `tests/qc_downstream_fixture.py` plus the
  line spans of top-level non-test helper/fixture functions/classes in the three
  reduced test files.
- **Custom policy checks**: named non-test helper or assertion functions that
  encode repository policy or expected findings beyond generic temporary-repo
  setup (recorded by name with removed/retained/absorbed disposition).

Starting-revision census at `e300d0c`: 208 test definitions (172/24/12), 7,119
total file lines (5,853/776/490), 32 non-test helper/fixture definitions
spanning 383 lines (20/11/1), 0 replacement fixture module lines. The
post-reduction census records the same categories for the final tree and the
named retained witness map for rows R01-R24, H01-H24 and S01-S12.

### D4 - Native uv resolution (#567)

- **Decision**: Do not re-implement or re-author #567 in this feature. Record
  the existing published contract and preserve its focused acceptance.
- **Evidence**: Commits `f4ad7b6`, `29fcf16` and `e300d0c` on `origin/main`
  publish the red fixture, native uv project/group resolution and the Sage
  overlay correction. `tool-artifacts/scripts/qc-python-environment.sh` now
  constrains central instruments against native identities, and
  `justfiles/sage.just` syncs selected dependency groups into the disposable
  overlay. The issue-comment evidence records passing Python/covered and hosted
  central checks, while original Sage consumer acceptance remains blocked by
  existing owner #383 / external source dependency and is owned by active run
  `409ac9e8`.
- **Alternatives considered**: rewriting the resolver (would compete with and
  regress the existing run), declaring issue complete from fixture tests
  (forbidden), creating a second task for external acceptance (would compete
  with existing owner).

### D5 - Related closed/merged issues

#568 is closed with verification at `677eb39` and #569 is merged at `3f39f39`;
neither has remaining work in this feature.
