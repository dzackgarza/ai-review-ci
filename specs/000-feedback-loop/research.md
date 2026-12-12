# Design basis: the existing shared timing implementation

## Source evidence

The inspected QC baseline is `c93e0e6714d40037ee617af5a91a52df4f510927`.
README *Pytest timing history* instructs callers to keep records out of Git in
ignored `.ai-review-ci/*/pytest-history/` directories and CI artifacts with a
requested 90-day lifetime. The global ai *Timing history* default requires the
full feedback computation history to ship durably with the repository. This
actual conflict is [ai#84][issue]; local feature000 FR-004/FR-005 records it and
missing revision context. Constitution E2 makes feature000 the single timing
specification, so this work extends it rather than creating another feature.
The public consumer contract in feature002 links to that canonical timing owner;
it does not duplicate the timing requirements.

| Source owner | Current behavior relevant to the assignment |
| --- | --- |
| `tool-artifacts/pytest_plugins/qc_test_history.py` | Starts one JSONL file per run; records session/commit/dirty state, started test IDs, summed setup/call/teardown time and final status |
| `tool-artifacts/scripts/pytest_history.py` | Reads actual run files, compares matching node IDs, shows unfinished tests and interrupted runs |
| `scripts/hook-timing.py` | Appends hook time/result/worktree to Git-common-directory `hooks.jsonl`; no tested revision field |
| `scripts/test-focus.py` and native reports | Existing focused run boundary, log/status/bound and native JUnit |
| `justfiles/*.just`, `scripts/ci-triage.py`, `ci/runner.just` | Central caller execution and actual profile/tier ownership |
| `.github/workflows/_qc.yml`, `_acceptance.yml` | Existing CI and Sage acceptance artifact transfer |

Source inspection identifies the implementation work; no new runtime claim or
passing repaired test is asserted by this planning artifact. The separate
future QC implementer must first reproduce the missing behavior on fixture
callers, as constitution R6 requires.

## Constituent observations and their real owners

The following comparison uses the captured QC commit above, not an assumed
capability of a test wrapper. Each producer keeps its native outcome and existing
caller-root behavior. These observations determine the implementation obligations;
they are not completed measurements of the future recorder.

| Existing owner and source | Observation already available | Missing behavior and chosen integration |
| --- | --- | --- |
| [Pytest history plugin][pytest-owner] and [pytest protocol/fixture hooks][pytest-api] | The plugin receives each `TestReport.when` and `duration`, but currently sums setup/call/teardown. Pytest exposes actual fixture setup separately. | Keep the three phases and fixture executions distinct. Shared fixtures are observed once when executed, with references from their actual consumers; cached reuse is not a second construction. Observe actual finalizer execution at its owning boundary: the post-finalizer notification alone cannot give its start or duration. Preserve collection, exceptions and selectors. |
| [Sage recipes][sage-owner] and [Sage collection implementation][sage-collector] | The recipe imports `sage.all` before starting pytest. The collector preparses, compiles and executes each module during collection; cached rewritten bytecode does not cache module execution. | Establish run context before engine import/collection. Observe those real preparation/collection operations and nested Python/Sage/libgap calls; per-test reports cannot cover work that preceded them. Reused bytecode and newly executed module bodies remain distinguishable. |
| [Actual focused runner][focused-owner] | `run_logged` owns subprocess creation, monotonic whole-process timing, group cleanup and exit status. The runner consumes native JUnit; its pytest command does not load `qc_test_history`. `scripts/test-focus.py` only imports this module. | T008 integrates the recorder and prepared pytest plugin at this actual owner, propagates context to the selected child, and preserves native limits, locks and status. One outer duration or a JUnit count does not establish fixture or nested measurements. |
| [Lean profile][lean-owner] and pinned [Lake build implementation][lake-common] | The recipe runs cache preparation and `lake build`. In Lean `v4.37.0-rc2`, `buildAction` measures fresh work with a monotonic clock, including failure cleanup. `SavedTrace` separately marks replay/reuse and can replay earlier logs without rebuilding. | T006 consumes actual fresh-job measurements and action identity, not textual replay as new work. It records actual cache/preparation actions separately. The old `.trace` schema contains dependency/output/log metadata, not a complete current-run timing history. Machine-readable integration remains real work at the native operation boundary. |
| [CI triage][triage-owner] and [CI preparation recipes][ci-owner] | `Check.command` preserves caller `-d .`; `run` retains command, result and logs but no per-check elapsed interval. Preparation uses the selected native tools. | Add shared context and actual operation observations at execution. Keep invalidated preparation outside focused/hook tiers, but record it when explicitly performed. Reuse existing CI transport and the same publication rule. |

Sage documents Python and C-level profiling as different observation surfaces.
Its Python profile is not evidence of individual inner C/GAP operations. GAP's
function profiler provides call counts and aggregate self/child time; its native
line profiler can collect a full trace, while nonzero resolution samples. These
are useful native sources, but aggregate or sampled summaries cannot be relabelled
as each required invocation. T003 must retain the real nested operation boundaries
through the existing libgap library call path and use native observations where
needed to cover that work; it must not rerun computations to create history.
See the official [Sage profiling guide][sage-profile], [libgap interface][libgap]
and [GAP timing/profiling reference][gap-profile].

### Pinned Lean/Lake observation limits

At Lean commit `97c12b4b3a30da846df0acb6ea9bedffa21428ea`
(`v4.37.0-rc2`), [registration][lake-register] queues the original job but
returns a renewed result whose local action, log and build time are reset.
[Job.wait][lake-job] retains the actual result/state only when the caller holds
the original job. The ordinary [monitor][lake-run] drains the registration queue
and filters/formats its displayed reports; an additional unsynchronized reader
can miss jobs. There is no configured lossless report callback or complete
current-job JSON stream to invoke. T006 must implement its actual native
observation integration; neither saved logs, the final renewed job store nor
queue polling establishes that integration.

Wrapping only an outer `FetchM`/`IndexBuildFn` call does not repair this gap:
the pinned [build index][lake-index] memoizes functions whose standard module
jobs have already passed through registration/renewal, and [recursive fetches][lake-topological]
use the original recursive index. Such a wrapper can measure the requests it
actually observes; it cannot claim every inner fresh build action or recover
state already cleared by renewal.

The binding [timing requirement][timing-policy] concerns actual tests, build
steps and feedback computations, including preparation, fixtures, construction
and nested work. For this core that includes the exercised public constructor,
map, continuation and service operations. It does not require tracing every
runtime function, machine instruction or unexercised mathematical API. The
native producer must expose the required real operation boundaries and preserve
their causal identity; a whole-build timer is not a substitute for its executed
build steps.

### Selected native source-owner producer

The implementation owner is the actual maintained fork
[`dzackgarza/lean4`, feature001][native-tasks], on branch
`cas-native-build-observations`, based on exact upstream commit
`97c12b4b3a30da846df0acb6ea9bedffa21428ea`. A separate implementer completes
T001–T007 there; QC T006 only consumes its published native interface.

| Compared native integration | Decision |
| --- | --- |
| Poll the job store/registration queue or parse terminal reports | Reject: renewal loses the original state, the sole native monitor drains the queue, display filters/rounds events, and completion-only output cannot identify interrupted work. |
| Wrap FetchM or read only the existing monitor's final reports | Retain for the actual requests observed, but reject as the complete producer: recursive/indexed work and individual action starts are absent; registration can occur after execution has begun or finished. |
| Extend the existing native execution and monitor paths with an optional observation sink | Select. Keep one scheduler, memoization store and monitor. Observe the real job/action execution and original result at their existing owners; add only the public optional event/configuration/export interface needed by the adapter. |

The selected interface preserves original job identity before renewal; actual
execution starts at native sync/async/map/bind boundaries; the raw JobResult
and the monitor's fail-level disposition; and individual build, cache, fetch,
unpack and reuse decisions with their actual elapsed observations. A registration
event is not an execution start. Aggregate buildTime/maximum JobAction are not
reconstructed as an action sequence. The CLI and library entry point expose the
same observations, including optional failure, cancellation, fail-fast and
no-build behavior. Durable incremental starts plus the actual enclosing process
outcome identify interrupted unfinished work without a fabricated finish.
The native task's tests preserve the disabled-observer behavior and the existing
Workspace.runBuild/startBuild/monitorBuild/finalizeBuild path.

The native identity change also covers the actual pure fan-in and renewal
boundaries, as fixed in the [receiving source contract][native-fanin].
Optional producer/dependency references live on Job outside the resetting
JobState. Unary transformations preserve them; zipResultWith/zipWith and the
list/array/vector collection folds retain both ordered input families and roles.
Reusing one producer in two positions retains both dependencies while observing
its execution once. Pure joins retain their native Task operations; they do not
call an IO observer, become new build-body spans or sum child elapsed times.

Native T002 allocates producer identities at the existing IO context before
sync execution or async/mapM/bindM submission; T003 emits a start only at actual
body entry after the native cancellation check. Registration can attach the
caption/optional/target association after work has finished and is not a start.
Dynamic bindM children and the ensureJob producer retain their real references.
The [native build store][lean-store-native] permits racing creators; observe each
actual attempt and preserve the stored winner without merging by BuildKey or
replaying memoized work as new execution. These remain metadata and observations
on existing jobs/context/store/monitor owners, with no competing execution graph.
Native T006's real collectArray(linkObjs)/collectArray(linkLibs) link controls
cover both families, renewal, pre-registration completion, a failed input,
memoized reuse, a dynamic child, ensureJob failure and racing creators.

The receiving task sequence is concrete: T001 fixes the event and bootstrap
contract; T002 introduces the optional observer and original-job identity;
T003 covers actual execution/raw-result/monitor disposition; T004 covers actual
build/cache/fetch/unpack/reuse actions; T005 covers CLI/library parity; T006
establishes complete native controls; T007 publishes the tested source/interface
revision and native archive. T008 separately qualifies the actually required
notebook compiler lines4.32 and4.36.0-rc2 before their respective first uses. It
does not precede the initial4.37 core. Cold/warm builds, invalidation, actual
cache actions, failures, optional failures, fail-fast, no-build, interruption
and concurrent jobs are fixed native acceptance families, not future adapter
choices.

### Bootstrap, delivery and consumer compatibility

QC T002 first publishes its complete common command/native-event recorder,
context, reader and ordinary durable publication interface. Its own complete
base release does not wait for T003/T006/T009. The complete T011 observer then
publishes before native Lean T001 consumes both releases for its supported
source bootstrap; native T007 then precedes QC T006,
which precedes T009 and the first mathematical core checks. The
[shared timing graph][graph] includes this actual producer chain.

The pinned upstream build requires Unix Makefiles. Its actual
[CMake Lake target][lean-build] depends on the standard-library/shared-library
build; the old standalone Lake README names build files absent at this pin.
Native T001 selects that ordinary supported source build with USE_LAKE=OFF
and the existing release preset's LLVM=OFF initial profile. The unbuilt native
observer is not its own bootstrap prerequisite.

QC T002 acknowledges durable starts at its owned root/native-semantic invocation
boundary and retains its actual result. Complete T011 asynchronously observes
actual descendant creation, exec inputs and terminal clocks/results inside that
owned tree. It does not acknowledge a per-child record before child continuation.
Loss, interruption or delivery failure prevents complete-history acceptance while
preserving the native result and actual unmatched starts. Both releases precede
the first native source build; the unbuilt Lean observer remains unnecessary.
The first bootstrap also prepares the exact pinned native dependencies through
that same released command interface before configuration. Root CMake performs
leantar download/extraction and mimalloc FetchContent preparation in-process;
an enclosing configure record cannot supply those constituent observations.
Native T001 therefore records separate acquisition/extraction/preparation of
leantar and mimalloc, and the existing cadical source/build path, then supplies
the native LEANTAR, FETCHCONTENT_SOURCE_DIR_MIMALLOC and complete
CADICAL/CADICAL_LIB/CADICAL_INCLUDE_DIR inputs. Preserve the pinned revisions,
original native paths, cadical.mk recipe, actual compiler/cache/flags and static
archive; do not copy the build system or omit a dependency. Cold, already-prepared,
failed and interrupted acquisition/extraction/build controls must establish actual
observations and native outcomes. Reuse does not fabricate an unexecuted download.
The precise source and producer acceptance remain at [native T001][native-bootstrap],
grounded in [root CMake][lean-root-build] and [cadical.mk][lean-cadical-build].

The pinned [CMake instrumentation source][cmake-instrument-native] writes its
snippet after command return; collection ignores callback status before deleting
the snippets. It cannot provide the required interrupted constituent start or
checked ingestion. Automatic snippet queries/callbacks are excluded from the
required bootstrap path. CMake profiles/configure logs are optional diagnostics.

The [actual receiving design][native-bootstrap] consumes complete T011 for
first-configure compiler identification, direct queries, try_compile, generated
compile/link/custom commands, actual archiver/ranlib, nested Make and ccache miss
children at both selected stages. Keep CMAKE_C_COMPILER/CXX_COMPILER, compiler
launchers, LEAN_BASH, EXTRA_LEANMAKE_OPTS/SHELL/LEAN/LEANC/LEAN_AR and STAGE0_
forwarding at their ordinary native meanings; introduce no observation views.
Changing compiler identity to a wrapper can change ccache selection and hashes.
Preserve the actual compiler/cache identities, arguments, flags, stdout/stderr,
signals, recursive Make rules and jobserver descriptors. The existing observer
supplies native command evidence; an outer interval is not every child's span.

The native producer attaches the common recorder at actual CTest fixture and
case bodies and their direct focused entries, preserving native selectors,
fixture dependencies, working directory, environment and outcomes. An outer
CTest/shell interval does not replace separate compiler/execution cases in
test-pile drivers, tests/compile, header snapshots or Markdown/TOML loops.
Existing measurement helpers retain their original perf/RUSAGE, repetition and
trimming semantics. Complete T011 independently distinguishes perf startup
failure from actual target execution and records that target's actual argv and
lifetime. No recorder child enters a perf-owned target interval merely to emit a
measurement, and a perf parent span alone does not prove the target ran.

First-run order follows the actual dependency. T001 qualifies the supported
non-Lake source bootstrap and native controls. Every Lake invocation waits for
the complete native T002–T005 producer, including workspace-free `lake env` in
registered TOML cases and the configured focused-test wrapper. At the pinned
[native CLI entry][lake-cli], CliM.run discovers installations before dispatch;
`lake env` calls mkLoadConfig even without a workspace. Its [Env.compute][lake-env]
performs in-process setup and can fail on LAKE_PKG_URL_MAP before starting its
child. Process-tree observations cannot replace those semantic setup observations.
T002–T005 retain distinct implementation responsibilities within one complete
assignable producer unit: build its candidate through the ordinary OFF source
route, then run the unchanged native Lake controls against that complete candidate.
No component closes before that combined acceptance. T006 retains every registered
and direct-entry case, including TOML, package and plugin families, before T007
publication. The complete source-derived census, attachment sites and native
control selectors remain with the separate Lean owner.

The ordinary LEANC_CC configuration supplies the actual supported compiler in
[Leanc.lean][lean-leanc], using the unchanged real CMAKE_C_COMPILER. There is no
observation compiler view to embed or conceal through LEAN_CC. T007 qualifies
its actual archive outside the producing checkout, with no private recorder path
and unchanged native compiler identity and flags. QC T006 consumes only that
qualified publication; it adds no replacement compiler or test runner.

Native T001 fixes actual compiler-ID/try-compile, generated compile/link/custom,
archive and nested tool controls, including interrupted generated work, failed
recording or ingestion after a completed command, and concurrent recursive Make.
The common recorder's ordinary durable pending/publication interface retains
that first-build history for a fresh checkout. A later compiler/profile choice
must qualify its real option propagation rather than silently discard native
flags to fit the initial route.

T007 publishes a fork-owned tag/archive and exact source/interface revision;
delivery does not depend on an upstream merge. Its consumer qualification first
uses the native [separate-installation interface][lake-install]: the released
Lake with its own libraries, LAKE_OVERRIDE_LEAN=true and the explicitly selected
original LEAN_SYSROOT/LEAN. This preserves the actual compiler/Mathlib tuple if
the native library/import/build controls prove compatibility. The source-build
cost remains real; no compiler or Mathlib cache compatibility is assumed from
matching version text. If that qualification fails, the accepted release must
explicitly rebuild affected dependencies on its exact tested tuple. It must
never alter a githash, patch an installed dependency or silently reuse incompatible
oleans. QC T006 and CAS T160 record both the released Lake and actual compiler,
Mathlib and public-consumer revisions. No toolchain is installed or built by
this planning contribution.

Lean's [component profiler][lean-profile] observes explicitly wrapped work and
normally filters small individual reports; its [runtime][lean-time] aggregates
exclusive category time. [Trace instrumentation][lean-trace] observes enabled
or threshold-retained wrapped regions, with elapsed time or a separately selected
heartbeat measure. [Firefox export][lean-firefox] exports those measured regions;
it does not discover uninstrumented work. [Samply][lean-samply] uses statistical
stack samples. These mechanisms are compared as native observations at their
actual coverage, not substitutes for each required constructor, map, continuation
or nested-service invocation. Acceptance cannot assign an old duration to a
canceled job, invent an unobserved start, or treat sampled/aggregate evidence as
complete invocation history. Existing E4/#248 edit/refresh budgets and initialized
CAS warm-cell response remain distinct; no new timing threshold is added here.

The existing [Kha/lakeprof implementation][lakeprof-native] at
4b456daea316fae73974c468e52b9b1807f6007d is already used by the pinned
[Lean build benchmark][lakeprof-consumer]. Preserve its critical-path reports
and visualization. Its record path timestamps merged stdout/stderr receipt;
the parser reconstructs starts from displayed Built durations, keys nodes by
display name, and queries module dependencies afterward. It does not supply
all native outcomes, pre-registration identities, interrupted starts or actual
dynamic/pure-join input families. Those are the limited native producer gap;
reimplementing its existing analysis is unnecessary.

## Alternatives and selected implementation boundary

| Candidate | Fit to the actual gap | Decision |
| --- | --- | --- |
| Existing native reports and JSONL without context integration | Preserves existing storage and native outcomes; current test totals, hook timers and CI logs omit constituent identities and causal links. | Keep these producers/readers, but their present output alone does not satisfy the contract. |
| Native observations with OpenTelemetry context/SDK and the existing JSONL sink | Standard span context and propagation supply established parent/cross-process semantics. Native hooks still measure the actual work; the current record/publication route can carry the standard IDs. | Select this combination. Reuse the Python SDK's context/parent handling at Python-owned execution boundaries instead of inventing another parent stack. Adapt measured native events into the same AI contract and run-owned JSONL. |
| Replace storage with a collector/service or OTLP file-export stack | Adds deployment and storage outside the existing repository-carried publication path. The OTLP file-export specification is still Development; a console exporter is diagnostic output, not the required durable history. | Do not introduce a collector, service or second history store. Neither is necessary for the established context and event interfaces. |

The [OpenTelemetry trace API][otel-api] defines the context/parent relationship;
an API without an SDK can be no-op and does not instrument internal work.
The [stable non-OTLP log convention][otel-json] permits `trace_id`, `span_id` and
`trace_flags` in existing JSON records. The [Python SDK exporter/processor
interface][otel-python] supports native span handling, but its ordinary exporters
receive ended spans. Therefore the existing recorder must still preserve durable
start and actual finish/interruption observations, using the SDK context at the
real execution boundary. An unfinished operation remains unfinished; no end time
or duration is fabricated. Recording failures remain explicit in the shared
run result without changing the underlying native outcome. Sampling, queue loss,
truncation or best-effort exporter success cannot close complete-history acceptance.

This selection extends one existing recorder and reader. It does not make the
OpenTelemetry diagnostic/export format the repository's publication format or
assume an SDK is already installed. The captured [QC dependency declaration][qc-deps]
has no OpenTelemetry dependency; T002 must declare and prepare the required shared
Python dependencies in the existing environment preparation route. Focused runs
and hooks must not install them. Native Lean/other-language observations use the
same declared correlation contract and their real operation identities; this
choice does not require replacing their runners with Python or inventing a new
upstream exporter API. [OTLP file-export status][otel-file] was compared explicitly.

The shared contract remains ai feature000 and its global runbook. Finalized history
is tracked under caller `records/timing/`, with one run-owned JSONL file. Existing
live/pending stores and CI artifacts feed normal authorized workflow publication
at a recorded evidence cut. Later publication-hook events remain durable pending
records. Recorders neither commit nor rerun measured work; artifact expiry does
not provide durability. Legacy records retain only their actual recorded context.
No new performance threshold, local silencing mechanism or additional test runner
is introduced.

## Remaining native profile decisions

The actual [profile selector][triage-owner] and [focused runner][focused-owner]
delegate to Python/Sage, Lean, Bun, Vitest, Mocha, Playwright, standalone Node,
Rust, docs/configs and QC-tooling. Package scripts and every discovered Cargo
manifest remain the execution authority. T004/T005/T007 follow the complete
selected-core release T009; their completion is required by T010, not by T172.
The adapters use the shared T002 context/recorder and preserve native selectors,
parallelism, retries, timeouts, diagnostics and outcomes.

### T004: JavaScript and browser execution

The selected integration uses each actual runner's native reporter/worker hooks,
plus explicit standard tracing at fixture, preparation and nested public call
boundaries that those hooks do not expose. It does not replace a caller's runner
or infer child durations from JUnit or from parent-process message arrival.

| Actual native path | Evidence and limitation | Selected observation boundary |
| --- | --- | --- |
| Bun test | [Bun's reporter contract][bun-reporters] exposes `TestReporter.found/start/end` and lifecycle errors. JUnit is written at run end and lacks precise per-test timestamps. The inspected current documentation is for Bun 1.4.5; it does not establish those capabilities in an older caller pin. | Use native test identity/result events. The documented preload [aroundEach/aroundAll hooks][bun-hooks] establish in-worker asynchronous context and actual test/suite intervals for each executed retry. Instrument individual setup/teardown callbacks and nested public work at their actual bodies, because the outer around interval includes them all. Preserve the existing reporter and inspect the exact selected Bun version before accepting its adapter. |
| Vitest | The [reporter API][vitest-reporters] supplies module/test/hook results, but Ready and Result can reach the parent in the same microtask. Callback receipt intervals are not execution durations. The [worker extension API][vitest-worker] supplies collection/task/retry hooks and native result start/duration fields. | Extend the existing native TestRunner's observer hooks, delegating to its unchanged behavior; do not override scheduling, runTask or runSuite. Persist starts in the executing worker; use native result timing and explicit fixture/public-operation spans for finishes. onAfterTryTask alone is insufficient because it is absent when a test throws; use native result/retry and outer interruption evidence. Bind the adapter to the caller's actual installed Vitest API version. |
| Mocha | The [Runner event contract][mocha-events] provides test/hook begin/end, failure and retry. In parallel mode the [parent runner][mocha-parent] receives buffered worker events; their arrival time is not their execution time. The native [worker reporter][mocha-worker] observes those events before buffering. | Add observation to the native worker reporter through workerReporter, preserving its existing buffered result delivery, and use the same Runner events directly in serial mode. Persist the actual worker intervals and link tests/hooks/retries by native identity. Do not serialize parallel tests or replace the native runner to obtain timings. |
| Playwright | [Reporter callbacks][playwright-reporter] expose test/step begin/end. [TestStep][playwright-step] already has startTime, duration, parent, error and categories including fixture, hook and API work. | Consume the native test/step intervals and retry/worker/project identity; retain the existing reporter. Explicitly observe global setup, app preparation and exercised public work outside native steps through the same tracing context. Record interrupted starts as unfinished, not with a synthesized end. |
| Caller scripts and standalone Node | The existing Bun profile prefers test:push/test package scripts; focused Node commands need not run a test framework. Neither a package script name nor process success proves individual test execution. | Keep the exact script and process boundary, propagate the standard context to the actual delegated runner, and use that runner's adapter. Instrument preparation and exercised public operations with the standard JavaScript tracing API. Record a plain script as its actual computation rather than inventing a JUnit count or rerunning it under a new harness. |

T004's native fixtures must cover each existing branch, actual shared fixture
setup/teardown once, repeated consumers, nested calls, skipped tests, failed
setup, retries, concurrent workers and interruption. Version qualification
includes real positive/negative native event captures; a missing observer hook
is not a successful adapter. Preparation declares the selected tracing/reporting
dependencies; focused commands and hooks do not install them.

### T005: Rust execution and its actual native producer

The [actual Rust recipe][rust-owner] preserves every discovered manifest and
the caller's build arguments; its test command selects `--all-features`.
Stable Cargo's compiler-artifact/fresh and build-script-executed JSON does not
provide all native case and failed-unit timing: cached build-script output can
produce the latter message without executing a script. A compiler wrapper
misses build scripts and tests, while Cargo's HTML timing is a human report.
Standard tracing observes instrumented bodies but does not own libtest's
expected-panic classification or rustdoc's compilation-only cases. These are
rejected as substitutes for the required native semantics.

Select the actually published `nightly-2026-12-12-x86_64-unknown-linux-gnu`
tuple, subject to explicit caller compatibility and adoption in T005:
Rust `cb1dc3302d6e598161c726988f4a6257fe5f2a74`, Cargo
`7eba9fe95aa9abbde5f1b15cdb27cc7e7e8d6e4e`. The official channel manifest
dated2026-12-12 has SHA256
`1c5410914aad8fa1cd74a24f70a5faaae60d6acae243bb35b60609d934824863`;
only metadata was inspected, with no toolchain installed or caller pin changed.
Keep native Cargo/libtest/rustdoc. Use Cargo's native build-analysis JSONL,
libtest JSON with `--report-time` (never a new `--ensure-time` failure rule),
and standard `tracing`/`tracing-subscriber` spans at actual owned fixture,
preparation, body and public nested-operation boundaries. The initial manifest
inventory identifies custom `harness = false` targets before applying any
libtest-specific arguments; native filters, concurrency and outcomes remain.

At the [pinned Rust source][rust-native], JSON `started` renders `TeWait`
before `run_test`: label it dispatch. The separately measured `exec_time`
surrounds the runnable/caught panic; native `calc_result` still decides whether
that panic is expected success. Ignored tests have no measured runtime.
Standalone compile-fail/no-run doctest duration includes its native compilation
and policy. Merged doctests retain their separate shared compilation span and
native case outcomes, with no fabricated allocation of compilation time to
each case. Preserve interrupted/unmatched starts and the real process result.
Owned body-start spans augment these facts instead of redefining them.

The [actual receiving Cargo design][cargo-design] separates native worker
execution, queue policy, logger delivery and final command disposition. Its
existing JobState::run_to_finish runs both dirty worker jobs and Fresh jobs
inline on the queue thread; actual Job::freshness is the classification input.
Only dirty body entry/return or unwind yields that active execution interval.
Sample its monotonic raw end before Artifact::All delivery; queue receipt,
Timings::unit_finished and writer acknowledgment cannot move that captured end.
Fresh/cache bookkeeping has its native result without an invented active
execution span or queue self-acknowledgment deadlock.

The existing queue can apply denied-warning or allowed-docscrape policy after
a raw unit result. compile_with_exec has a further late warning-policy decision
after the current local BuildLogger drops. The Cargo owner extends that existing
logger lifetime through the actual compilation policy; it preserves raw result,
native disposition and checked finite delivery separately. BuildFinished retains
its compilation meaning. cargo_test executes binaries and doctests afterward,
so the shared outer command lifecycle records the eventual Cargo exit/signal;
a successful build log cannot certify the full invocation.

FileLogger currently uses a buffered channel and ignores delivery errors.
The separate Cargo implementer extends the existing LogMessage/unit identities,
native all-results boundaries and checked incremental delivery. Atomic new-file
reservation must distinguish actual concurrent invocations even when existing
timestamp/workspace naming candidates collide. Preserve report compatibility,
native scheduling, fingerprints, caches and ordinary disabled-observer behavior.
Observation failures cannot replace native results or pass complete-history
acceptance. No second unit registry, runner, store or Rust/libtest fork is needed.

Cargo T001 fixes its bootstrap and cases; T002 completes all-result lifecycle;
T003 completes checked incremental delivery; T004 qualifies the combined complete
producer; T005 publishes its tested source/interface/archive. The complete
T001–T004 implementation and native-control acceptance is one bootstrap/producer
unit. Its first command requires CAS T172 and the already independently published
QC T002 interface and complete T011 adapter. Its ordinary source bootstrap records
actual compiler/build-script process lifetimes, effective inputs and exits/signals
without claiming the future in-process Cargo-unit producer already exists.

The shared observer follows published QC T002 → complete QC T011 → native
Lean T001–T007 → QC T006/T009 → CAS T172. Cargo's separate chain is
{CAS T172, published QC T002, complete QC T011} → Cargo T001–T004 →
Cargo T005 → QC T005. Cargo publication never waits for its QC profile consumer.
The Cargo producer and Rust profile stay after the demonstrated mathematical core;
the same complete process observer is required before the selected Lean bootstrap.

Qualification covers actual compiler/build-script success and failure,
cached script output, fresh/reused units, denied warnings, native expected
and mismatched panics, ignored/filtered/concurrent tests, standalone and merged
doctests, interruption, sink failure, and caller manifest/features/targets.
T005 consumes the published producer and qualifies explicit caller adoption;
neither nightly flags alone nor a successful outer Cargo command closes it.

### T011: shared process observation before native bootstrap

The pre-core T002 command/native-event interface remains independently complete.
Its durable start precedes release of the owned outer command. It does not
promise an already implemented strace parser or whole-process-tree backend.
The complete Linux adapter is T011: published T002 → complete T011 → native
Lean001–007 → QC006/QC009 → CAS160–172. Cargo001 additionally requires CAS172;
T011 → Cargo001–004 → Cargo005 → QC005. Full T010 still closes all original
profile obligations. Moving the existing complete engineering task earlier
adds no substantive mathematics or partial observer release before the core.

T011 uses the unmodified bpftrace v0.24.2 source 0e0c5cfcc7b1093b000cb516a121f21cd37a7143,
[BTF-typed raw sched process tracepoints][bpftrace-language], and explicit [nsecs(monotonic)][bpftrace-clock]. The
native semantic source is Linux v6.18 at 7d0a66e4bb9081d75c82ec4957c50034cb0ea449.
[kernel/fork.c][kernel-fork] sets task start_time from ktime_get_ns and invokes the fork
tracepoint before wake_up_new_task. [include/trace/events/sched.h][kernel-sched] gives actual
parent/child task arguments, exec old_pid and exit group_dead. [kernel/exit.c][kernel-exit]
sets exit_code before the exit tracepoint and defines the separate group/leader
wait disposition. These are actual native clocks/identities, not timestamps
assigned when a reader receives a line.

The adapter consumes T002's published logical command identity at the existing
Popen call boundary; it arms supported probes before release and sends events through the
existing context, reader, single sink and durable publication. No new command
CLI spelling, scheduler, semantic unit registry or recording store is invented.
Descendant observations are asynchronous; no per-child sink acknowledgment
barrier is added. An independent observer stays active after root exit while
owned descendants remain. [bpftrace -c/-p][bpftrace-cli] alone stops at root exit, so that
automatic stop cannot certify the complete descendant cut. Native loss and
helper errors, corrupt/truncated output, observer death, incomplete drain and
shared delivery failure all fail complete-history acceptance. This matters
because [bpftrace's run/drain/loss path][bpftrace-lifecycle] can return 0 after warning about lost events.

Alternative comparison is source-based. Existing QC T002 supplies the common
command/ingestion contract, but not this native descendant backend. Stable
Cargo JSON, wrappers and parent elapsed time do not provide failed nested
native lifetimes. [strace cb7c37fcbd9c41a3a90379ae45dd7d86eddbffb0][strace-native] uses a global
CLOCK_MONOTONIC printleader clock for -r, including terminal output; that is a
tracer observation clock, not the kernel task clock, and fflush supplies no
shared-sink acknowledgment. Raw perf sched payloads omit task exit_code.
[Linux taskstats][kernel-taskstats] provides actual kernel elapsed accounting but needs a separate
privileged exit-accounting/correlation channel and does not alone establish
the complete owned fork/exec/start stream. The selected existing BTF/raw
tracepoint path supplies these required native values in one bounded adapter
without patching bpftrace, Cargo, Rust or the kernel.

Preparation/qualification must establish the exact supported kernel, BTF,
bpftrace build and capability tuple. The source proof is not a claim that the
current host is configured or that the adapter is implemented. Missing support
rejects admission; no focused invocation installs tools or changes privileges.
T011 owns fixed native controls, complete implementation, qualification and
publication. Native Lean T001 consumes that actual release for its source
bootstrap, nested CMake/Make/compiler/ccache work and actual perf targets.
Cargo T001 consumes the same release after CAS172 and separately proves its
real compiler/build-script bootstrap; neither native producer is presumed to
exist during its bootstrap.


#### Owned root admission at the actual command boundary

T002 provides the logical command/run identity and its acknowledged durable
outer start. It cannot provide a kernel child PID before Popen creates the child.
T011 therefore extends the existing [run_logged Popen boundary][focused-owner],
without another process runner or child-release protocol.

The qualified Linux path prepares the command, observer and reader first. Bind
one observation instance to this logical command and the actual launching
thread's native TID/TGID in the qualified PID-namespace view. The standard
[threading.get_native_id][python-native-thread] identifies that live thread;
it is not Python's interpreter-level ident. Start the independent bpftrace
observer before the subject Popen, with fixed arguments naming that launching
thread. Use its existing JSON output, line buffering and checked helper-error
diagnostics. Require the complete declared probe attachment set with
missing_probes=error. The native [attached_probes JSON record][bpftrace-json]
is flushed with std::endl only after the [attachment loops][bpftrace-lifecycle].
Receiving that exact complete record establishes readiness; BEGIN output,
process creation or a nonzero aggregate attachment count does not.

After readiness and T002's durable outer start, the same live thread makes the
one existing subject Popen call without an intervening helper-process launch.
In the fork probe, the first new process whose actual parent is that thread
is the candidate root; a CLONE_THREAD child sharing the parent's TGID is not.
Install the root's ownership and immutable birth association in the native
probe map before returning from that probe. [kernel_clone][kernel-fork]
calls sched_process_fork(current,p) before wake_up_new_task(p); consequently,
each further fork by that owned root/descendant inherits the same ownership
before the new child can run. No reader receipt, Popen return or later PID
polling supplies that association.

This matches the current caller's real start_new_session=True path. The pinned
[CPython Popen][python-popen] excludes posix_spawn for that option and assigns
self.pid from _fork_exec. Its [native subprocess code][python-fork]
performs fork/vfork on the calling thread, returns the PID to the parent and
executes the existing child preparation. A successful Popen return must agree
with the probe's claimed root PID and namespace; retain the captured root even
if it exited before the return. A Popen exception/exec failure remains its
actual command outcome; distinguish no-created-child failure from an observed
failed child. A missing/multiple claim, unexpected intervening process launch,
namespace mismatch or returned-PID mismatch rejects complete observation.
Provisional associations cannot be published as validated owned history.

Simultaneous callers have distinct live launching TIDs and observation
instances. The claim is one-shot for that observer, so a later launch by the
same caller thread cannot become a second root while the previous observer
drains surviving descendants. Other launching threads and unrelated siblings
do not satisfy its root predicate. Observer death/readiness/delivery failure
retains the real native outcome and failed recording disposition. The actual
prepared Python build and launch path are part of compatibility qualification;
the inspected host is CPython3.12.3, not evidence for an unqualified alternative
runtime. This adds neither a global launch lock nor another scheduler.

#### Task occurrence and process identity through exec

The fork observation fixes an immutable task occurrence, its original native
PID/TID and fork birth/start time, plus its continuous process identity. Keep
the in-kernel ownership association on the live task_struct pointer, with that
captured original occurrence data; a pointer is not a permanent public ID.
A new thread inherits its parent's process identity; a new process gets its
own actual fork occurrence. The existing recorder assigns run-local observation
identities from those native events. Native current PID/start fields remain
observations and are not used to reidentify an existing occurrence after exec.

Linux [de_thread][kernel-exec] first ends the other threads, then for nonleader
exec copies the old leader's start_time/start_boottime into the executing task,
exchanges PIDs, transfers the process/group IDs and releases the old leader.
The later [sched_process_exec][kernel-sched] supplies the same executing
task_struct and old_pid. Look up its original occurrence through that live
task association; require old_pid to agree with its preceding native identity,
and record the new PID/birth aliases without overwriting its original fork
start or creating another task occurrence. Preserve the former leader's actual
earlier exit as that separate task's terminal. Its PID/birth alias now naming
the executing thread does not reopen or duplicate the old leader.

The process interval starts at its original process fork and continues across
that transition. A leader/thread exit with group_dead=false is not process
completion. Preserve the native exit_code, group-exit fields and group_dead;
the actual kernel leader/group rules determine the eventual process outcome.
The final task's process identity is unchanged by nonleader exec, while its
task interval still starts at its own original thread fork. Clear/reuse native
association state only at its actual lifecycle boundary, distinguish new
fork occurrences on PID/pointer reuse, and check every ownership-state failure.
Missing fork/transition/exit relations, duplicate terminals or loss cannot
produce a complete history.

The fixed T011 controls now include concurrent immediate fork/exec roots that
exit before Popen returns, each with an immediate descendant and an unrelated
sibling; readiness/claim mismatch and ordinary exec-failure controls; and a
nonleader exec asserting both the original thread interval and continuous
process interval, the earlier leader exit, old_pid transition and final native
group disposition. Delay only the reader to prove that none of these native
clocks or associations depends on receipt. Retain the existing outliving-child,
real loss, observer/sink failure and unsupported-tuple checks. The six existing
test_native_process_observer_* selectors own these stronger cases; no seventh
task or new command contract is introduced. The existing complete T011
engineering prerequisite precedes native Lean bootstrap.

The complete adapter belongs to the existing QC focused-command integration,
context, reader and sink. Extend src/ai_review_ci/focused_test.py and its existing
tests; the sole new native probe is
tool-artifacts/scripts/qc_linux_process_observer.bt. Preserve separate task and
whole-process meanings, actual PID/TID/TGID, parentage, task start_time,
nonleader-exec identity changes and kernel group/leader exit disposition.
Boot/PID-namespace identity plus task start_time distinguish PID reuse. An
unrelated sibling is outside the accepted owned tree.

Qualification records the actual kernel/build/BTF identity, bpftrace binary and
probe digests, capabilities and released QC interface. Six fixed native controls
in tests/test_focused_test.py establish kernel lifetimes and exit/signal values,
descendant/thread/nonleader-exec/PID-reuse identity, invariance of native clocks
under delayed reading, a grandchild outliving its root before the drained cut,
real loss/observer/sink failures and unsupported-tuple admission. Their exact
test_native_process_observer_* selectors are fixed in T011. The positive cases
run the actual observer against independent owned input programs; an injected
scenario-fed event stream cannot substitute for native conformance.

T011 independently implements, qualifies and publishes that complete adapter
before native Lean bootstrap and, later, Cargo bootstrap. T010 requires it in
addition to every original profile. T002 supplies the common interface;
T011 supplies the complete separately qualified descendant backend before the
first native Lean source build. Cargo work remains after CAS T172.
No prior T002 release, unimplemented probe or current host capability is assumed.


#### Actual descendant command and input identity

The lifetime record identifies a task occurrence, not its command arguments.
The same observer therefore associates every exec attempt with that immutable
task occurrence and a per-task attempt ordinal. The declared probe set includes
the native execve/execveat syscall entry and return tracepoints as well as the
existing fork/exec/exit probes. Entry fixes the requested filename, ordered
argument vector, execveat directory descriptor/flags when applicable and native
working-directory identity. A negative syscall return closes that attempted
exec with its actual errno; it is never reported as execution of that program.
A successful sched_process_exec attaches the committed command to the same
attempt, including the existing old_pid/nonleader transition. No PID-only or
reader-order join is permitted.

For the qualified Linux ELF/interpreter build tuple, the authoritative executed
argv is the actual `current->mm->arg_start..arg_end` byte range in the successful
exec probe, before userspace resumes. The pinned [create_elf_tables][kernel-elf]
writes one terminating NUL for each actual argument and fixes arg_end after the
last; [exec_binprm][kernel-exec] emits sched_process_exec after loading the image.
Capture `bprm->argc` and that byte count there. This also preserves the kernel's
actual interpreter argument rewrite instead of treating a script filename as
the executed ELF image.

Use bpftrace's standard `buf(uptr(address), length)` in bounded range iterations;
each emitted tuple carries the task/attempt identity, total byte count, chunk
offset and exact chunk bytes. The [native buf implementation][bpftrace-codegen]
limits payload to max_strlen minus the four-byte [Buf length field][bpftrace-events].
The declared chunk capacity must respect that limit; a request above it is not
silently accepted. The existing [JSON buffer output][bpftrace-json] emits byte
arrays, so the one existing reader reconstructs the exact NUL-delimited vector,
including empty arguments, spaces, quotes, newlines and non-ASCII bytes.
Normalize signed char values modulo256. Require exactly the declared byte count,
contiguous nonoverlapping offsets, final NUL and exactly argc arguments.
Never use `join(argv)`, shell splitting, a truncated string or a later /proc read
as the executed vector.

The successful boundary also records the actual kernel-selected executable file,
not merely the requested pathname, argv[0] or a numeric file descriptor. The
native [execveat contract][execveat-contract] allows an empty pathname with
AT_EMPTY_PATH: descriptor 42 can name /usr/bin/true in one invocation and
/usr/bin/pwd in another, while argv, environment and successful exit status
agree. Each still has its own invocation occurrence; those occurrences alone
do not identify which executable ran.

At sched_process_exec, capture the actual bprm->file and cross-check its live
association with current->mm->exe_file. [begin_new_exec][kernel-exec] calls
set_mm_exe_file(bprm->mm,bprm->file) before installing that mm; exec_binprm emits
the successful event after loading the final image. Those file references,
rather than a later /proc lookup, identify the selected image even after an
immediate exit or an unlinked/renamed executable. Kernel pointers are temporary
association keys only and never persistent public executable IDs.

Use that actual file's f_inode/f_path and their pinned [file/inode definitions][kernel-file]
to emit its image-file identity: prepared host/boot identity, actual mount
namespace and the [mnt_id_unique value][kernel-mount] unique until reboot,
filesystem/device identity, inode number and generation. Retain available
filesystem UUID/length as observed data, not an invented UUID. Alongside it,
record actual size and nanosecond mtime/ctime, masking I_CTIME_QUERIED from the
ctime nanoseconds exactly as inode_get_ctime_nsec does. Repeat the identity and
version-field reads and reject an inconsistent or failed capture. This is the
resolved file and its observed version metadata; it is not a content digest.
A raw i_version read cannot be called a reliable change query: the pinned
[iversion contract][kernel-iversion] requires filesystem support and queried
semantics, while [multigrain timestamps][kernel-multigrain] explain why metadata
alone must not be used to assert byte-for-byte content equality. The existing
prepared binary/toolchain digest and source/worktree/build-input context remain
separate version evidence and are joined through actual file/version
qualification, never by matching a command name. The reader preserves these
different identity fields and comparison meanings rather than coalescing
different programs or claiming content equality from a pathname or stat tuple.

Keep the same observer, ownership map and task/attempt ordinal for interpreter
inputs. Add the standard BTF fentry:security_bprm_check attachment: the
[security hook][kernel-security-bprm] and search_binary_handler run before each
binary-handler search. Capture bprm->file with the same file/version fields and
a per-attempt stage ordinal. The [script handler][kernel-script] opens the
interpreter and rewrites the argument vector; exec_binprm then replaces bprm->file
before its next search. Retain each actual stage, so the original script input
does not disappear when the final image is its interpreter.

Also attach standard fexit:open_exec within the owned exec attempt. Its typed
arguments and return value are available through the existing [bpftrace BTF
function probes][bpftrace-language]. On a successful return capture the returned
file's identity/version and the bounded requested interpreter name; on ERR_PTR
retain the error without dereferencing it. This observes actual kernel-opened
interpreter files, including [ELF PT_INTERP loading][kernel-elf], which does not
become mm->exe_file. Preserve ordered binary-handler inputs, kernel-opened
interpreter inputs and the final resolved image as distinct roles. The native
successful event binds them to that exact task/exec attempt; earlier inputs of
a failed attempt remain attempted inputs and never claim a successful image.
Do not invent an executed image for an unsuccessful loader or infer one from a
script name, fd number, process name or argv[0].

The prepared kernel/BTF tuple must expose these exact standard attachments and
file/mount layouts, including CONFIG_SECURITY's actual function. Include them
in the complete checked attachment/readiness set. Bound stage/interpreter
observations using the qualified native cases, preserve every stage/event
association, and reject missing attachment, failed read, overflow or loss through
the existing recording failure path. No compiler view, native-command wrapper,
kernel modification, new collector or per-child durable-start barrier is added.
All observations remain asynchronous and preserve the original command result.

The existing descendant-identity control fixes descriptor 42 with AT_EMPTY_PATH
to the two independently prepared executable files above while requested name,
argv and environment remain equal; independent fstat/statx/reference evidence
identifies the actual selected files and their native output. Add replacement
of one requested path by a different inode, two path aliases to the same actual
file, an independently changed executable version, a shebang interpreter chain,
and an ELF PT_INTERP case. Verify requested names, all actual image/input roles,
version metadata and occurrence identities separately. The existing reader-delay
control repeats immediate exit and renamed/unlinked-file cases, and the existing
loss/admission controls cover missing stage/identity events, inconsistent reads,
capacity and unavailable attachments. Native failure/return values remain their
own outcomes. These cases strengthen the same six T011 selectors; none adds a
new task or asks an injected event stream to prove native conformance.

The same successful-exec boundary captures the effective child environment from
`current->mm->env_start..env_end` with `bprm->envc`. The same
[create_elf_tables][kernel-elf] source fixes these bounds after copying the actual
environment. Reuse the identical checked byte-chunk path; preserve the ordered
NUL-delimited vector, duplicate entries and empty values, with exact envc, byte
count, offsets and terminators; envc zero requires exactly zero environment bytes. Never substitute the root's environment, sort
entries, collapse them into a dictionary or read a later /proc snapshot.

The existing trusted reader validates the complete vector and computes its
input fingerprint with standard [hashlib.sha256][python-hashlib]. The fixed
encoding is the ASCII domain tag `qc-exec-environment-v1` followed by one NUL,
then unsigned64-bit big-endian entry count and, for each entry in original order,
unsigned64-bit big-endian byte length followed by those exact bytes excluding
its terminating NUL. The published record contains the algorithm/encoding version,
digest, original entry and byte counts, and complete-capture disposition tied to
that task/exec attempt. Raw environment bytes travel only through the private
observer pipe to this existing reader, are discarded after validation/hashing,
and never enter JSONL publication, diagnostic logs, tee output or error messages.
A malformed or incomplete vector yields failed recording, never the fingerprint
of a substituted or partially captured environment. The digest supplies the
standard input fingerprint; it is not an assertion of mathematically injective
encoding by the digest.

Actual child inputs can differ with identical executable, argv, cwd and root
context: [Cargo's build-script owner][cargo-build-environment] supplies per-child OUT_DIR, TARGET, OPT_LEVEL,
PROFILE, feature/configuration values, CARGO_ENCODED_RUSTFLAGS and dynamic DEP_*
metadata. The full effective child vector captures these changes without requiring
future Cargo semantic-unit identities. Independently fixed native controls change
only effective child environment after fork and before exec, including dynamic
build metadata; their actual program output identifies which input was used.
The expected fingerprint is computed independently from each known ordered byte
vector. Repeated identical inputs retain equal fingerprints and distinct actual
invocation occurrences.

Syscall-entry attempt metadata uses the same bpftrace pointer reads and standard
`str(uptr(argv[i]), declared_limit)` for each argument, with a separately encoded
index and explicit terminating-null pointer. Preserve JSON string boundaries
and escaping, check the output encoding round trip, and conservatively reject
an argument reaching the declared string limit. Bound and check the number of
pointers and total captured bytes; a missing terminator, unreadable pointer,
invalid output encoding, truncation or capacity exhaustion is incomplete
observation, not an empty argument or successful capture. This entry snapshot is
labelled as the attempted input. Apply the same checked entry capture to envp,
but retain only its separately labelled attempted-environment fingerprint in
ordinary records; use the same private reader path and never publish raw values.
Only the successful kernel-committed argument/environment ranges
are labelled as executed inputs; races or interpreter rewrites cannot silently
substitute one for the other. Failed-attempt controls use actual syscall failures
with valid independently known vectors.

Capture the actual native cwd association from current fs/pwd and mount-namespace
identity, with device/inode/generation and mount identity; [fs_struct][kernel-fs]
is sequence-protected, so require an unchanged even sequence around the capture.
A racing/unsupported association is incomplete, not the caller's assumed cwd.
Retain these native identities together with the owned command's existing
source/worktree/toolchain/input snapshot, actual argv and complete effective-child
environment fingerprint. The native semantic
producer adds its own operation IDs when available; Cargo bootstrap must work
before those IDs exist. Repeated identical invocations remain distinct
occurrences, and two same-executable invocations with different inputs cannot
be combined. These are invocation/input observations, not a claim to discover
every file read by an arbitrary process.

The prepared tuple fixes and qualifies the actual argument/environment byte and
entry capacities,
kernel/BTF/ELF layout, pointer width and bpftrace configuration against the
complete native bootstrap. No accepted bootstrap may contain an over-capacity
or incomplete command. Source capabilities are not runtime qualification.
Enable the existing helper-check level2: [native read helpers][bpftrace-ir]
otherwise suppress some failed reads. Preserve every helper/loss diagnostic
through the one reader and sink. Missing chunks/attempt links, native loss,
observer failure, broken output or incomplete drain reject complete-history
acceptance even when bpftrace or the measured command returns zero.

The same six T011 tests add simultaneous executions of the same executable
with independently known different source/flag vectors and cwd identities,
then identical executable/argv/cwd/root context with only effective child
environment changed after fork. Include duplicate environment names, empty values,
non-ASCII bytes and dynamic build metadata, with no raw environment values in
published or diagnostic output. Retain empty/escaped argument controls, changed
source/input snapshots, immediate exits, failed exec and retry, nonleader exec,
delayed reading, exact argument/environment boundary capture, deliberate
over-capacity/truncation, real loss and sink/interruption failures.
The independent inputs determine each expected argument vector and occurrence;
test-generated observer events cannot substitute. A perf pre-target failure has
no executed target event; actual target success/failure has its own observed
lifetime and input vector. Existing compiler/ccache paths and environment remain
the native ones.

The standard-tool comparison also examined [Bear's raw event format][bear-events]
at b2c3e7d0d0ffdd4bc1c81cca1a3b0b5d46049b96: its four fields contain no PID/TID or
exec-attempt identity, so they cannot resolve the concurrent lifetime join.
Its [report channel][bear-wire] also trims environment before transmission.
Adding that separate preload/collector would not repair the selected native
observer's identity contract. Retain the existing unmodified bpftrace dependency,
standard helpers, native tracepoints and one shared recording/publication path.
No new Cargo unit registry, scheduler, recorder, compiler wrapper or kernel
implementation is introduced.


### T007: docs/configs, shared QC and CI preparation

The [docs/config profile][docs-owner] invokes `lychee` for selected tracked files;
staged/outgoing checks delegate to the shared `_local-check`, and CI delegates
to `ci-triage.py`. The [QC-tooling profile][tooling-owner] already uses the native
Python checks and pytest, plus its configured analysis commands. Select T002's
ordinary command-boundary recording at each actual Check.command execution,
preserving caller `-d .`, arguments and native result; use T003/T004/T005/T006
when that command delegates to their actual native work. Explicit preparation
and owned in-process analysis phases use their existing execution boundaries.
One outer `just` or CI job interval is not credited for its separately executed
commands. This records each actual build/check/computation; it does not claim
every internal operation of a third-party analyser or introduce a new runner.

T007 fixes tests for nested command delegation, native failure, interruption,
source/input changes and actual context propagation. T010 then executes the full
current profile/work-kind/entrypoint matrix and publishes the complete release.
T009's selected-core release cannot discharge these remaining obligations.

## Dependencies and acceptance

The actual selected core uses Lean/Lake builds and Python/uv/pytest plus Sage
and GAP/CAP through the existing Python/libgap boundary. The native witness research
selects Sage first and GAP/CAP for the independent representation; its Julia option
is unselected. No Bun/Rust/docs-only adapter is required to run that core.
The pinned current hook producer and README at
[6bd914e6](https://github.com/dzackgarza/ai-review-ci/blob/6bd914e6a2c7f584deeeb0be93c8eadd45a1c755/README.md#hook-timing)
provide local persistence but no revision-correlated tracked publication; the pytest
producer records HEAD and a dirty boolean but sums setup/call/teardown. Those are
actual extension sites, not evidence that the day-one requirement already holds.

A separate ai implementer supplies T001's complete contract. QC T009 then publishes
the complete shared record/publication mechanism and first-core capability after
T001/T002/T003/T006/T008, including actual environment/engine preparation,
peer/kernel builds, fixtures, primitive/constructor/map operations, returned-map
continuations and nested public service/engine work through focused/hook/CI paths.
Existing independent native fixture callers prove this producer without requiring
a future CAS, contract or leaf implementation or protected consumer fixtures.
The actual first local adoption owners are contract001 T036, leaves089 T001,
formal010 T001 and cas001 T160. Contract T036 uses its existing compatible T022
baseline and the released outer-command interface before its own first setup/check,
then precedes contract001 T001/T002 and contract002 T001/T007. Leaves089 T001
adopts the ingress at its actual prepared test/native-call boundary before its
first port invocation. Formal010 T001 and CAS160 likewise own their existing
native-check adoption before first use. Contract001 T003 reuses T036 after
core002 T007; leaves000 T001 completes its adapter after the first compatible
089 T001 port. None supplies the producer's independent fixture acceptance. The shared
[timing graph][graph] records these acyclic dependencies.

T004/T005/T007 complete the remaining profiles through the same shared publication
interface, consuming the same complete T011 native observer. T010 retains the
entire current profile/work-kind matrix, failed,
interrupted and concurrent runs, source/input comparison and fresh-checkout durability.
Its full release feeds AI000 T002–T003, leaves000 T003 and contract
[feature001 T035][contract-tasks] after T003's full harness reuses T036's first adoption, governed by the
contract repository's sole feedback specification. Cas T056 consumes both complete
integrations. No producer required to complete T172 may depend on T172. Cargo T001
and the resulting Rust/full-profile closure follow T172; complete T011 precedes
native Lean001 because that selected build needs actual descendant observation.
No unselected adapter becomes
an accidental core prerequisite. No original all-profile obligation is omitted or marked complete.

The old Git-common-directory hook timer and 90-day artifacts cannot replace the
required tracked history. Normal authorized publication at a finite evidence cut,
durable pending later hook events, preserved native outcomes and actual constituent
measurements remain required. Documentation does not close ai#84.

[issue]: https://github.com/dzackgarza/ai/issues/84
[graph]: https://github.com/dzackgarza/ai/blob/main/specs/000-feedback-loop/timing-dependencies.dot

[contract-tasks]: https://github.com/dzackgarza/lean-cas-dsl-leaf-contracts/blob/main/specs/001-released-contract-v2/tasks.md

[pytest-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/tool-artifacts/pytest_plugins/qc_test_history.py
[pytest-api]: https://docs.pytest.org/en/stable/reference/reference.html#pytest_runtest_protocol
[sage-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/justfiles/sage.just
[sage-collector]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/tool-artifacts/pytest_plugins/qc_sage_session/__init__.py
[focused-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/src/ai_review_ci/focused_test.py
[lean-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/justfiles/lean.just
[lake-common]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Build/Common.lean
[triage-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/scripts/ci-triage.py
[ci-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/ci/runner.just
[sage-profile]: https://doc.sagemath.org/html/en/thematic_tutorials/profiling.html
[libgap]: https://doc.sagemath.org/html/en/reference/libs/sage/libs/gap/libgap.html
[gap-profile]: https://docs.gap-system.org/doc/ref/chap7_mj.html
[otel-api]: https://opentelemetry.io/docs/specs/otel/trace/api/
[otel-json]: https://opentelemetry.io/docs/specs/otel/compatibility/logging_trace_context/
[otel-python]: https://opentelemetry-python.readthedocs.io/en/latest/sdk/trace.export.html
[otel-file]: https://opentelemetry.io/docs/specs/otel/protocol/file-exporter/
[qc-deps]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/pyproject.toml
[bun-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/justfiles/bun.just
[rust-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/justfiles/rust.just
[docs-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/justfiles/docs-and-configs.just
[tooling-owner]: https://github.com/dzackgarza/ai-review-ci/blob/c93e0e6714d40037ee617af5a91a52df4f510927/justfiles/qc-tooling.just

[lake-register]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Build/Job/Register.lean
[lake-job]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Build/Job/Monad.lean
[lake-run]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Build/Run.lean
[lake-index]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Build/Index.lean
[lake-topological]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Build/Topological.lean
[timing-policy]: https://github.com/dzackgarza/ai/blob/7c57ecc7b8669ebaa945657e5e60df0f0761d3fb/spec-kit/workflows/README.md#timing-history
[lean-profile]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/Lean/Util/Profile.lean
[lean-time]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/library/time_task.cpp
[lean-trace]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/Lean/Util/Trace.lean
[lean-firefox]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/Lean/Util/Profiler.lean
[lean-samply]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/CLI/Samply.lean

[bun-reporters]: https://bun.com/docs/test/reporters
[bun-hooks]: https://bun.com/docs/test/lifecycle
[vitest-reporters]: https://vitest.dev/api/advanced/reporters
[vitest-worker]: https://vitest.dev/api/advanced/runner
[mocha-events]: https://legacy.mochajs.org/api/tutorial-custom-reporter.html
[mocha-parent]: https://github.com/mochajs/mocha/blob/main/lib/nodejs/parallel-buffered-runner.js
[mocha-worker]: https://github.com/mochajs/mocha/blob/main/lib/nodejs/reporters/parallel-buffered.js
[playwright-reporter]: https://playwright.dev/docs/api/class-reporter
[playwright-step]: https://playwright.dev/docs/api/class-teststep

[native-tasks]: https://github.com/dzackgarza/lean4/blob/cas-native-build-observations/specs/001-native-build-observations/tasks.md
[lean-build]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/CMakeLists.txt
[lake-install]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Config/InstallPath.lean
[cmake-instrumentation]: https://cmake.org/cmake/help/v4.3/manual/cmake-instrumentation.7.html

[rust-native]: https://github.com/rust-lang/rust/tree/cb1dc3302d6e598161c726988f4a6257fe5f2a74
[cargo-native]: https://github.com/rust-lang/cargo/tree/7eba9fe95aa9abbde5f1b15cdb27cc7e7e8d6e4e
[cargo-tasks]: https://github.com/dzackgarza/cargo/blob/cas-native-build-observations/specs/001-native-build-observations/tasks.md

[cmake-instrument-native]: https://github.com/Kitware/CMake/blob/v4.4.5/Source/cmInstrumentation.cxx
[native-bootstrap]: https://github.com/dzackgarza/lean4/blob/cas-native-build-observations/specs/001-native-build-observations/research.md#bootstrap-before-the-new-observer-exists
[native-fanin]: https://github.com/dzackgarza/lean4/blob/cas-native-build-observations/specs/001-native-build-observations/research.md#causal-identity-through-pure-joins-and-renewal
[lean-store-native]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Build/Store.lean

[lean-root-build]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/CMakeLists.txt
[lean-cadical-build]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/cadical.mk
[lean-tests]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/tests/CMakeLists.txt
[lean-leanc]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/Leanc.lean

[cargo-design]: https://github.com/dzackgarza/cargo/blob/ec42565f3ccf8b83a2f9a6719e456982e78a54b0/specs/001-native-build-observations/research.md
[bpftrace-language]: https://github.com/bpftrace/bpftrace/blob/0e0c5cfcc7b1093b000cb516a121f21cd37a7143/docs/language.md
[bpftrace-clock]: https://github.com/bpftrace/bpftrace/blob/0e0c5cfcc7b1093b000cb516a121f21cd37a7143/docs/stdlib.md
[bpftrace-lifecycle]: https://github.com/bpftrace/bpftrace/blob/0e0c5cfcc7b1093b000cb516a121f21cd37a7143/src/bpftrace.cpp
[bpftrace-cli]: https://github.com/bpftrace/bpftrace/blob/0e0c5cfcc7b1093b000cb516a121f21cd37a7143/man/adoc/bpftrace.adoc
[kernel-fork]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/kernel/fork.c
[kernel-sched]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/include/trace/events/sched.h
[kernel-exit]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/kernel/exit.c
[kernel-taskstats]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/kernel/tsacct.c
[strace-native]: https://github.com/strace/strace/blob/cb7c37fcbd9c41a3a90379ae45dd7d86eddbffb0/src/strace.c
[lakeprof-native]: https://github.com/Kha/lakeprof/blob/4b456daea316fae73974c468e52b9b1807f6007d/lakeprof.py
[lakeprof-consumer]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/tests/bench/build/README.md

[kernel-exec]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/fs/exec.c
[bpftrace-json]: https://github.com/bpftrace/bpftrace/blob/0e0c5cfcc7b1093b000cb516a121f21cd37a7143/src/output/json.cpp
[python-native-thread]: https://github.com/python/cpython/blob/v3.12.3/Doc/library/threading.rst
[python-popen]: https://github.com/python/cpython/blob/v3.12.3/Lib/subprocess.py
[python-fork]: https://github.com/python/cpython/blob/v3.12.3/Modules/_posixsubprocess.c

[kernel-elf]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/fs/binfmt_elf.c
[kernel-fs]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/include/linux/fs_struct.h
[bpftrace-codegen]: https://github.com/bpftrace/bpftrace/blob/0e0c5cfcc7b1093b000cb516a121f21cd37a7143/src/ast/passes/codegen_llvm.cpp
[bpftrace-ir]: https://github.com/bpftrace/bpftrace/blob/0e0c5cfcc7b1093b000cb516a121f21cd37a7143/src/ast/irbuilderbpf.cpp
[bpftrace-events]: https://github.com/bpftrace/bpftrace/blob/0e0c5cfcc7b1093b000cb516a121f21cd37a7143/src/ast/async_event_types.h
[bear-events]: https://github.com/rizsotto/Bear/blob/b2c3e7d0d0ffdd4bc1c81cca1a3b0b5d46049b96/docs/requirements/input-events-format.md
[bear-wire]: https://github.com/rizsotto/Bear/blob/b2c3e7d0d0ffdd4bc1c81cca1a3b0b5d46049b96/crates/intercept/src/wire.rs

[python-hashlib]: https://github.com/python/cpython/blob/v3.12.3/Doc/library/hashlib.rst
[lake-cli]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/CLI/Main.lean
[lake-env]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Config/Env.lean

[cargo-build-environment]: https://github.com/rust-lang/cargo/blob/7eba9fe95aa9abbde5f1b15cdb27cc7e7e8d6e4e/src/compiler/custom_build.rs

[execveat-contract]: https://man7.org/linux/man-pages/man2/execveat.2.html
[kernel-file]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/include/linux/fs.h
[kernel-mount]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/fs/mount.h
[kernel-iversion]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/include/linux/iversion.h
[kernel-multigrain]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/Documentation/filesystems/multigrain-ts.rst
[kernel-security-bprm]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/security/security.c
[kernel-script]: https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/fs/binfmt_script.c
