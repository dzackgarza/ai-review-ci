# Implementation Plan: Shared timing implementation
**Feature**: `specs/000-feedback-loop`

**Status**: Planned; current recorder gaps remain open.

**Scope**: Existing FR-004–FR-005 and complete shared FR-006–FR-013, resolving
ai#84 through the existing timing owner. This is not a second feedback spec.

## Technical Context

Python and the existing native profile runtimes remain the implementation languages; exact versions are the prepared project/profile tuples fixed in research.md and the receiving owners. Dependencies reuse the established OpenTelemetry Python SDK, each native runner and the selected unmodified strace6.8 adapter for T011. Storage remains one run-owned JSONL file plus ordinary tracked publication. Tests use the existing fixture-caller pytest owners and native profile conformance. The actual prepared Linux/strace/Python tuple is explicitly qualified by T011; this adds no unsupported-platform coverage claim. No new performance, load or scale target is stated; preserve the existing focused bound and gate tiers.

## Constitution Check

Before and after design, R1 is preserved by completing the requested behavior without adding stabilization work. R2/R3/R4 retain the central owner and thin consumers with no silencing or relaxed gate. R5 keeps installation/preparation out of focused/commit/push tiers and preserves native outcomes. R6 uses independent real caller fixtures. R7/R8 ground external-framework and source claims in the actual owners. R9 reuses standard SDK/native observation and analysis tools. E2 keeps feature000 the sole timing specification; feature002 links to its canonical contract. No constitution exception is required.

## Existing design artifacts

The shared data contract belongs to ai feature000 T001; this specification's Key Entities and this plan's Record and publication model give its local use. The public consumer contract remains specs/002-qc-contract/spec.md. Existing README focused/history instructions and each task's actual focused route form the validation guide. Extend these existing owners; no duplicate interface, model registry or second feedback specification is created.

## Entry and completion order

Require the separate ai worker's complete [feature000 T001][ai-tasks] contract.
Implement the shared context and actual Python/Sage/libgap, Lean/Lake and hook/focused
paths in T001/T002/T003/T006/T008, then publish T009's complete shared durability
interface and tested current-core profile/work-kind matrix. Contract001 T036
adopts it on the existing compatible T022 baseline before its own first setup/check
and before contract001 T001/T002 or contract002 T001/T007. Leaves089 T001,
formal010 T014 (before mathematical T001) and cas001 T160 own their actual first local native-check adoption.
Contract001 T003 reuses T036 after core002 T007; leaves000 T001 completes its adapter
after the first compatible089 T001 port. Neither supplies T009 producer fixtures. Preparation, build, fixtures, constructors,
returned-map continuations and nested native service work are included from the start.

Every producer required for T009 precedes [cas-dsl T172][cas-gate]. Existing independent native
fixture callers prove the producer without requiring the future CAS, contract or leaf
implementation. T004/T005/T007 then complete the remaining native profiles using the
same published interface. Complete T011 precedes native Lean T001; after T172,
complete QC T012 and Cargo T001–T004 qualify jointly, then Cargo T005 publication and QC T005 follow,
so T010 follows that gate while still requiring all T001–T009, T011/T012 and the full original
acceptance matrix. Publish its complete tuple before ai T002–T003, leaves000 T003
and contract [feature001 T035][contract-tasks] consume that full followthrough;
contract T035 also uses its existing T003 first-core harness under the sole contract
feedback specification. No producer waits for its downstream consumer.

## Existing implementation to extend

