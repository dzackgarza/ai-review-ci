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

3. The existing T011 identity control distinguishes different original scripts/binary-handler inputs reached through the same descriptor with otherwise equal requested name, interpreter, arguments and environment. It verifies all ordered file roles and their actual versions, including interpreter chains and failed loader attempts.
4. The existing T011 failure control retains the independently known attempted argv/environment and actual failure outcome of an unsuccessful exec, with no fabricated committed image or environment. Successful cases compare attempted and committed vectors separately.
5. The existing T011 identity controls admit genuine native PID/pointer reuse as distinct occurrences, preserve nonleader-exec continuity and the former leader's separate exit, and reject logical aliasing or duplicate terminals. Delaying only the reader changes neither native intervals nor identity.
6. The existing T011 outliving-descendant control ends the root while an owned grandchild remains active; complete history becomes admissible only after that owned tree terminates and its observations drain. Loss, failed capture or sink failure rejects completeness while retaining the actual native outcome.

### Edge Cases

- Two dirty input states at the same base revision remain distinguishable, as do concurrent invocations and repeated execution of the same operation.
- An interrupted operation can retain a start without a finish. The history does not invent an end time, successful outcome or zero duration.
- Cached/replayed work, conditionally skipped preparation and actual new execution remain distinct. Parallel child durations are not summed and presented as the parent's elapsed duration.
- A recording or publication failure preserves the actual native outcome separately and fails complete-history acceptance; existing hook record-failure behavior remains binding.
- A finite publication cut includes every finalized exercised event through that cut. Later hook events remain durable pending history, and legacy records retain only context that was actually recorded.

## Requirements

