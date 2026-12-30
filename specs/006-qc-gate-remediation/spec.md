# Feature Specification: QC gate remediation

**Feature directory**: `specs/006-qc-gate-remediation`
**Created**: 2026-12-15
**Status**: Not started. The task budgets in plan.json are estimates. The baseline counts are those of `e300d0c` and are counted again when T004 starts.

**Input**: Owner request to produce canonical remediation artifacts for `dzackgarza/ai-review-ci` issues #565, #566, #567 and #570, with related closed #568/#569 out of scope.

## User Scenarios & Testing

### User Story 1 - Bound generated artifact retention at the shared push boundary (Priority: P1)

A developer pushes regularly from a governed repository. Obsolete generated release and test outputs stop accumulating on the host without a manual cleanup command, without removing recent or active work, without affecting unrelated consumers, and without changing the existing syntax gate.

**Independent Test**: In a real temporary consumer repository, create stale ignored registered generated outputs, recent outputs, tracked and unignored content, an active installed release and an obsolete inactive release, and a symlink outside the owned root. Invoke both the central push recipe through the caller root and the direct `ai-review-ci local-check --scope push` entry point. The stale generated outputs and the obsolete inactive installed release disappear, everything protected remains, and a second run removes nothing. A foreign consumer with unregistered origin and same-named ignored output is untouched. A failed syntax push leaves stale output untouched.

**Acceptance Scenarios**:

1. **Given** a registered repository with a generated artifact root whose output is older than seven days and eligible under its root rules, **When** the caller runs the central push gate or direct local-check with valid outgoing syntax, **Then** only that obsolete output is removed and the removal is reported.
2. **Given** a `math-flashcards` registered origin with a valid active pointer and an installed release directory matching the owned release shape that is older than seven days, inactive and unreferenced by a live process, **When** cleanup runs, **Then** that obsolete inactive release is removed and reported, while the active pointer target, active or running releases and recent releases remain.
3. **Given** recent output, an active or running installed release, tracked or unignored content, or a symlink whose target is outside the owned root, **When** cleanup runs, **Then** those items remain and no tracked file, index entry or Git ref changes.
4. **Given** outgoing syntax that fails validation, **When** the push gate runs, **Then** it fails first and performs no cleanup.
5. **Given** a consumer whose origin is not a registered observed repository, **When** the push gate succeeds, **Then** no filesystem change occurs, including for same-named ignored paths in its checkout and XDG releases outside the caller repository.

### User Story 2 - Use Just's own parsed recipes for QC diagnostics (Priority: P1)

A governed repository with a root `justfile` is diagnosed from Just's compiled semantics for recipes, aliases, defaults and attributes without executing target recipes. Public-recipe documentation and privacy policy still require explicit attributes; an imported recipe violation is still reported without fabricating a root-file location, and root recipe locations remain useful.

**Independent Test**: Run the doctor and standalone justfile check against real fixture repositories containing a comment-only public recipe, an underscore-only unannotated recipe, combined attributes, aliases, an imported recipe violation and a default selected through Just. Only the explicit-attribute violations are reported, imported violations are reported with an explicit provenance limitation when no native location is available, no root-file line is fabricated, and no recipe body executes.

**Acceptance Scenarios**:

1. **Given** a justfile whose default recipe is not literally named `default` but is selected by Just, **When** doctor checks default conformance, **Then** it uses Just's selected recipe and retains the organizational requirement that the default resolves to `just --list`.
2. **Given** a public recipe with only a source comment and no `[doc("...")]` attribute, **When** doctor checks the public-recipe contract, **Then** it still reports a violation.
3. **Given** an unannotated underscore-prefixed recipe, **When** doctor checks explicit privacy, **Then** the underscore name alone is not accepted as the explicit `[private]` attribute.
4. **Given** a violating recipe declared in an imported file, **When** doctor reports it, **Then** the violation is reported without a fabricated root-file location; it names the actual declaring file and line when the pinned Just exposes a supported native provenance route, and otherwise explicitly reports the provenance capability gap.

### User Story 3 - Reduce maintained downstream gate tests while preserving distinct failures (Priority: P1)

A maintainer changes the central QC contract and runs a small, focused suite that still catches every distinct failure the current installed-hook and installed-recipe tests catch. The maintained test definitions are reduced to 10% of today's test count, and the deleted fixture code and custom policy checks are counted.