| Surface | Existing owner paths | Required completion |
| --- | --- | --- |
| Pytest events/history | `tool-artifacts/pytest_plugins/qc_test_history.py`, `tool-artifacts/scripts/pytest_history.py` | Preserve started/finished/interrupted semantics; retain phase, fixture and nested work rather than only an accumulated test duration |
| Focused and hook runs | `src/ai_review_ci/focused_test.py` via `scripts/test-focus.py`, `scripts/hook-timing.py`, `repo-hooks/hook-timing.sh` | Shared run/revision/environment/input context and durable publication, preserving native status and bounds |
| Central recipe execution | `justfiles/*.just`, `scripts/ci-triage.py`, `ci/runner.just` | Native profile reports plus build/setup/construction/nested events from the actual caller root |
| CI and acceptance | `.github/workflows/_qc.yml`, `.github/workflows/_acceptance.yml`, existing templates | Deliver completed/interrupted records to normal repository publication; artifact expiry no longer defines retention |
| Behavioral proof | `tests/test_python_gate_history.py`, `tests/test_hook_timing.py`, `tests/test_focused_test.py`, `tests/test_development_tiers.py`, canonical fixture callers | Demonstrate complete caller records, native outcomes, cross-run comparison and fresh-checkout durability |

Extend/reuse those owners. Shared record production and reading belong here;
consumers retain thin delegations. A general archive service, new runner,
database, dashboard or separately managed retention subsystem is outside this
work. Use native runner reports/events; do not install pytest for Lean, Rust or
Bun merely to obtain timing. Setup/build work stays at its existing preparation
or CI boundary, never in focused or hook tiers.

## Concrete native producers and bootstrap

T002 first publishes the complete common command/native-event recorder, context,
reader and ordinary durable publication interface independently of T003/T006/T009. Its same pending-history reader/writer can own
a run beyond native caller return; the consumer neither replaces that owner nor
adds a recording store. The separately allocated [lean4 feature001 implementer][native-tasks] consumes that
base and complete QC T011 for the supported non-Lake T001 bootstrap. Native T011 then publishes the complete tag-policy producer before T002–T005
form one complete assignable producer unit at actual execution, monitor and action
owners; every Lake/TOML/focused entry requires the combined candidate. No constituent
child completes before that combined acceptance. T006 proves native controls; T007 publishes its
exact tested source/interface/tag/archive through its qualified recorded Linux construction and packaging route, independently of later Cargo or additional-platform producers. The maintained fork is based on
97c12b4b3a30da846df0acb6ea9bedffa21428ea; an upstream merge is not a prerequisite.

The supported CMake/Unix Make source bootstrap uses the released common lifecycle
interface with acknowledged starts at owned root/native-semantic invocations and
complete T011 asynchronous descendant observations, without per-child durable barriers, preserving compiler identity, flags,
Make jobserver descriptors and native results. Required interrupted constituent starts
cannot depend on completion-only CMake snippets or unchecked ingestion/deletion.
T011 uses standard strace6.8 -DD follow-forks at each existing native execution boundary. The shared observation adapter supplies only prepared argv/private descriptors and the common context/reader/publication interface. run_logged retains its Popen/new-session/bounded-wait/killpg/124/130/143 policy; ci-triage.run retains its subprocess.run, inherited stdin/cwd/group, no focused timeout or added cleanup, raw-15 and existing OSError-to-log/127 handling. Their actual merged native log policies are restored by the same exec-only bootstrap. One outer observer encloses a selected tree; nested entries use inherited observation context. It preserves the original root close_fds/no-native-pass_fds contract, passing only private observer descriptors and keeping observer diagnostics separate. One observer encloses the native tree; nested entries attach semantic events through the inherited common context and retain their native launchers and actual jobserver/pipe inheritance. Its single ordered relative-monotonic stream is normalized by the existing reader; native in-process work retains its own hooks. Actual command/source/target/flags/directory and selected per-child environment inputs identify the workload, including child changes before the future native producers exist; standard -v -xx decoding stays in the private pipe and only selected context fingerprints survive persistence. The private exec-only bootstrap delegates actual PATH/exec behavior to os.execvpe and restores the existing Popen signal defaults and preserves initial target-launch exceptions through a standard close-on-exec error pipe; it closes all observer-owned target-side descriptors and separates observer diagnostics while restoring the original native output policy. It adds no runner, scheduler or cancellation owner. The same T002 run-owned reader/normalizer and single JSONL writer run outside the native command group, draining trace/diagnostic channels independently. Native caller return retains its original wait/status/killpg boundary and never joins the reader. Legitimately surviving descendants remain durably pending until their actual terminal and capture closure; reader/sink failure leaves incomplete history. The parent alone decodes the bounded atomic errno record after root reap, without waiting for tracer-held error-pipe EOF; empty data never certifies target exec. The reader owns no native output/pipe endpoint and no native scheduling or cancellation. Missing or truncated relevant observations fail complete-history acceptance separately from native outcomes. The six source-fixed controls include both actual command owners and prepared EOF/GNU Make checks; real CMake/compiler builds remain in preparation/full CI. Every original Cargo jobserver build/install control remains mandatory unchanged at post-T172 Cargo T004/QC T005, and cannot become a pre-core focused prerequisite. These actual native qualifications replace the former unsupported BPF and author-added exec/loader-forensic requirements.
The source owner fixes the actual configure/compile/link/custom/nested-Make attachment
points and complete controls. No second recorder, replacement scheduler or source edit
to a bootstrap compiler supplies this boundary; an unbuilt observer is not its own input.

