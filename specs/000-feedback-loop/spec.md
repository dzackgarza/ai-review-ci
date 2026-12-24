# Feature Specification: Development feedback loop

**Feature directory**: `specs/000-feedback-loop`
**Status**: Baseline specification of the existing loop and its unmet requirements
**Governing sources**: constitution R5, R6, E2; `README.md` *Focused development tests*, *Hook timing*, *Pytest timing history*; `AGENTS.md` *Hook and CI boundaries*; global *Constitution defaults* in `dzackgarza/ai` `spec-kit/workflows/README.md`.

This is the repository's one feedback-loop specification (constitution E2). It is the only spec here that states timing. It covers this repository's own development; the focused-runner contract that consumers use is specified in `specs/002-qc-contract`.

## Current state (measured from `justfile` at the commit that added this spec)

| Recipe | Visibility | What it runs |
| --- | --- | --- |
| `test-file FILE [CASE]` | public | `scripts/test-focus.py --runner pytest` for `.py`, `--runner bun` for `.ts`; one literal file or exact case, 60 s default bound, nonblocking repository lock, output and JUnit under `<git-common-dir>/ai-review-ci/test-focus/`. Pytest uses the prepared `.venv/bin/python`. |
| `test-commit` / `test-push` | private | `justfiles/qc-tooling.just` → `shared.just _local-check staged` / `push`. |
| `test-ci` / `ambient` | private | `scripts/ci-triage.py qc-tooling` (CI tier, ambient tier). |
| `test-gh-boundary` | private | Real GitHub API tests through the Python profile; `GH_TOKEN` scoped to that CI step. |
| `install-global-hooks`, `install-repo-hooks` | private | Run `uv sync --locked` (the scanner environment and `.venv`) and install hooks. |

`check` and `check-skill-links` are private parse and link checks. Hook runs append to `<git-common-dir>/ai-review-ci/timing/hooks.jsonl`. Focused runs keep logs under `<git-common-dir>/ai-review-ci/test-focus/`. Pytest history from the central recipes stays in ignored `.ai-review-ci/*/pytest-history/` locally and in 90-day CI artifacts.

## User Scenarios & Testing

### User Story 1 — One test file or case on a fixture caller (Priority: P1)

A developer changing a central recipe or checker runs one test in `tests/` that drives the recipe against a fixture caller repository (constitution R6) and gets the native result within 60 s.

**Independent Test**: `just test-file tests/test_focused_test.py` on a prepared checkout finishes within the bound and retains its log and JUnit; a title matching no case fails. *Current state: met for selection and retention (README); per-file durations of the 58 test modules are not recorded in the repository.*

### User Story 2 — Hooks check exactly the staged index and the outgoing refs (Priority: P1)

**Independent Test**: `tests/test_local_check_scope.py` and `tests/test_staged_bypass_git_diff.py`. *Current state: met.*

### User Story 3 — Every hook run is timed (Priority: P1)

**Independent Test**: `tests/test_hook_timing.py`. *Current state: met; a failure to record fails the hook.*

### User Story 4 — Compare the complete feedback history (Priority: P1 for each actual run)

A contributor opens a fresh checkout and compares actual feedback work across
source/input revisions, including setup, fixtures, build, construction and nested
computations. **Independent acceptance**: published records retain the real
run/child/environment/input context, outcomes and interruption of the exercised
native profile paths; no expired artifact or ignored local directory is needed.
This is the original shared timing requirement and is implemented only by the
receiving tasks specified below under their actual producer prerequisites.

**Acceptance Scenarios**:
1. After an authorized publication, a contributor uses a fresh checkout to read the same complete finalized run and child records, compare matched operations across source/input revisions and identify actual preparation, fixture, build and computation costs.
2. Failed, interrupted and concurrent runs retain their actual distinct identities, starts and outcomes. Reused work is identified as reuse; missing observations are diagnosed without fabricated durations. Later publication-hook events remain durable pending records.