**Independent Test**: Compare the maintained downstream gate test files against the starting-revision census and run the retained focused suite. At most 10% of baseline test definitions remain (at most 20 of the baseline 208), the actual deleted fixture code and custom policy checks are recorded as removed code, every baseline failure class maps to a retained real-repository case, and the retained cases exercise the installed scaffold, hooks or recipes in a throwaway Git repository.

**Acceptance Scenarios**:

1. **Given** the installed scaffold in a real temporary Git repository, **When** staged and unstaged edits differ and the real hook or recipe runs, **Then** only the intended Git content is inspected and both the index and worktree are reported correctly.
2. **Given** a missing configured Sage runtime or tool, **When** syntax validation runs, **Then** it reports an environment failure rather than invalid source and does not claim the unexamined file was checked.
3. **Given** a genuinely invalid supported source, **When** the installed gate runs, **Then** it fails; given valid source, it succeeds.
4. **Given** hook eligibility, fork/wiki destination, caller-root and tier differences already covered at the starting revision, **When** the retained parameterized family runs, **Then** each distinct failure class still has a failing witness and the removed bespoke cases contribute no lost class.

### User Story 4 - Preserve native uv dependency resolution for QC gates (Priority: P2)

Governed Python and Sage repositories rely on uv's native project, group, workspace, lock and source semantics for QC test and typing environments. The duplicate resolver is gone, the existing implementation remains authoritative, and external acceptance remains with its existing owners.

**Independent Test**: Use the existing locked workspace fixture and focused regression for the three Python suite paths and Sage gate: an inapplicable marker stays inapplicable, requested extras, workspace globs, sources and lock semantics hold, central tools cannot replace native dependency identities, and incompatible tools fail loudly. The existing original consumer acceptance remains separately tracked by native run `409ac9e8`; this feature does not substitute a fixture-only result for it.

**Acceptance Scenarios**:

1. **Given** a locked workspace project with globs, groups, markers, extras and configured sources, **When** any ordinary Python test or coverage gate runs, **Then** it uses the native project environment and does not recreate dependency meaning manually.
2. **Given** a Sage project, **When** the Sage typing gate runs, **Then** it preserves the actual Sage interpreter, disposable overlay, staged source projection and category plugin without silently replacing native packages or downgrading an incompatible requirement.
3. **Given** any attempt to reintroduce a manual workspace requirement flattener or a second install path, **Then** the existing regression and review contract reject it.

### Edge Cases

- A cleanup step encounters a stale generated repository with nested Git data, a symlink, or an installed release whose active pointer is missing or invalid; it leaves that candidate untouched and reports the reason.
- A repository has the same ignored generated path name as an observed repository but its origin is not registered; it remains untouched. Installed releases under `$XDG_DATA_HOME` are outside Git and are validated by owned release shape, active pointer and live-process checks rather than Git tracked/ignored classification.
- A push contains both a syntax error and stale generated output; validation fails before any cleanup.
- Just's JSON dump cannot supply declaring-file provenance for an imported recipe in the pinned version; doctor must not fabricate a root-file location and must not keep growing a second parser to compensate.
- A justfile uses an alias, combined attributes, a parameter default, or a trailing-dash recipe name; Just's compiled model, not a line scan, decides those semantics.
- A test reduction removes a custom helper that encoded a real failure class; the class must appear in the retained real-repository matrix or it is a regression.
- A downstream repository already has its own generated root not in the central registered set; the shared gate does nothing there rather than applying a blanket ignored-file deletion.

## Design rationale and prior art