Native T007 precedes QC T006 and then T009. The initial original Lean4.37.0-rc2 /
Mathlib9f5e3ee2890d150b4b0cd169c90365256c03287b tuple is qualified using the supported
separate-installation interface with the released Lake and its own libraries.
If actual library/import/build controls fail, qualify and adopt the explicit affected
rebuilt tuple; version text or rewritten githashes do not establish compatibility.
After CAS T172, native T009 publishes the complete4.32 archive for Notebook001 T003 and current G12; native T010 publishes the separate4.36.0-rc2 historical archive for Notebook001 T004/T012/T014. Native T008 retains the complete historical aggregate without adding a current-G12 prerequisite.

The separately allocated [Cargo feature001 implementer][cargo-tasks] starts T001
after published QC T002/T011 and CAS T172, co-developing complete qualification with the separate QC T012 implementer. Its
complete assignable T001–T004 producer unit extends existing all-result unit lifecycle
and checked incremental delivery and proves the combined native controls. T005 then
publishes the tested source/tag/archive before QC T005. The actual source and published nightly tuple are
fixed in research.md. T011 qualifies and publishes the standard Linux descendant-process observation adapter at T002's existing command/native-event boundary. Native Lean T001 first consumes that exact prepared Linux/strace/Python/QC tuple; Cargo T001 later reuses it after CAS T172 for its ordinary source bootstrap without invented native unit identities. Cargo never waits for the later QC T005 profile consumer.

After T172, T012 extends the existing public focused entry with the concrete prepared-libtest execution and validation-only spellings in feature002 and tasks.md. A privately rustc-prepared fixture qualifies the exact-case/native-JSON route without requiring Cargo's future producer. Public and private execution attach the native stream to the existing T002 reader before invocation; it retains dispatch, actual native case exec_time separately from suite duration, native outcomes and real owned fixture/nested observations from first use. The same decoder serves live normalization and pure report validation; report-only launches/prepares nothing and never creates or duplicates history. Existing private full acceptance retains its policy, budget, native concurrency and every case; exact-one validation applies to designated single-case controls. The independent fixture qualifies this interface before actual Cargo use. Within the coupled qualification, Cargo T001 installs its real macro/test-support and native producer sources before the first affected case, including HTTP coverage and C01; the actual reader retains their first-use observations. Public execution retains its lock/output/status/history and verifies the prepared executable digest. All jobserver build/install controls stay post-core. No new reader, dispatcher, store, registry, tracing framework or test runner is introduced.
The complete coupled T012/Cargo T001–T004 qualification preserves central source-valid Rust feature coverage and the entire upstream native matrix as distinct obligations. At the existing private test/Clippy/CI owners, the pinned Linux Cargo root has two source-qualified maximal closures: default/Curl with all-static,jemalloc,openssl-src; and package-only no-default Reqwest with the same additive/implicit features. Actual resolved features must exclude gix curl in the latter, because the source gives Curl precedence under combined selection. Every original discovered manifest, native/default/workspace/package/unstable/schema/wasm job, all-targets/deny-warnings and remaining QC check stays required. Other compatible callers retain all-features. Eligibility follows actual relevant source/manifest/lock/target/native-policy/compiler inputs, never consumer settings; drift and genuine failures cannot select reduced coverage. Actual affected-source HTTP execution, compiled feature assertions, build identities and real feature-gated native failures qualify the actual instrumented tuple after its required live/helper/native sources exist. Separate owners close complete T012 and Cargo T001–T004 together only after all existing acceptance; Cargo T005 publication and later QC T005 then follow. Preserve native target predicates and override provenance. The primary producer/harness/archive remains default/Curl; alternative artifacts retain their own tuples. No consumer exception, fallback, registry, dispatcher, new runner or exhaustive powerset is introduced. Complete acceptance is FR-013 and research.md's exact source-backed matrix.