3. Real nested build and test commands retain their own measured intervals and outcomes. Independently varied source, flags, target, working directory and relevant prepared environment inputs remain associated with the correct actual invocation. This includes independently varied actual child-environment inputs for identical arguments and working directories before a future native producer exists. Declared selected inputs retain their correct presence and value fingerprints, distinguishing unset from empty. Raw environment values captured by observation are absent from persisted records, evidence attachments and observer/normalizer diagnostics, including an independently exercised parse-failure path. Initial original-executable launch failures preserve their native exception subclass, errno and filename, separately from a genuine target exit and observation failure.
4. A failed native exec retains its requested command, context and actual error without inventing a target body. An actual successful target has its own observed interval and native result.
5. Concurrent and repeated commands retain distinct occurrences and actual descendant associations. Delayed reading preserves the captured observation clock and intervals; reader receipt is not the measured command time.
6. A native descendant that legitimately survives its root remains durably pending through its actual terminal and capture completion. Each native caller retains its original return, bound where applicable, and cancellation policy; it does not wait for that descendant. Interruption, observer or sink failure retains native outcomes and delivered starts while rejecting incomplete history.
7. The existing focused and CI callers retain their distinct native signal results, process-group behavior and launch-error handling under the same observation capability. CI receives no new focused timeout or cleanup policy.

### User Story 5 — Select one prepared native Rust case (Priority: P2, after CAS T172)

A contributor uses the existing focused entry to run one exact case from an already prepared native libtest executable. Existing private Rust/CI recipes use the same entry's report-only validation while retaining their own execution policies. The exact public command forms belong to [the canonical consumer contract](../002-qc-contract/spec.md#planned-prepared-libtest-interface-after-the-core-gate).

**Independent acceptance**:
1. On an independently privately prepared real rustc/libtest fixture, the ordinary focused entry verifies the executable digest, runs one exact native case without preparing its harness or producer, retains the native result/output/context and accepts only one matching nonignored dispatch/terminal with a complete consistent suite/process result. Its registered live native source records actual native case exec_time, separate suite duration and real owned setup/nested observations from first use through the existing reader; dispatch is not a body-start timestamp.
2. Actual expected/wrong panic, zero/ignored/wrong/multiple selection, malformed/missing/inconsistent report and wrong-digest controls cannot silently pass. The existing lock, timeout, interruption and native outcome behavior remains required.
3. Before execution, the actual private Rust/CI recipe registers its live native source with the existing reader and records verified source/compiler/harness identity. It then executes under its original policy, retains its native report/status and calls the same validator through report-only mode. That mode rejects execution-only inputs, launches/prepares nothing, creates no observations and never duplicates history; it does not impose the focused bound on private full acceptance.
4. After published T002/T011 and CAS T172, separate QC and Cargo implementers complete one coupled qualification unit: T012 and Cargo001 T001–T004. The independent small QC fixture may qualify its own interface first, but every actual affected Cargo invocation begins only after its real ingress, macro/test-support/nested hooks and native producer sources are installed. Both owners complete only after their full original acceptance and the actual source-valid feature/native matrix pass. Cargo T005 then publishes before QC T005; neither is a prerequisite of this joint qualification. All original native suites and five unchanged non-skipped Cargo jobserver controls remain required.

5. A real latched fixture exposes its dispatch and already-completed owned setup/nested observations before it finishes; the terminal case duration is checked only afterward against native exec_time. Interruption retains available unmatched observations without invented duration. Cargo T001 supplies its existing macro/test-support attachments before the first affected case; later QC T005 cannot supply missing earlier observations.

### Edge Cases

- Two dirty input states at the same base revision remain distinguishable, as do concurrent invocations and repeated execution of the same operation.
- An interrupted operation can retain a start without a finish. The history does not invent an end time, successful outcome or zero duration.
- Cached/replayed work, conditionally skipped preparation and actual new execution remain distinct. Parallel child durations are not summed and presented as the parent's elapsed duration.
- A recording or publication failure preserves the actual native outcome separately and fails complete-history acceptance; existing hook record-failure behavior remains binding.
- An evidence cut includes every finalized exercised event through that cut. Later hook events remain durable pending history, and legacy records retain only context that was actually recorded.