- **FR-001** `just --list` MUST expose only focused checks; `test-file` is the only public test recipe. *Current state: met.*
- **FR-002** Focused and hook recipes MUST NOT install, synchronize or build; preparation runs in a private recipe. *Current state: met — `test-file` performs no install; the only preparation path is `install-global-hooks`/`install-repo-hooks`, which also install hooks.*
- **FR-003** Focused runs MUST reject directories, invalid selectors and zero-test selections, kill the owned process group on timeout (exit 124), and log the exact command, working directory, bound, exit status and elapsed time. *Current state: met (README).*
- **FR-004** Each focused, hook and CI record MUST identify the tested revision. *Current state: partially met — pytest-history session records carry the commit (a dirty session records its base HEAD); focused-run logs and `hooks.jsonl` records do not carry the revision.*
- **FR-005** Timing history MUST satisfy the shared repository-carried timing contract in [ai feature000](https://github.com/dzackgarza/ai/blob/main/specs/000-feedback-loop/spec.md#timing-history-completion-and-owner-dependencies). *Current state: conflict — README *Pytest timing history* keeps timing out of Git ("timings are observations of executions, not source files"), while the global default says to ship timing history with the repository; the decision is open in [dzackgarza/ai#84](https://github.com/dzackgarza/ai/issues/84).*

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
  Missing child records MUST be diagnosed without inventing durations.
  Each native exec attempt MUST retain its distinct task/attempt occurrence,
  requested invocation and cwd context, exact ordered attempted argument vector,
  separately labelled complete attempted-environment fingerprint and actual
  native success or failure outcome. A successful exec MUST additionally retain
  the separately labelled kernel-committed argument vector and effective
  environment fingerprint; attempted inputs MUST NOT substitute for committed
  inputs. Failed attempts MUST retain their actual inputs and error without
  inventing a successful image or committed environment. Raw environment values
  MUST NOT enter published records or diagnostic output.
  For the selected T011 domain, each attempt MUST retain distinct, ordered
  original and intermediate binary-handler file inputs, kernel-opened interpreter
  file inputs and, on success, the final resolved executable image. Each actual
  file/input role MUST retain its observed identity/version association with that
  same attempt, separately from requested names, descriptors, argv and environment.
  Earlier file inputs of a failed loader attempt remain attempted inputs.
  Concurrent invocations MUST retain their own inputs and intervals. Legitimate
  native PID or pointer reuse MUST produce distinct new occurrences; mistaken
  logical-occurrence reuse, aliasing or duplicate terminal observations MUST
  reject complete-history acceptance. A root and its descendants MUST remain
  associated with the actual command even if they finish before launch returns.
  Nonleader exec MUST preserve the original executing task and continuous process
  occurrences despite native PID and birth-time changes, retaining the old
  leader's separate terminal event. Missing admission or transitions, incomplete
  observer readiness, unreadable/truncated/over-capacity captures, native loss
  and failed delivery MUST reject complete-history acceptance.
  Process completion MUST use the actual whole-process disposition rather than
  an individual thread's exit. Observation MUST continue after root exit while
  owned descendants remain alive; complete-history acceptance requires the
  completed owned-tree observations and their checked drainage through the
  declared finite cut. Root completion alone MUST NOT close that history.
  Delayed record receipt MUST NOT alter native lifetimes or occurrence identity.
- **FR-008** Published history MUST be tracked under `records/timing/` in the
  caller repository. Existing Git-common-directory/live JSONL records may be
  pending storage and CI artifacts may be transport, but ignored directories
  and 90-day artifact retention MUST NOT be the sole retained history.
  Normal authorized workflow publication carries the records at its declared
  evidence cut; recorders do not commit, push, rerun tests or operate an archive
  service. Later publication-hook records remain durable pending history for
  the next publication.
- **FR-009** Recording MUST preserve the actual caller root (`-d .`), native
  status, selectors, process bounds and hook/CI tiers. No consumer suppression,
  local replacement implementation, new performance threshold or new install in
  a focused/hook tier is introduced.
- **FR-010** Fresh-checkout and fixture-caller acceptance MUST cover all existing
  central profiles, live focused/hook/CI/acceptance paths, and test/build/setup/
  construction/nested work. A finite evidence cut MUST contain every exercised
  event in the fixture, including failed, interrupted and concurrent runs.

- **FR-011** When a feedback loop becomes slow, use its retained measurements to build the existing triage table before optimizing: operation, cost per call, actual multiplicative factors, aggregate cost, priority, proposed remedy and remaining measured cost. Account for calls, examples, fixtures and repetitions; address measured dominant or compounding costs and compare the same relevant workload after the repair. This carries forward the [standing timing-triage policy][timing-policy] and adds no new runtime threshold.

### Key Entities

- **Feedback run:** one focused, hook, CI or explicitly prepared invocation, with its caller, source/input and environment context and actual native outcome.
- **Work observation:** an actual test, build, preparation or computation occurrence, its run/parent/child identity, native operation, measured lifetime and result or interruption.
- **Publication cut:** the finite boundary through which finalized records are carried by an authorized repository publication; later events remain durable pending work.
- **Compatible publication tuple:** the shared policy, recorder/reader revision, native profile support and record interface that producers and consumers actually use together.

## Success Criteria

- **SC-001** A central-recipe change is checked by one fixture-caller test in under 60 s without installs.
- **SC-002** FR-004 and FR-005 are met by the actual shared implementation and its complete caller/fresh-checkout evidence; deciding ai#84 or documenting a plan alone does not establish them.

- **SC-003** A contributor in a fresh checkout can recover and compare every required finalized observation from the published fixture runs, with source/input/environment identity and actual native outcomes.
- **SC-004** The complete caller matrix distinguishes actual execution, prepared reuse, interruption and recording failure without changing native selectors, capture, process bounds or hook/CI tiers.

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
complete T011 precedes native Lean bootstrap; Cargo and the resulting Rust/full-profile closure follow T172.
T009, after T001/T002/T003/T006/T008, supplies the complete shared publication
interface and selected Lean/Lake plus Python/Sage/libgap coverage before the first
core feedback invocation. Contract001 T036 owns actual local adoption on its
already compatible T022 baseline before its own setup/build/check and before
contract001 T001/T002 or contract002 T001/T007. Leaves089 T001, formal010 T001
and cas001 T160 own their first local native-check adoption before their first
invocation; contract001 T003 and leaves000 T001 retain their later full integration. Coverage includes preparation, peer/kernel build,
fixtures, constructors/maps, returned-map continuations and nested service work.
QC T002 publishes its complete common recording/reading/durable-publication base
independently of profile adapters; the separate native source bootstrap consumes it.
Producer fixtures use actual native operations independently of future core implementations. T010 retains all T001–T009, T011 and the complete profile matrix;
unselected Bun/Rust/docs-only adapters do not block T009 or the core mechanism.

| Owner | Responsibility |
| --- | --- |
| Separate `ai` implementer, [feature000 T001][ai-tasks] | Publish the shared contract consumed here |
| Separate `ai-review-ci` implementer, T001/T002/T003/T006/T008/T009 | Publish the complete shared durability mechanism and actual first-core profile capability |
| Separate `lean4` implementer, [feature001 T001–T007][native-tasks] | Consume the independently published QC T002 base and complete T011 observer, perform the supported recorded source bootstrap and publish the complete tested native observation interface/archive before QC T006; T008 qualifies notebook compiler lines before their own uses |
| Separate `ai-review-ci` implementer, T011 | After QC T002, publish the complete native process-observation adapter and its caller qualification before native Lean T001, then reuse it for Cargo T001 after CAS T172; use the shared recorder, reader and publication interface |
| Separate `cargo` implementer, [feature001 T001–T005][cargo-tasks] | Start after QC T002, T011 and CAS T172; publish its complete tested native lifecycle/delivery release before QC T005 |
| Separate contract001 T036, leaves089 T001, formal010 T001 and cas001 T160 local-adoption implementers | Adopt the exact release before their own first setup/build/check. T036 on existing T022 precedes contract001 T001/T002 and contract002 T001/T007; contract001 T003 and leaves000 T001 retain later complete harness/adapter acceptance. No consumer supplies the producer's fixtures |
| Separate `ai-review-ci` implementer, all T001–T011 | Complete every remaining profile and the entire original caller-tested matrix |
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
[cas-gate]: https://github.com/dzackgarza/cas-dsl/blob/main/specs/001-categorical-research-language/tasks.md#core-transport-gate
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