T004 keeps every actual installed Bun/Vitest/Mocha/Playwright/Node runner and uses
the native worker/report boundaries selected in research.md, with standard tracing at
actual owned preparation/fixture/public-operation bodies. T005 preserves native
Cargo/libtest/rustdoc and expected-panic/ignored/doctest semantics. T007 records actual
delegated Check.command and explicit preparation phases. Parent message arrival,
aggregate profiles and sampled output cannot supply required execution measurements.

## Record and publication model

Use the source comparison and selected boundary in [research.md](research.md):
native event surfaces plus standard OpenTelemetry context/SDK at Python-owned
execution, adapted to the existing JSONL producer/reader. Declare and prepare the
central dependencies before focused/hook use; do not add a custom parent stack,
collector or second store. Native contexts and actual execution events are distinct:
SDK context does not automatically observe fixtures, collection, engine calls or
compiler jobs. Durable start/interruption records remain required even when a
span never ends; sampling or exporter loss cannot establish complete coverage.

One run owns one JSONL history file. Its events identify parent/child work,
caller/source revision and dirty input state, environment/tool versions, actual
operation and input, measured duration and result. Started but unfinished work
is retained as genuinely interrupted or legitimately pending/open according to actual capture state; missing finish alone does not prove interruption, and no zero duration is invented. A surrounding
command timer coexists with individually exercised native steps and does not
stand in for missing fixture/construction or nested work. Preserve per-phase
pytest observations and actual shared-fixture execution, pre-pytest Sage import
and collection, focused-run plugin loading, and fresh native build action versus
cache reuse/replayed logs. Aggregated or sampled native profiles must not be
relabeled as individual operation measurements.

Coverage follows actual tests, build steps and instrumented public/nested
feedback computations. It does not require tracing every runtime function or
machine instruction. Each required executed boundary must have its own actual
observations; sampling an engine or timing only a parent cannot stand in for it.

The same existing positional reader at caller records/timing discovers both local live/pending observations and retained published history. Two ordinary runs with distinct source/input revisions are comparable before the next publication without rerun, manual archive or forced publication. Stable run/event identities preserve that view exactly once through normal publication and fresh checkout. Live stores reuse current run/Git-common-directory locations. Finalized history
ships in the caller's tracked `records/timing/` through existing authorized
workflow publication, with a declared evidence cut and later hook observations
pending for the next publication. T002's finalization interface (FR-008) moves
the finalized runs of every pending store of the clone at the cut and stages
nothing. In a repository with `speckit.nativeGit` the publication is ai
feature000 T004's native checkpoint, which calls that interface and stages the
records with the submitted paths; T009 consumes it through T014 and wires its
own publication only in other repositories. CI artifacts transfer records into that
publication; no 90-day-only history, autonomous recorder commits or rerunning
tests to publish observations. Concurrent runs use distinct files and preserve
their own caller inputs. Existing history remains readable as legacy evidence
with its actual missing context, never retroactively upgraded measurements.