- **Retention (#570)**: Git's native
  [`clean`](https://git-scm.com/docs/git-clean) separates ignored paths
  (`-X`) from other untracked material, but blanket `git clean -fdX` would also
  remove warm caches and unrelated user data. The existing
  [`src/ai_review_ci/rust_sweep.py`](../../src/ai_review_ci/rust_sweep.py) owns
  a bounded seven-day age/ownership sweep for Cargo output; retention follows
  that central owner pattern with explicit roots and caller-origin scope.
  The math-flashcards desktop README documents atomic active/release selection
  at
  [master](https://github.com/dzackgarza/math-flashcards/blob/master/desktop/README.md),
  so active pointers and running releases are protected. No backup archive,
  second cleanup tool or per-consumer hook is added.
- **Just introspection (#566)**: Just's
  [`--dump --dump-format json`](https://just.systems/man/en/formatting-and-dumping-justfiles.html)
  serializes compiled recipes, aliases and selected `first` recipe; the pinned
  1.59.0 source serializer exposes explicit `attributes` separately from the
  derived `doc`/`private` fields. The independent #566 audit records that
  recipe names serialize as strings without source tokens or import offsets,
  so provenance is a distinct native capability gap; the policy therefore keeps
  explicit attributes, does not accept comment-only documentation or
  underscore-only privacy, and requires a supported native location route
  before replacing the existing file/line contract instead of adding grammar.
- **Test reduction (#565)**: The starting revision has 172 test functions
  (5,853 lines) in `tests/test_justfiles.py`, 24 (776 lines) in
  `tests/test_hooks.py`, and 12 (490 lines) in `tests/test_sage_local_check.py`.
  The issue requires a real throwaway Git repository with installed hooks and
  recipes, varying layouts/toolchains/eligibility, actual deletion of bespoke
  cases and a count of disappeared fixture/policy code. One parameterized
  fixture boundary is the conventional minimal design; a larger table retaining
  bespoke setup or a new downstream tool does not satisfy the maintenance goal.
- **Native uv resolution (#567)**: Published commits `f4ad7b6`, `29fcf16` and
  `e300d0c` replace the manual dependency-group/workspace resolver with uv's
  native project/group resolution, constrained central instruments and the
  disposable Sage overlay. Existing issue comments record passing original
  consumer browser acceptance and remaining external Sage consumer acceptance;
  this feature records that contract without re-authoring it.

## Requirements

### Functional Requirements

- **FR-001 (retention)** Every centrally delegated push gate runs one common artifact-retention step in the caller root after successful syntax validation through the shared local-check push implementation used by both the central `_local-check` recipe and the direct `ai-review-ci local-check --scope push` entry point. The step installs no dependencies and changes no tracked file, index entry or Git ref.
- **FR-002 (retention)** The retention policy is centrally owned, requires the caller repository's identity to match a registered observed repository, and is limited to explicitly registered generated roots, including inactive installed releases. The active pointer and live-process checks protect active or running releases from removal. Repo-relative candidates require only ignored/untracked contents; XDG installed releases outside Git use owned-release-shape, active-pointer, live-process and seven-day age checks. It never performs a blanket deletion of arbitrary ignored directories or warm toolchain/package caches. The exact registry is:

| Origin identity (normalized GitHub owner/repo) | Artifact kind | Owned root | Validation |
| --- | --- | --- | --- |
| `dzackgarza/zettlr-pandoc` | repo-relative compiled release output | `release/` | ignored or untracked only, inside root, no symlink escape, older than seven days |
| `dzackgarza/visual-tikz-editor` | repo-relative test results | `test-results/` | same repo-relative rules |
| `dzackgarza/math-flashcards` | repo-relative desktop test artifacts | `desktop/test-artifacts/` | same repo-relative rules |
| `dzackgarza/math-flashcards` | installed release outside repository | `$XDG_DATA_HOME/math-flashcards/releases/release-*` (`~/.local/share` when `XDG_DATA_HOME` is unset), active pointer `$XDG_DATA_HOME/math-flashcards/active` | directory matching `release-*` with owned shape (`bin/desktop`, `launch`, `dispatch`, `environment/`, `lib/`), active pointer valid and resolving within `releases/`, inactive, no live process references, older than seven days |

  Origin identity is normalized from the caller's `origin` remote to lowercase `owner/repo`; only exact registered entries act, and an unregistered/foreign origin does nothing.
- **FR-003 (retention)** The retention age default is seven days, matching the existing central Rust sweep. Current or active/running releases, recent work, symlink targets outside the owned root, tracked or unignored content and failed syntax pushes remain untouched. An obsolete inactive installed release (older than seven days, valid active pointer, owned shape, no live process) is removed while active/running/recent releases survive. An unregistered or foreign repository performs no cleanup. The step prints actual removals and failures and is idempotent.
- **FR-004 (retention)** The finite retention contract is documented in the central operator reference. Removing tracked test history remains a committed source change, never an uncommitted deletion in the push hook.
- **FR-005 (Just introspection)** Doctor obtains recipe, alias, attribute and default-selection semantics from the pinned Just tool's own compiled representation without executing target recipe bodies, and retains the downstream QC contract checks.
- **FR-006 (Just introspection)** The policy predicates use Just's parsed explicit attributes: a `[doc("...")]` attribute is required for public-recipe documentation and an explicit `[private]` attribute for private policy; Just's derived doc/private convenience fields do not satisfy the explicit-attribute policy. Combined attributes, aliases and imports follow Just's compiled model.
- **FR-007 (Just introspection)** Diagnostics preserve useful file and line evidence for recipes whose provenance the pinned Just tool exposes, and imported recipe violations are still reported. No fabricated root-file location is emitted for an imported recipe. The pinned Just 1.59.0 JSON dump lacks recipe source tokens/import offsets; that documented compatibility gap is recorded and resolved through a supported native route before replacing the existing location contract, and a second Just grammar is not grown. Until such a route exists, doctor keeps the existing location contract and reports the provenance limitation explicitly.
- **FR-008 (test reduction)** Maintained downstream gate test definitions in `tests/test_justfiles.py`, `tests/test_hooks.py` and `tests/test_sage_local_check.py` are reduced to at most 10% of the starting-revision count (208 top-level test functions at `e300d0c`; the baseline files total 7,119 lines). Superseded test definitions are actually deleted, and the reduction records the census of deleted fixture code and custom policy checks rather than moving them into a larger table.
- **FR-009 (test reduction)** Retained tests prove the downstream contract through real throwaway Git repositories containing the shipped scaffold and actual installed hook or recipe invocation, varying workspace layouts, profiles, hook eligibility and candidate content. Every distinct failure class from the starting suite maps to a retained witness, including correct Git content (index versus outgoing tree), missing tool/runtime versus invalid source, caller-root preservation and genuine source failures or passes.
- **FR-010 (test reduction)** The retained suite adds no new tool that each downstream must wire up and uses focused runs within the repository's prepared test environment; full suites remain CI work.
- **FR-011 (#567 preservation)** The existing native uv resolution contract for Python and Sage gates remains authoritative: no manual dependency-group/workspace resolver returns, central instruments preserve native package identities, and Sage preserves its actual interpreter, overlay, staged sources, plugin and lock/source semantics. External consumer acceptance remains with its existing native owner, not this planning feature.

### Key Entities

- **Generated artifact root**: A central policy entry naming a known generated output directory or installed-release convention and its protected markers.
- **Explicit recipe attribute**: A `[doc("...")]` or `[private]` attribute in Just's compiled recipe attribute set, as distinct from Just's derived documentation/visibility convenience fields.
- **Recipe provenance**: The declaring source file and line for a compiled recipe, which the JSON dump does not expose in the pinned Just version.
- **Downstream gate failure class**: A distinct real-repository behavior the installed hooks/recipes must reject or preserve, independent of how many bespoke test cases encoded it.

## Success Criteria

### Measurable Outcomes

- **SC-001** The retention fixture asserts the exact registered origin/root entries, proves stale registered output and an obsolete inactive XDG installed release are removed through both the central push recipe and direct local-check, proves printed removal/failure reporting, unchanged tracked/index/ref state, invalid/missing active-pointer and nested-Git/symlink safety, and shows recent/active/running/tracked/unignored/foreign content and failed-syntax pushes remain intact with a repeated push making no additional removal.
- **SC-002** The Just doctor cases show explicit-attribute violations, underscore-only non-private, combined attributes, aliases, selected default, preserved root-recipe locations and imported recipe violations reported through the real downstream doctor boundary without a fabricated root location and with an explicit provenance gap or supported native location; no recipe body executes.
- **SC-003** The retained downstream gate suite contains at most 20 top-level test functions across the three named files, every baseline test function and distinct failure class has a named retained real-repository witness assertion, removed definitions, fixture code and custom policy checks are actually absent and the before/after census at `research.md` records their categories and counts; the prepared Sage boundary selection remains owned by the hosted `ci.yml` `sage-syntax-boundary` job.
- **SC-004** The existing native uv locked-workspace and Sage overlay focused regressions remain green for the delivered #567 behavior, with no sanctioned shortcut replacing external consumer acceptance.

## Assumptions and Defaults

- The implementation of #567 published at `29fcf16` and `e300d0c` is accepted as the existing behavior for this feature; remaining external acceptance belongs to run `409ac9e8` and the recorded source owners. No competing #567 author or acceptance substitute is started.
- #568 is closed and #569 is merged at the starting revision; they add no work here.
- The seven-day retention age is carried from the existing Rust sweep and the #570 product design; there is no new documented user-configurable retention setting in this remediation.
- Baseline test counts are those at `e300d0cb89ec7cae0efc011b1418cc5d6ab9dd99`: 172 test functions (5,853 lines) in `test_justfiles.py`, 24 (776 lines) in `test_hooks.py`, 12 (490 lines) in `test_sage_local_check.py`, totaling 208 functions and 7,119 lines. The 10% target allows at most 20 test functions; fixture and custom policy deletions are measured and reported as actual removed code without an additional line percentage target.
- No downstream recipe rename or simultaneous downstream migration is required because every central push profile already delegates to the shared `_local-check` path.