## Requirements

- **FR-001** `just --list` MUST expose only focused checks; `test-file` is the only public test recipe. *Current state: met.*
- **FR-002** Focused and hook recipes MUST NOT install, synchronize or build; preparation runs in a private recipe. *Current state: met — `test-file` performs no install; the only preparation path is `install-global-hooks`/`install-repo-hooks`, which also install hooks.*
- **FR-003** Focused runs MUST reject directories, invalid selectors and zero-test selections, kill the owned process group on timeout (exit 124), and log the exact command, working directory, bound, exit status and elapsed time. *Current state: met (README).*
- **FR-004** Each focused, hook and CI record MUST identify the tested revision. *Current state: partially met — pytest-history session records carry the commit (a dirty session records its base HEAD); focused-run logs and `hooks.jsonl` records do not carry the revision.*
- **FR-005** Timing history MUST satisfy the shared repository-carried timing contract in [ai feature000](https://github.com/dzackgarza/ai/blob/05d4145/specs/000-feedback-loop/spec.md#timing-history-completion-and-owner-dependencies) at ai `05d4145`, which carries the native-Git publication of 77ab205 (the ai#84 T001 contract first published at b0e7d87). *Current state: conflict — README *Pytest timing history* keeps timing out of Git ("timings are observations of executions, not source files"), while the global default says to ship timing history with the repository; the decision is open in [dzackgarza/ai#84](https://github.com/dzackgarza/ai/issues/84).*

- **FR-006** Every test, build step and computation exercised by a feedback run
  MUST record its time from the first actual invocation, including setup, fixtures,
  construction and nested work.
  Existing pytest phase events and each runner's native reports/events MUST be
  reused; a whole-command timer alone is insufficient when constituent work
  actually runs. Cached reuse or replayed build logs MUST NOT be presented as
  newly executed constituent work. Non-pytest profiles MUST retain their native runners.
- **FR-007** Each record MUST preserve run and child identities, caller revision
  and dirty input state, environment/tool versions, command or native operation
  identity, relevant input identity, actual duration, result and interruption.
  Declared relevant environment inputs MUST come from the actual child invocation.
  Their selected-input fingerprints and presence information MUST distinguish
  unset from empty. Raw environment values captured by observation MUST NOT enter
  persisted records, evidence attachments or diagnostics, including parse failures.
  Missing child records MUST be diagnosed without inventing durations.
  Actual descendant commands MUST retain their observed start/end meanings,
  command and relevant native input/context, causal association and native
  exit/signal result. Repeated/concurrent invocations remain distinct.
  A failed exec MUST retain its actual error without inventing an executed body.
  Observation and reader/delivery clocks MUST remain distinct; delayed reading
  MUST NOT replace the captured measured interval. A parent interval or syscall
  duration MUST NOT substitute for separately executed child work.
  Actual owned descendants remain observed after root return until their native
  terminal or the interrupted finite cut, while native caller return retains its
  original bound and cleanup. Legitimately continuing capture remains pending.
  Missing or truncated relevant output,
  unmatched starts/terminals, observer failure and failed delivery MUST reject
  complete-history acceptance while preserving actual native outcomes.
  The selected observer MUST work on the actual prepared platform and preserve
  the existing command, output, process-group cleanup and cancellation semantics.
  Relevant build inputs and native in-process hooks retain their actual owners;
  no kernel-internal execution or loader-forensics requirement is introduced.
- **FR-008** Published history MUST be tracked under `records/timing/` in the
  caller repository. Existing Git-common-directory/live JSONL records may be
  pending storage and CI artifacts may be transport, but ignored directories
  and 90-day artifact retention MUST NOT be the sole retained history.
  Normal authorized workflow publication carries the records at its declared
  evidence cut; recorders do not commit, push, rerun tests or operate an archive
  service. Later publication-hook records remain durable pending history for
  the next publication. The finalization interface is `ai-review-ci
  timing-publish [REPO]` (`ai_review_ci.timing.publish(cwd, cut)`): at one
  evidence cut it moves every finalized pending run of the clone's pending
  stores, whichever run, worktree or hook produced it (the Git-common-directory
  store and each worktree's ignored run stores), into its own file under the
  calling checkout's `records/timing/`, exactly once. A run belongs to the cut
  when it opened at or before the cut and every recording process has closed or
  is gone; live runs and runs opened after the cut stay pending. A failure names
  the run, exits nonzero and leaves it in its pending store; nothing is staged or
  committed. In a repository with `speckit.nativeGit` the publication is the
  native checkpoint of [ai feature000 T004][ai-contract], which stages the
  finalized records with the submitted paths; QC T009 consumes it there and
  wires publication only in other repositories ([shared contract
  *Storage*][ai-contract]).
- **FR-009** Recording MUST preserve the actual caller root (`-d .`), native
  status, selectors, process bounds and hook/CI tiers. No consumer suppression,
  local replacement implementation, new performance threshold or new install in
  a focused/hook tier is introduced. Each existing execution owner retains its
  own launch, result and cancellation policy; common observation does not replace
  CI behavior with focused-run behavior.
- **FR-010** Fresh-checkout and fixture-caller acceptance MUST cover all existing
  central profiles, live focused/hook/CI/acceptance paths, and test/build/setup/
  construction/nested work. An evidence cut MUST contain every exercised
  event in the fixture, including failed, interrupted and concurrent runs.

- **FR-011** When a feedback loop becomes slow, use its retained measurements to build the existing triage table before optimizing: operation, cost per call, actual multiplicative factors, aggregate cost, priority, proposed remedy and remaining measured cost. Account for calls, examples, fixtures and repetitions; address measured dominant or compounding costs and compare the same relevant workload after the repair. This carries forward the [standing timing-triage policy][timing-policy] and adds no new runtime threshold.

- **FR-012** The existing focused entry MUST provide the prepared-libtest execution and mutually exclusive report-only interface specified by the canonical consumer contract. It MUST bind the actual prepared executable to its expected digest, use one literal full native case name, and require one matching nonignored native dispatch/terminal plus consistent suite/process outcome. Missing, malformed, mismatched, ignored-only or empty selection MUST NOT pass; native expected-panic classification and native results remain authoritative. Public execution retains its original policies and performs no harness/producer preparation. The same public report-validation interface MUST be used by existing private Rust/CI acceptance without replacing that owner's execution policy; report-only mode MUST reject execution-only inputs and launch/prepare nothing. Public and private execution MUST attach the same live native source before invocation, record actual case exec_time separately from dispatch/suite duration and include real owned setup/nested observations from first use. The pure report-only check MUST NOT create or duplicate history; absent terminal observations MUST NOT acquire invented durations. Actual Cargo test-support attachment precedes its first affected case and does not wait for QC T005.

- **FR-013** Existing central Rust test and Clippy gates MUST retain complete source-valid feature coverage for the selected manifest/compiler/target contract, including each alternative transport and all compatible additive and implicit features, alongside the entire original upstream native CI matrix and every other QC check. The centrally qualified valid maximal configurations MUST use actual resolved dependency features and prepared producer/harness identities, preserve all original manifest/test scope, all-targets/deny-warnings, native outcomes and caller policies, and be qualified on the actual affected source. Ordinary compatible callers retain all-features coverage. Consumer flags, environment exports, names, paths or modes MUST NOT suppress coverage or grant exceptions. Source/feature/target drift and genuine native failures MUST NOT cause fallback or omission. Coverage acceptance MUST distinguish actual transport/feature execution from a combined selection that masks an alternative. Primary release artifacts retain their own actual feature tuple; qualified alternative artifacts cannot silently replace it. This capability follows CAS T172 and completes jointly with the existing Cargo001 T001–T004 producer unit. Every actual affected invocation MUST have its real owned observation sources installed before use; full acceptance at both owners MUST pass before either closes. Cargo T005 publication and later QC T005 consume that complete tuple.

### Key Entities

- **Feedback run:** one focused, hook, CI or explicitly prepared invocation, with its caller, source/input and environment context and actual native outcome.
- **Work observation:** an actual test, build, preparation or computation occurrence, its run/parent/child identity, native operation, measured lifetime and result or interruption.
- **Evidence cut:** the moment that bounds one authorized repository publication; the finalized records of runs opened at or before it are the evidence that publication carries, and later events, including those of that publication's own hooks, remain durable pending work (the term of the [shared contract][ai-contract]).
- **Compatible publication tuple:** the shared policy, recorder/reader revision, native profile support and record interface that producers and consumers actually use together.

## Success Criteria

- **SC-001** A central-recipe change is checked by one fixture-caller test in under 60 s without installs.
- **SC-002** FR-004 and FR-005 are met by the actual shared implementation and its complete caller/fresh-checkout evidence; deciding ai#84 or documenting a plan alone does not establish them.

- **SC-003** A contributor in a fresh checkout can recover and compare every required finalized observation from the published fixture runs, with source/input/environment identity and actual native outcomes.
- **SC-004** The complete caller matrix distinguishes actual execution, prepared reuse, interruption and recording failure without changing native selectors, capture, process bounds or hook/CI tiers.

- **SC-005** Complete T012 and Cargo001 T001–T004 qualification passes on one compatible prepared tuple, preserving every owner's full acceptance, exact native results, actual first-use case/fixture/nested history, shared context and interrupted-run evidence without fabricated time. The independent small fixture, actual affected-source maximal-feature/full-native controls and nondefault-feature failures all pass; a default-only substitute, masked transport or early partial interface cannot close either owner.

## Open decisions

- The original timing conflict is assigned to the receiving tasks below; it remains open until the full shared contract is implemented and published. The required coverage and repository-carried durability are not optional alternatives.

## Completing the shared timing requirement

This is the implementation owner for the existing timing conflict ai#84 and for
FR-004–FR-005. The measured baseline above remains evidence of present gaps.
The shared contract and receiving tasks live in [ai feature000][ai-tasks];
this feature remains this repository's one feedback-loop/timing specification.

### Priority and implementation ownership

All tasks in [tasks.md](tasks.md) depend on `ai` feature000 T001's complete
shared contract and their actual local prerequisites. Independent feedback work
follows those dependencies. Producers required by the core precede [T172][cas-gate];
complete T011 precedes native Lean bootstrap; QC T012, Cargo and the resulting Rust/full-profile closure follow T172.
T009, after T001/T002/T003/T006/T008, supplies the complete shared publication
interface and selected Lean/Lake plus Python/Sage/libgap coverage before the first
core feedback invocation. Contract001 T036 owns actual local adoption on its
already compatible T022 baseline before its own setup/build/check and before
contract001 T001/T002 or contract002 T001/T007. Leaves089 T001 and cas001 T160 own first local adoption.
Formal010 T014 completes existing-caller adoption before mathematical T001 and resident-producer T015;
contract001 T003 and leaves000 T001 retain later full integration. Each adopter uses the release before its first invocation. Coverage includes preparation, peer/kernel build,
fixtures, constructors/maps, returned-map continuations and nested service work.
QC T002 publishes its complete common recording/reading/durable-publication base
independently of profile adapters; the separate native source bootstrap consumes it.
Producer fixtures use actual native operations independently of future core implementations. T010 retains all T001–T009, T011/T012 and the complete profile matrix;
unselected Bun/Rust/docs-only adapters do not block T009 or the core mechanism.

| Owner | Responsibility |
| --- | --- |
| Separate `ai` implementer, [feature000 T001][ai-tasks] | Publish the shared contract consumed here |
| Separate `ai-review-ci` implementer, T001/T002/T003/T006/T008/T009 | Publish the complete shared durability mechanism and actual first-core profile capability |
| Separate `lean4` implementer, [feature001 T001–T007][native-tasks] | Consume the independently published QC T002 base and complete T011 observer, perform the supported recorded source bootstrap and publish the complete tested native observation interface/archive before QC T006; T008 qualifies notebook compiler lines before their own uses |
| Separate `ai-review-ci` implementer, T011 | After QC T002, publish the complete native process-observation adapter and its caller qualification before native Lean T001, then reuse it for Cargo T001 after CAS T172; use the shared recorder, reader and publication interface |
| Separate `ai-review-ci` implementer, T012 | After published T002/T011 and CAS T172, co-develop the complete prepared-libtest/central feature qualification with Cargo001 T001–T004; install all real observation sources before affected use and close both owners only after their full acceptance |
| Separate `cargo` implementer, [feature001 T001–T005][cargo-tasks] | After published QC T002/T011 and CAS T172, complete T001–T004 jointly with QC T012, retaining its full producer/first-use acceptance; T005 then publishes the complete tested release before QC T005 |
| Separate contract001 T036, leaves089 T001, formal010 T014 and cas001 T160 local-adoption implementers | Adopt the exact release before their own first setup/build/check. T036 on existing T022 precedes contract001 T001/T002 and contract002 T001/T007; contract001 T003 and leaves000 T001 retain later complete harness/adapter acceptance. Formal T014 precedes its mathematical T001 and resident-producer T015. No consumer supplies the producer's fixtures |
| Separate `ai-review-ci` implementer, all T001–T012 | Complete every remaining profile and the entire original caller-tested matrix |
| Separate `ai` implementer, [feature000 T002–T003][ai-tasks] | Integrate its own recipes and finalize coherent shared delivery |
| Separate `lean-cas-dsl-leaves` implementer, [feature000 T003][leaves-tasks] | Consume the exact published capability for original FR-007 |
| Separate `lean-cas-dsl-leaf-contracts` implementer, [feature001 T035][contract-tasks] | Integrate the shared recorder and normalized publication after its existing T003 harness; preserve raw capture separately |
| Separate `cas-dsl` implementer, feature001 T056 | Integrate the completed downstream feedback work |

No producer waits for a consumer task that needs its own release. The publication
tuple is an ai contract revision, an ai-review-ci implementation revision, the
native runner/profile support matrix and the durable record/reader interface.
This planning change records work to be done; no current recorder gap is marked
implemented and ai#84 is not closed by documentation alone.

[ai-tasks]: https://github.com/dzackgarza/ai/blob/main/specs/000-feedback-loop/tasks.md
[ai-contract]: https://github.com/dzackgarza/ai/blob/05d4145/specs/000-feedback-loop/spec.md#storage-retention-coverage-and-owners
[cas-gate]: https://github.com/dzackgarza/cas-dsl/blob/main/specs/001-categorical-research-language/records/v1.18.md#t172-record-the-finished-core
[leaves-tasks]: https://github.com/dzackgarza/lean-cas-dsl-leaves/blob/main/specs/000-feedback-loop/tasks.md

[contract-tasks]: https://github.com/dzackgarza/lean-cas-dsl-leaf-contracts/blob/main/specs/001-released-contract-v2/tasks.md

[native-tasks]: https://github.com/dzackgarza/lean4/blob/cas-native-build-observations/specs/001-native-build-observations/tasks.md
[cargo-tasks]: https://github.com/dzackgarza/cargo/blob/cas-native-build-observations/specs/001-native-build-observations/tasks.md

## Assumptions

- Developers and agents continue to use the existing focused and private hook/CI entry points. Environment installation and invalidated preparation remain explicit private operations.
- The existing 60-second focused bound and native failure/selection behavior remain unchanged. The additional work records and publishes the exercised operations; it does not introduce a product performance target.
- The shared repository-carried durability requirement resolves the direction of ai#84; the issue stays open until implementation and complete caller evidence satisfy it.
- Each receiving repository has its own implementation assignment and publishes the compatible prerequisite before its named consumer uses it. This specification does not claim those future implementations exist.

[timing-policy]: https://github.com/dzackgarza/ai/blob/4b9bf5d0af3ca6d77222e02da764310af11bd40a/spec-kit/workflows/README.md#constitution-defaults