## Outcomes

| Outcome | Tasks | What the user can verify |
| --- | --- | --- |
| v1.1 Record and read a complete command history | T001, T002, T018 | The common recorder, context and reader preserve feedback evidence through publication. |
| v1.2 Observe an entire native process tree through interruption | T011 | The observer reports descendants, commands, inputs, clocks and results even when a native build is interrupted. |
| v1.3 Recover the first real Lean and Sage runs in a fresh checkout | T013, T003, T006, T014, T008, T009 | The same history reader accounts for every selected core operation from its first invocation, including preparation and nested calls. |
| v1.4 Follow a test through every supported feedback profile | T015, T012, T016, T017, T004, T005, T007, T010 | The history covers the full profile matrix, including native libtest, Bun, mixed builds, configuration and tooling. |

## Work and dependencies

| Capability or input | Tasks | Complete result |
| --- | --- | --- |
| Complete common base | T001–T002 | Fixed complete acceptance matrix and independent common-interface controls; published recorder/context/reader/durable-publication interface |
| Native process observer | Complete T011, after published T002 and before native Lean T001 | Actual descendant observation clocks/results/commands and relevant native input context, interruption controls and tested publication; Cargo reuses it after T172 |
| Python/Sage events | T003, after T002 | Actual preparation, fixtures, construction and nested libgap work |
| Native Lean release and integration | T013 routes Lean001 T001–T007 after T002/T011; QC T006 consumes its T007 release | Supported recorded bootstrap, tested native observer/archive and compatible actual consumer tuple |
| First-core durable release | T014 routes ai T004 after T002; T008–T009 | Actual focused/hook/CI paths and every current-core constituent event survive normal publication and fresh checkout before first core feedback |
| Prepared native libtest | T015 routes CAS T172 after T009; T012 with T016 (Cargo001 T001–T004), jointly qualified after published T002/T011 and T015; T017 routes Cargo001 T005 | Separate owners supply real ingress/helper/native sources before use and close only after full original acceptance; native T005 publication then QC T005 follow |
| Remaining profile coverage | T004, T005, T007 | Complete Bun/Playwright, Rust, docs/config and QC tooling work, including preparation/nested execution, through the same shared publication interface |
| Full caller release | T010, after all T001–T009 and T011/T012 | Every original profile/work-kind assertion passes; complete tuple supplied to full downstream integrations |

These are components of one complete existing requirement. T010 cannot close on
pytest-only, parent-only or artifact-only coverage. The separate ai, leaf and
contract workers receive the actual full support matrix, revision and public command/API;
they do not receive permission to silently omit unfinished profiles.

[cas-gate]: https://github.com/dzackgarza/cas-dsl/blob/main/specs/001-categorical-research-language/records/v1.18.md#t172-record-the-finished-core
[ai-tasks]: https://github.com/dzackgarza/ai/blob/main/specs/000-feedback-loop/tasks.md

The [checked dependency graph](https://github.com/dzackgarza/ai/blob/main/specs/000-feedback-loop/timing-dependencies.dot) records the exact owner-task prerequisites. The existing Spec Kit task files remain the allocation and completion authority.

[contract-tasks]: https://github.com/dzackgarza/lean-cas-dsl-leaf-contracts/blob/main/specs/001-released-contract-v2/tasks.md

[native-tasks]: https://github.com/dzackgarza/lean4/blob/cas-native-build-observations/specs/001-native-build-observations/tasks.md
[cargo-tasks]: https://github.com/dzackgarza/cargo/blob/cas-native-build-observations/specs/001-native-build-observations/tasks.md

## Acceptance by unit

Apply the focused controls below as well as the repository checks. The unit numbers identify the original records. Work on a shared outcome stays together through acceptance.

### 1: T001, T002

The whole current profile matrix is specified, actual first-core counterexamples are reproduced, and the complete common command/native-event recorder, context, reader and ordinary durable publication interface passes its independent base acceptance and is published before any dependent native source bootstrap.

### 2: T018

The Lean/Lake and Python/Sage core-path counterexamples of T001 run on prepared runtimes and fail for the actual missing behavior; the T001 focused case is shown red against the pre-T002 implementation; every Unit 1 acceptance command is recorded durably with its selector, result, log and revision; a failed worktree listing fails publication.

### 3: T011

The complete native owned-tree lifecycle and publication pass all six fixed controls before the separate Lean source bootstrap consumes this adapter; Cargo consumes the same release after CAS T172.

### 4: T013

The tested native Lean feature001 T007 interface/source/tag/archive release is published on the dzackgarza/lean4 `cas-native-build-observations` branch, and its revision is this task's evidence.

A separate implementer in [dzackgarza/lean4 feature001][native-tasks] completes T001–T007/T011 from upstream97c12b4b3a30da846df0acb6ea9bedffa21428ea. Native T001 consumes the complete independently published QC T002 base and QC T011 observer for the supported non-Lake CMake/Unix Make OFF bootstrap. Native T011 publishes the complete tag-policy producer before native T002–T005, which are one complete assignable producer unit with combined acceptance before any Lake invocation, including workspace-free TOML lake env or a focused wrapper. T006 qualifies the complete candidate; T007 publishes its tested interface/source/tag/archive before QC T006. The initial qualified compiler is Lean4.37.0-rc2 with Mathlib9f5e3ee2890d150b4b0cd169c90365256c03287b. After CAS T172, native T009 supplies the complete4.32 archive to Notebook001 T003 and hence the exact current G12 closure. Native T010 supplies the separate4.36.0-rc2 historical Notebook001 T004/T012/T014 branch. Native T008 retains complete historical aggregate acceptance without becoming an extra current-G12 or initial-core prerequisite. QC consumes that real release and does not edit an installed toolchain.

### 5: T003

Real Python/Sage/libgap preparation, fixtures, construction and nested native calls satisfy the complete T001 contract through the independently published T002 base.

### 6: T006

Actual Lean/Lake preparation, build, check and nested computation events preserve their complete native outcomes and shared context.

### 7: T014

ai feature000 T004, the native-checkpoint publication that consumes this feature's published T002 finalization interface, is on ai main, and its revision is this task's evidence.

### 8: T008, T009

The exact shared recorder/reader/publication release covers all actual selected core work from its first invocation and survives fresh checkout; every original full-profile obligation remains due at T010.

### 9: T015

cas-dsl feature001 T172, the core transport gate, is complete on cas-dsl main, and its revision is this task's evidence.

### 10: T012, T016

The existing public focused entry executes exactly one prepared native libtest case. Both public and private execution attach native sources before invocation and retain actual first-use case/fixture/nested observations through the existing reader. The same pure report validator supplies private exact-case checks without changing that owner's execution policy or writing history. After published T002/T011 and CAS T172, separately allocated QC and Cargo implementers co-develop this complete T012 with the existing Cargo feature001 T001–T004 aggregate. Install all real ingress, normalization, test-support/nested hooks and native producer sources before the first affected Cargo invocation. Close both owners only after all of their existing acceptance succeeds; Cargo T005 publication then precedes QC T005.

### 11: T017

The tested native Cargo feature001 T005 release is published on the dzackgarza/cargo `cas-native-build-observations` branch, and its revision is this task's evidence.

### 12: T004, T005, T007

Every remaining current native profile and actual preparation/build/construction/nested path satisfies the complete record contract and consumes the same publication interface.

### 13: T010

The entire original profile/work-kind matrix passes independent acceptance and is published for the full downstream integrations.

[ai-contract]: https://github.com/dzackgarza/ai/blob/05d4145/specs/000-feedback-loop/spec.md#storage-retention-coverage-and-owners
