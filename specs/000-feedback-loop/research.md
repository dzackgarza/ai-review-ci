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
actual descendant creation, observed command starts/ends, relevant inputs and
native results inside that owned tree. It does not acknowledge a per-child record before child continuation.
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
QC T002 interface and complete T011 adapter; complete T012 is co-developed and qualified with this producer unit. Its ordinary source bootstrap records
actual compiler/build-script observed lifetimes, relevant native inputs and exits/signals
without claiming the future in-process Cargo-unit producer already exists.

The shared observer follows published QC T002 → complete QC T011 → native
Lean T001–T007 → QC T006/T009 → CAS T172. Cargo's separate chain is
{CAS T172, published QC T002, complete QC T011} → complete joint {QC T012, Cargo T001–T004} →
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

The required measurements are the actual preparation, build, test, fixture,
construction and nested-computation constituents in [the timing policy][timing-policy],
with run/revision/environment/input context, causal association, native outcomes
and durable comparison. Native in-process boundaries retain their own observers.
The process adapter supplies the descendant command part of that requirement.
Its acceptance comes from those actual workloads, including failed and interrupted
commands. It does not impose a general operating-system execution audit.

The independently complete T002 command/native-event interface publishes first.
Complete T011 then precedes native Lean T001–T007, QC T006/T009 and CAS T160–T172.
Cargo T001–T004 consumes the same releases and qualifies jointly with complete T012 after CAS T172; Cargo T005 then feeds
QC T005. Full T010 still includes T012 and every original profile. T011 contains no
substantive mathematics and cannot be released as an unfinished bootstrap shim.

#### Supported tool and existing execution owner

Use the unmodified installed strace6.8 process observer. Its [manual][strace-manual]
documents follow-forks, separate tracer process groups and relative timestamps;
its [source][strace-native] fixes their actual meanings. The inspected rack tuple
is Linux6.8.0-147-generic, strace6.8, CMake3.28.3 and GNU Make4.3. Actual own-child
probes succeeded with zero effective capabilities, Yama1 and no host change.
The rejected Linux6.18/bpftrace0.24.2 design was not supported by that tuple.
T011 records and qualifies the actual prepared tool/Python/platform tuple through
the existing preparation owner; focused runs and hooks install nothing.

Keep each existing command owner and its native execution policy. The focused
[run_logged][focused-owner] boundary creates the command with
Popen(start_new_session=True), waits, keeps native exit status,
maps timeout/keyboard interruption to124/130, kills that existing process group
in finally and waits again. At that same boundary select strace's standard
`-DD -f --relative-timestamps=ns` mode and send its single ordered observation
stream through an inherited pipe to T002's existing reader. Keep the original
native working directory, environment, arguments and standard descriptors under
the original close_fds command contract. Native jobserver inheritance inside the
subsequent process tree stays with its existing native launchers. The private exec-only bootstrap below preserves
the existing initial-launch exception contract as well as normal native results.
The selected process filter is `%process,chdir,fchdir`, with standard `-y` file
descriptor path decoding for actual directory changes. Start qualification with
`-s1048576` and retain explicit abbreviation as incomplete relevant context.
Use the [execve decoder's][strace-execve] standard `-v -xx` output in the private
observation pipe to obtain the relevant per-child environment inputs below;
`-s0` immediately abbreviates argv and is not an unlimited setting in6.8.
Qualify the selected workload's complete printed arguments. T002 supplies the durable
outer start before this existing launch, logical command identity and context.

The `-DD` mode keeps the actual tracee as the caller's direct child and moves the
tracer into a separate process group. The focused caller's native PID, wait result
and group cleanup therefore retain their meanings. Actual capability probes at this
boundary confirmed nested exits4/7, self-SIGTERM return−15, group-SIGKILL return−9,
failed exec127, unchanged PID/parent and observation-pipe closure after terminals.
These are source/capability evidence, not a claim that T011 is implemented.
Do not enable `--kill-on-exit`, introduce another process runner or replace the
existing cancellation policy. Native cleanup and caller return do not wait for
whole-stream drainage. The existing common reader owns observation through the
actual descendant terminals or an explicitly incomplete interrupted cut, as below.

#### Existing CI execution owner

The actual [CI Check.command ingress][triage-owner] is independent of run_logged.
At c93e0e6714d40037ee617af5a91a52df4f510927, scripts/ci-triage.py250-264
(blob169e573a1da545528815155e500c612c12c33230) opens its own logfile and calls
subprocess.run(command, env=env, stdout=stream, stderr=subprocess.STDOUT,
check=False). It inherits its caller's cwd, stdin and process group, supplies no
focused timeout or new-session policy, and preserves the raw returncode. Its
existing OSError handler writes the actual error to that log and returns127.
A signalled native target therefore yields-15 here, whereas the focused owner
maps the same SIGTERM to143. These are different required caller results.

Share only T011's prepared observer argument vector/private descriptors and T002's
observation, normalization, native-context and publication interface. CI still
performs its own subprocess.run with its original kwargs and return/error path;
it never delegates execution to run_logged. Do not add start_new_session, a
focused timeout, killpg cleanup or signal-code conversion at this boundary. The
common adapter starts no native subprocess and selects no caller cancellation
policy. After the original caller's actual wait, it supplies the existing bounded
initial-exec-error notification before that caller's own error/result handling.
Only the native owner launches and waits for its command.

CI's actual stdout/stderr are merged into the same open logfile, so the existing
private bootstrap's dup2(1,2) restores this original policy too. The native stdin
and inherited process group remain unchanged. The tracer and the same common
reader retain only observation-owned channels; no native descriptor-transfer
protocol, second runner or second recorder is needed. One outer observer follows
the actual Check.command tree. Nested focused/native entries reuse the inherited
T002 observation context rather than start a second tracer. If CI's native work
outlives its root, its original return and lack of extra group cleanup remain;
the same reader retains pending history and the eventual actual terminal.

T011's existing admission/lifetime controls must exercise the actual ci-triage.run
entry through its existing fixture-caller CI recipe/CLI using already prepared
commands, including merged output, inherited stdin
and group, raw-15 signal result, exit7 and the original missing-command log/127
handling. These initial owner controls precede the selected-core CI use. T007
later retains every docs/config/QC profile and its real Check.command delegation;
qualifying this shared ingress does not move all of T007 ahead of the core.

The repository-local capability source
`.specify/workflows/runs/d1d9680d/artifacts/ci-entry-capability/probe-v2.py`
(SHA256549486c2b0286e989347bcfcc7533ae49b8e1cb5f1b2418909b3284e0564b39a)
imports that unchanged CI module after checking its exact Git blob and invokes
its actual run function through the existing caller_checks input. Its
`results-v2.json` (SHA2565eff9e376e58599905f6903d2f373ccf7e943832ed279291cc3ca81f74e54346)
records four real direct/observed comparisons: native output/exit0, self-SIGTERM
raw-15, a1.25s native body/exit4 without a focused cutoff, and original missing
executable FileNotFoundError/errno2/log127. Logs and CI enforcement agree; the
native programs independently assert parent, group, stdin and triage environment.
The same reader/writer and bootstrap retain their qualified ownership, and the
caller never waits for launch-error EOF. The source note in the same directory
records both exact original owners and the reused source hashes. This establishes
CI-entry policy/descriptor/outcome capability; the actual public recipe/CLI,
full parser, clock normalization, profile and interruption acceptance remain T011
work. The fixture PID is an independent test witness, not a production PID-file
mechanism. The earlier failed harness is preserved and is not acceptance.

#### Bounded caller return and surviving native work

The pinned [Lean ProcessSpawn controls][lean-process-spawn] exercise separately
session-owned children and groups whose leaders have exited. The original
run_logged kills only its original process group. A surviving descendant can
therefore outlive both a successful root and its configured wait budget. Waiting
for the tracer's writers to close before returning would change that real native
behavior; the independent review's one-second-budget control took3.255seconds.

Prepare T002's single run-owned reader/normalizer as a process outside the native
command group, before that command starts. This is the same reader and JSONL
writer at its required lifetime, not a second collector, service, store or native
runner. This is required T002 implementation work, not an existing baseline process. It receives the private trace and diagnostic read ends, closes all copies
of their write ends and native output descriptors, and persists only the already
selected normalized observations. Its own standard descriptors are private. The
native command still starts, waits, cancels and returns only through run_logged.
The parent transfers no native launch or cancellation responsibility to the reader.

On root return or timeout, preserve the original wait result,124/130 mapping,
original-group cleanup and return boundary. Do not join the reader, await trace or
diagnostic EOF, kill additional groups, or reinterpret native success as timeout.
The root's actual outcome and still-open descendant observations use T002's same
run/context/pending-history interface. A publication cut cannot call that capture
finalized while its required observations are pending. The reader continues to
the actual survivor terminal and all trace/diagnostic closure, then finalizes that
same run. It exits when its actual observation work ends, with no polling service
or scheduler. Legitimately continuing work remains pending until it actually ends.

Actual reader, tracer or sink interruption leaves the existing durable starts and
explicit incomplete capture; it never creates a descendant finish, zero duration
or successful complete history. Reader termination must not signal native groups.
The common owner records admission/start before native launch so missing capture
completion remains detectable even if the reader itself cannot write a failure.
Native return is not a claim that this asynchronous history is already complete.

The parent alone owns the initial target-launch error read end. After the original
root has been reaped, decode its one atomic bounded numeric-errno record without
blocking or waiting for EOF. The bootstrap writes that record before it exits on
exec OSError, so tracer-retained writer copies cannot prolong caller completion.
The reader must not compete for those bytes. An empty error pipe is not proof of
a successful target exec: the actual root exec observation remains the body
classifier, and unread evidence remains pending. Bootstrap/observer failure and
native outcome remain distinct. No descendant acknowledgment barrier is added.

Source/capability evidence is copied byte-for-byte under this repository at
.specify/workflows/runs/d1d9680d/artifacts/reader-lifetime-capability/probe-v2.py
(SHA2566dd2c586933008a5ba2ec4ab7f2b5d3e2aba2a9ce94b54b196fe5f03358b92ec)
and .specify/workflows/runs/d1d9680d/artifacts/reader-lifetime-capability/results.json
(SHA2561153e575c63e7dc3abb3ce865c74af772979daa5ebbc822fa009029dbddbdcc4).
Using the exact existing bootstrap and selected strace flags, all four native
controls passed: success returned0 at0.270seconds, timeout124 at1.004seconds,
interruption130 at0.506seconds, and missing-executable retained FileNotFoundError,
errno2 and the original filename with empty native output. The native wait budget
was one second; reader preparation precedes that same invocation boundary. The
single-writer JSONL retained pending observations before the detached child's
actual later exit7 and trace/diagnostic EOF. Reader stdin/stdout were /dev/null,
stderr was private, and an unrelated pipe reached EOF while the reader remained
alive. No raw trace/environment was persisted. The probe qualifies this lifetime
arrangement only: full timestamp accumulation, parser coverage and native/profile
qualification remain the unchanged complete T011 implementation obligation.

#### Initial exec and the existing caller contract

Wrapping an arbitrary original executable directly is insufficient: strace's
startup PATH/stat failures return its own exit1, while ordinary Popen raises an
OSError. Do not parse that diagnostic into a fabricated native outcome or repeat
the target invocation. At the same run_logged boundary, strace executes the
already prepared QC Python with `-I -S -c` and a private exec-only bootstrap.
That bootstrap calls the standard-library [os.execvpe][python-execvpe] on the
unchanged original argument vector. It replaces itself; it neither forks a
target, waits for it, schedules work nor owns cancellation. The target retains
the existing Popen PID/parent, session, stdin, output and native exit/signal path.
Before target exec, restore the same SIGPIPE/SIGXFZ/SIGXFSZ defaults (where
available) as [Popen restore_signals=True][python-popen-signals]; Python startup
otherwise ignores them. Use standard signal.signal, preserving the caller's
existing policy rather than adding a signal handler or cancellation owner.

Restore the environment actually supplied at bootstrap exec from Linux's
[initial self environment][proc-environ], read privately before the target exec;
Python startup can otherwise add LC_CTYPE. This is the bootstrap's own initial
environment, not a later snapshot of another process. Pass it to os.execvpe so
native PATH search and its error selection stay with Python's existing library.
Use the same prepared Python as the command owner and qualify that actual tuple.

An ordinary per-invocation launch-error pipe follows [Popen's existing error-pipe
pattern][python-popen]. The bootstrap marks that descriptor close-on-exec. Only
an OSError from the actual os.execvpe call writes its numeric errno and exits;
bootstrap initialization failures are observer failures, not target errors.
The parent associates this pipe with its logical command. After the
existing root wait/cleanup, its bounded nonblocking errno-record decoding raises
the corresponding standard OSError(errno, strerror(errno), original_filename),
preserving its native exception subclass; it never waits for tracer-owned EOF. This is error notification, with no acknowledgment or child
release barrier. There is no second runner, public command or recording store.
Bootstrap exec is observer setup; only a subsequent successful target exec is
the original program body. No target exit1, duration or body is invented from
observer admission failure or bootstrap exit. Keep observer diagnostics separate.

Actual controlled probes compared direct Popen with this path for an absent
absolute executable, absent PATH name, permission failure, invalid executable
format, missing interpreter, a real target exit1, native SIGTERM and exact
environment preservation under a C locale. All eight preserved the native
exception/errno/filename or result/stdout/stderr, with both pipes drained. These
decide the integration mechanism. An independent SIGPIPE comparison then
reproduced the uncorrected Python-bootstrap difference and confirmed that the
existing Popen signal restoration restores the native negative signal result.
Full T011/native acceptance remains due.

#### Descriptor ownership and diagnostic separation

The existing run_logged source sends stdout to its open native log and merges
stderr into it. Keep that same stdout file for the observed invocation, but
send the tracer's stderr through a separate private diagnostic pipe to the
existing reader. Before original exec, the private bootstrap restores the
native merged policy with os.dup2(1,2). No tracer diagnostic enters the native
command log. This is routing at the existing Popen boundary, not another logger
or command runner.

The bootstrap closes its inherited observation-pipe write descriptor immediately;
the tracer keeps its own writer. It marks the launch-error writer close-on-exec.
Before restoring native stderr, it duplicates the diagnostic descriptor and marks
that backup close-on-exec too. Setup errors still use the diagnostic pipe; an
unexpected failure after stderr restoration restores that diagnostic descriptor
and re-raises, preserving the actual failure. Only the actual os.execvpe OSError
uses the numeric native-error notification above. Standard os.close, os.dup2 and
os.set_inheritable supply these operations. Every observer-owned target-side
descriptor is closed before or by successful exec. The initial native descriptors
are exactly those admitted by the original command owner, as fixed below; actual
native descendant descriptor inheritance remains unchanged. A native program or descendant cannot retain or write the
private trace transport.

Before native Popen, the separately owned common reader receives only the trace
and diagnostic read ends. After Popen, the parent closes its copies of those ends
and all private write ends, retaining only its launch-error read end and existing
native output file. The reader holds no native log or native pipe/jobserver end. Early observer admission
failure closes the trace/error writers with the observer and reports through its
separate diagnostic pipe. Original target-exec failure reports its actual errno,
closes the bootstrap descriptors, and leaves the native output empty. Success
leaves the target only its native descriptors, while the tracer retains its
observation and diagnostic writers until its own completion. The common reader
drains those two channels through actual capture completion without delaying the
native caller. The parent decodes the launch-error record at root return and
closes its own read end without waiting for EOF. Empty error data alone is not
proof of target execution; the actual successful exec observation identifies the
target body, and evidence not yet normalized remains pending.

#### Actual initial boundary and native descendant ownership

The [original focused owner][focused-owner] and [original CI ingress][triage-owner]
launch with Python's [close_fds=True, pass_fds=() defaults][python-launch-defaults].
Neither exposes a caller-supplied descriptor-list API. Preserve that exact boundary:
the observer's Popen also closes nonstandard caller descriptors, and its pass_fds
contains only the private observation/error transport descriptors. The bootstrap
removes those descriptors before the original target exec as specified above.
Do not add inheritance of arbitrary caller descriptors to this existing API.

This fixes the tracer side too. In the [selected strace source][strace-native],
startup_child forks at1743; the tracer branch calls redirect_standard_fds at1844.
That helper replaces its descriptors0 and1 with /dev/null and retains stderr2,
which is already the separate observer diagnostic pipe. Since the original QC
boundary admits no native descriptor above2, the tracer retains no native pipe
endpoint or native jobserver token endpoint. Its remaining descriptors belong
to observation. The native target keeps its original standard descriptors.

Put the one observer outside the selected configure/build/test/direct-entry
process tree. Native entries and nested CTest/Lake/helper calls attach their
semantic events through T002's existing inherited run/parent/context ingress;
they never start another tracer or route native child creation through a new
Python launcher. A Make, Cargo or test process creates its own jobserver and
other pipes after the tracer fork. Those descriptors are inherited only within
the actual native process tree; they are absent from the tracer's descriptor
table. Their original native closure, EOF, SIGPIPE, jobserver sharing and
process-group cleanup therefore remain under the same native owners.

This requirement includes real descriptor-bearing native children. Preserve
[Lean's '+' recursive Make recipes][lean-jobserver-native] and the existing
current-shell [with_env entry][lean-test-env-native]. Cargo's
[global jobserver acquisition][cargo-jobserver-owner] and
[child process builder][cargo-child-command] really use inherited descriptors;
retain those implementations and their native launch/configuration unchanged.
The selected Lean owner qualifies its actual recursive parallel build in its
existing preparation/CI tiers. The original [Cargo controls][cargo-jobserver-tests]
jobserver_exists, external_subcommand_inherits_jobserver, runner_inherits_jobserver,
makes_jobserver_used and jobserver_and_j remain unchanged and mandatory in the
separate post-T172 Cargo feature001 T004 full native qualification and QC T005
followthrough. Cargo T001 prepares and records actual Make; T004 requires actual
execution of all five controls, not early returns when Make is absent. Their
pinned bodies perform cargo check and cargo install of
fixture projects; they are not pre-core prerequisites or focused no-build cases.
A prepared generic pipe/Make check does not establish Cargo-specific acceptance.

The previous proposal passed additional native descriptors into the *initial*
strace invocation; its descriptor-set check did not prove lifetime preservation.
The independent review correctly demonstrated that strace retains such a pipe
writer and prevents EOF. Retain that failure as a regression against adding
that extra launch API. The corrected integration preserves the actual original
root closure rule and moves no native descendant into that closing boundary.
It adds neither a descriptor-transfer protocol nor a release/acknowledgment
barrier. No actual native jobserver workload is removed or reclassified.

The source/capability checks in the current run's
artifacts/existing-ingress-native-pipe-facts/results.json exercise that concrete
placement. The same EOF-sensitive body inherits a pipe opened in the observed
native tree, closes its writer and receives EOF with the original output and
exit0. A real GNU Make4.3 -j2 recursive '+' recipe acquires and returns the
actual native jobserver token, with identical output/exit0 and drained channels.
A deliberately inheritable descriptor opened outside the original QC boundary
is closed in both direct and observed calls, producing the same native EBADF
result; the adapter does not silently add a new inherited input. Earlier actual
launch-error, signal, target-side isolation and diagnostic-separation controls
remain required. Complete native qualification and implementation remain due.

#### Observations and clocks

The [strace6.8 printleader source][strace-native] samples CLOCK_MONOTONIC for
relative timestamps, including exit/signal output. Preserve the single stream's
order and integer-nanosecond deltas, accumulating every prefixed fragment before
unfinished/resumed joining. Summing those deltas supplies one observation
clock; do not sort separate files by wall time or substitute reader-arrival time.
Store the event endpoint meanings with each interval: observed process creation
or command-exec start, observed subsequent exec/termination, and native status.
These are durations measured under tracing, not kernel-internal birth clocks or
an estimate of untraced runtime. Tool/observer identity belongs to comparison
context. The native `-T` field measures a syscall and is not a compiler/test/body
duration; a parent interval does not supply its children's durations.

Use actual fork/vfork/clone results and native trace PIDs to associate descendants
with this one command; retain clone/thread and successful/failed exec distinctions.
An unfinished record and its resumed continuation belong to one native call.
Retain its original observed start and associate the result when it arrives;
children can emit output before the parent's resumed fork result. Repeated execs
and repeated PID occurrences remain separate recorded invocations. Native exit
and signal lines close the corresponding observed lifetime. A failed exec is an
attempt with its native errno and cannot create an executed target body. A perf
startup failure consequently has no fabricated target, while a target that ran
has its own observed start, end and result. Preserve relevant native evidence
with environment values removed before any persistent write, beside normalized
records, so parser decisions are inspectable without publishing raw environments.

The adapter normalizes the selected standard-tool output into T002's existing
event model and reader; it does not own a new event store, scheduler or tracing
framework. The inspected existing parser tools do not preserve this exact
single relative-clock stream and all required terminal/lifecycle records. Use
a bounded normalizer for the selected process filter inside the existing reader;
keep general syscall decoding and tracing in strace. The source comparison below
records the rejected parser paths. Unrecognized relevant output, truncation, missing starts or
terminals, observer termination, a broken pipe or failed shared-sink delivery
prevents complete-history acceptance. Preserve delivered observations, the native
command result and a separate incomplete-recording disposition. Do not invent
an end, zero duration or success for a missing event.

#### Context required by the actual builds

Bind each occurrence to the existing run, source/worktree revision, selected
toolchain, prepared environment and actual command/input context. Root context
comes from the execution owner. Actual child argv and observed directory changes
identify the invoked build command; native CMake/Make configuration and generated
rules supply source/target/flags, and existing native producers supply their own
semantic operation IDs and relevant inputs when available. The standard `-v`
exec decoder observes the child environment at the actual attempted invocation;
`-xx` encodes string bytes in hexadecimal, including the environment entries.
The existing reader decodes the selected entries with standard byte/hex and JSON
utilities, associates them with that same native PID/exec occurrence and retains
only the workload-relevant selected-input fingerprint. Native success/failure
remains attached to the invocation; no kernel-committed vector is claimed.

The actual native preparation owner declares the workload's relevant names in
its existing command/context configuration. Cargo bootstrap includes OUT_DIR,
HOST, TARGET, PROFILE, OPT_LEVEL, DEBUG, NUM_JOBS, CARGO_ENCODED_RUSTFLAGS,
CARGO_CFG_*, CARGO_FEATURE_* and DEP_* plus its declared build/config inputs;
the [actual custom-build owner][cargo-build-environment] supplies those per-child
values before its future timing producer exists. Lean/CMake likewise declares
the compiler/build environment inputs actually used by its pinned bootstrap.
The observer obtains their actual child values through exec decoding, rather
than assuming that each child inherited the root's values.

Use the existing input-record encoding with standard JSON serialization and
SHA256 for the selected name/value byte pairs; retain the selection and presence
information so unset and empty differ. This is the relevant subset, not a hash
or reconstruction of the entire ordered environment. The trusted reader drops
all unselected environment bytes and raw selected values before any log, native
evidence attachment or JSONL write, including diagnostics on parse failure.
Truncated or undecodable relevant inputs fail completeness. The raw tracer
stream exists only in the private pipe, never as an unfiltered trace file.
Actual same-argv/same-cwd concurrent-child probes changed QC_BUILD_INPUT and
OUT_DIR after fork: the selected decoder exposed A/B at the correct child PIDs,
matching each independently observed native output. This establishes the missing
information source without relying on an unbuilt Cargo/Lake producer.
Preserve native overrides and distinct concurrent invocation occurrences.
Qualification must vary real source, flags, target, working directory and a
relevant environment input independently and show that the comparison records
identify those changes. A bootstrap cannot require a future Cargo/Lake semantic
producer that has not yet been built.

The earlier draft's reconstruction of kernel-committed argument/environment
vectors, duplicate environment ordering, every loader/interpreter file, inode/
mount generations, kernel task pointers and arbitrary nonleader-exec identity
was added by the planner rather than required by this workload. Remove those
requirements and their BPF probes. The required full constituent measurements,
relevant inputs, native outcomes, interruption and durable history remain.

For Lean's actual non-Lake bootstrap, the complete native receiving task covers
first configure, compiler identification and queries, try_compile, generated
compile/link/custom work, archiver/ranlib, recursive Make, ccache miss children
and actual perf targets. Native in-process acquisition/extraction, CTest fixtures,
test bodies, Lake jobs and mathematical calls retain their separately specified
start/end hooks. Process lifetimes cannot replace those semantic observations.
Cargo's later receiving task similarly qualifies its actual compiler/build-script
bootstrap, then its complete in-process unit producer. No compiler view or change
to native scheduling, cache selection, jobserver or exit semantics is introduced.

#### Fixed implementation controls and publication

The existing tests/test_focused_test.py owns six native controls, fixed before
implementation. They use actual prepared commands and independent known inputs:

1. `test_native_process_observer_lifetimes`: overlapping already prepared native
   commands, including successful, exit7 and signalled children, have their own
   observed intervals and native outcomes. The focused case builds nothing.
2. `test_native_process_observer_descendant_identity`: nested and concurrent
   commands retain actual parentage, full relevant argv, directory changes and
   separate occurrences. Known input/source/flag/target/environment changes map
   to the correct invocation; an unrelated sibling is not attributed to it.
   Include identical argv/cwd with independently varied relevant child environment
   after fork, exact PID association, selected-input comparison and absence of raw
   environment values from persisted records, attachments and error diagnostics.
3. `test_native_process_observer_reader_delay`: delayed consumption preserves
   the captured stream's observation timestamps and intervals; only reader/
   delivery times change. Include immediate root/child completion and native
   unfinished/resumed output. Receipt time is never the measured start/end.
4. `test_native_process_observer_finite_cut`: a separately session-owned native
   descendant outlives its root and original one-second budget, then exits7 after
   three seconds. Direct and observed callers retain the same root result/output
   and original bounded return before that survivor ends. The same run initially
   retains pending observations, then its actual child terminal and capture closure;
   only the independent test harness waits for that later completion. Preserve
   the existing cleanup result and distinguish actual original-target execution
   from pre-target failure. Keep the pinned native ProcessSpawn controls unchanged.
5. `test_native_process_observer_loss_and_interruption`: actual command-group
   cancellation, observer termination, truncated relevant output and shared-sink
   failure retain native outcomes and delivered starts while rejecting incomplete
   history. Exercise both timeout124 and interruption130 while a separately
   session-owned child survives; only the original native group is cancelled, and
   caller return does not join observation drainage. The existing reader retains
   the actual later terminal, or explicit incomplete capture on actual reader/sink
   failure. No command cancellation prematurely kills the tracer or reader.
6. `test_native_process_observer_admission`: the actual unprivileged prepared
   tuple, concurrent callers, startup/exec failures and unsupported/missing tool
   cases preserve each existing command owner's contract and separate recording
   result. Exercise actual ci-triage.run as well as run_logged: retain the former's
   inherited cwd/stdin/group, merged logfile, raw-15 and OSError-to-log/127 path,
   and the latter's distinct focused wait/cancellation/status behavior. Compare
   enabled/disabled native outputs, statuses and relevant artifacts.
   Direct original launch cases cover absent absolute/PATH executable, permission,
   invalid format and missing interpreter; preserve the actual OSError subclass,
   errno and original filename. A real target exit1 is distinct from those launch
   exceptions and from observer/bootstrap failure. Qualify exact environment,
   descriptors, PID/parent and native signals across the exec-only bootstrap.
   Match the enabled/disabled native descriptor set and merged output; no private
   trace/error/diagnostic descriptor survives target exec. Exercise early observer
   admission, bootstrap initialization and original native launch failure, with
   separate diagnostics and complete channel closure.
   Preserve the original root close_fds rule and qualify the EOF-sensitive body
   with pipes inherited inside the native tree. Run actual recursive Make
   jobserver participation under one
   outer observer using a prepared Make recipe whose child only exercises the
   token and performs no compilation or installation; no nested launcher/tracer
   may alter those descriptors. The original Cargo jobserver controls run unchanged
   in post-T172 Cargo T004 preparation/full CI, not this focused pre-core case.

The exact focused route remains `just test-file tests/test_focused_test.py CASE`
for each selector. Explicit preparation and the existing full CI tier additionally
qualify an independent tiny CMake/Make/compiler fixture, including a failed
compile and a reused target; no build or installation is moved into a focused
or staged/outgoing hook. Each native producer's complete controls stay at its
actual position: Lean qualification precedes selected-core use; all original
Cargo build/install and jobserver cases remain in its post-T172 receiving unit.
The full native producer/control matrices remain additional acceptance. No synthetic event stream substitutes for real native conformance.
T011 implements, qualifies and publishes the complete adapter through the existing
QC release/evidence route before the separate Lean implementer starts T001.
The separate Cargo implementer consumes that same release after CAS T172.

Standard-tool comparison is tied to the required observations. CMake3.28.3 lacks
the later native instrumentation API; the inspected later snippet path also
publishes after return and cannot alone supply interrupted starts. Completion
logs, syscall aggregates and outer timers do not cover the actual constituent
work. Strace's standard own-child mode provides the missing process observations
on the prepared host, while existing native hooks retain in-process semantics.
No kernel/bpftrace upgrade, added privilege or new collector is prerequisite.

The bounded parser comparison inspected [strace-graph][strace-graph] (wall-time
patterns, omitted terminals and a3.5 elapsed scale), [strace-log-merge][strace-merge]
(wall-time sorting, no lifecycle validation), [stracetools][stracetools-parser]
(wall-time/now fallback and skipped parse errors), [stracepy][stracepy-parser]
(resumed timestamps replace starts), [strace-process-tree][strace-tree-parser]
(absolute floats, skipped orphan resumes and missing signal terminals), and
[strace-parse.rs][strace-rust-parser] (microsecond scaling of nanosecond fractions
and no killed-by-signal terminal). None fits this selected stream unchanged.
These concrete mismatches justify the small existing-reader adapter, not a new
general parser dependency or execution subsystem.

### T007: docs/configs, shared QC and CI preparation

The [docs/config profile][docs-owner] invokes `lychee` for selected tracked files;
staged/outgoing checks delegate to the shared `_local-check`, and CI delegates
to `ci-triage.py`. The [QC-tooling profile][tooling-owner] already uses the native
Python checks and pytest, plus its configured analysis commands. Select T002's
ordinary command-boundary recording at each actual Check.command execution,
using the CI-specific native policy above and preserving caller `-d .`, arguments,
inherited group/stdin, raw result and existing error handling; use T003/T004/T005/T006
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
formal010 T014 and cas001 T160. Contract T036 uses its existing compatible T022
baseline and the released outer-command interface before its own first setup/check,
then precedes contract001 T001/T002 and contract002 T001/T007. Leaves089 T001
adopts the ingress at its actual prepared test/native-call boundary before its
first port invocation. Formal010 T014 completes existing-caller native-check
adoption before mathematical T001 and before resident-producer T015; CAS160
owns its native-check adoption before first use. Contract001 T003 reuses T036 after
core002 T007; leaves000 T001 completes its adapter after the first compatible
089 T001 port. None supplies the producer's independent fixture acceptance. The shared
[timing graph][graph] records these acyclic dependencies.

T004/T005/T007 complete the remaining profiles through the same shared publication
interface, consuming the same complete T011 native observer and, for Rust, complete T012 prepared native selection. T010 retains T012 and the
entire current profile/work-kind matrix, failed,
interrupted and concurrent runs, source/input comparison and fresh-checkout durability.
Its full release feeds AI000 T002–T003, leaves000 T003 and contract
[feature001 T035][contract-tasks] after T003's full harness reuses T036's first adoption, governed by the
contract repository's sole feedback specification. Cas T056 consumes both complete
integrations. No producer required to complete T172 may depend on T172. The complete joint Cargo T001–T004
and QC T012 unit and resulting Rust/full-profile closure follow T172; complete T011 precedes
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
[strace-native]: https://github.com/strace/strace/blob/v6.8/src/strace.c
[lakeprof-native]: https://github.com/Kha/lakeprof/blob/4b456daea316fae73974c468e52b9b1807f6007d/lakeprof.py
[lakeprof-consumer]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/tests/bench/build/README.md


[lake-cli]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/CLI/Main.lean
[lake-env]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/lake/Lake/Config/Env.lean


[strace-manual]: https://github.com/strace/strace/blob/v6.8/doc/strace.1.in
[strace-execve]: https://github.com/strace/strace/blob/v6.8/src/execve.c
[strace-graph]: https://github.com/strace/strace/blob/v6.8/src/strace-graph
[strace-merge]: https://github.com/strace/strace/blob/v6.8/doc/strace-log-merge.1.in
[stracetools-parser]: https://github.com/Alex-XJK/stracetools/blob/5978a73e81fa2d13eb6a992e5348ee1abe9a7001/stracetools/parser.py
[stracepy-parser]: https://github.com/bmwcarit/stracepy/blob/5db2ddc28bb6c6c507fa94eff8d9ca63fe005f14/stracepy/strace2csv.py
[strace-tree-parser]: https://github.com/mgedmin/strace-process-tree/blob/c5624648334f5b423dbb1a610239053533f94b7f/strace_process_tree.py
[strace-rust-parser]: https://github.com/rbtcollins/strace-parse.rs/blob/cefaee7c75e2a0f98bcf9372975807ead70432e4/src/lib.rs

[python-execvpe]: https://github.com/python/cpython/blob/v3.12.3/Lib/os.py#L582-L622
[proc-environ]: https://man7.org/linux/man-pages/man5/proc_pid_environ.5.html
[python-popen]: https://github.com/python/cpython/blob/v3.12.3/Lib/subprocess.py#L1848-L1958
[python-popen-signals]: https://github.com/python/cpython/blob/v3.12.3/Lib/subprocess.py#L1760-L1768
[cargo-build-environment]: https://doc.rust-lang.org/cargo/reference/environment-variables.html#environment-variables-cargo-sets-for-build-scripts

[python-launch-defaults]: https://github.com/python/cpython/blob/v3.12.3/Lib/subprocess.py#L807-L814
[lean-jobserver-native]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/src/stdlib.make.in#L64-L103
[lean-test-env-native]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/tests/with_env.sh.in
[cargo-jobserver-owner]: https://github.com/dzackgarza/cargo/blob/7eba9fe95aa9abbde5f1b15cdb27cc7e7e8d6e4e/src/context/mod.rs#L249-L291
[cargo-child-command]: https://github.com/dzackgarza/cargo/blob/7eba9fe95aa9abbde5f1b15cdb27cc7e7e8d6e4e/crates/cargo-util/src/process_builder.rs#L219-L225
[cargo-jobserver-tests]: https://github.com/dzackgarza/cargo/blob/7eba9fe95aa9abbde5f1b15cdb27cc7e7e8d6e4e/tests/testsuite/jobserver.rs

[lean-process-spawn]: https://github.com/leanprover/lean4/blob/97c12b4b3a30da846df0acb6ea9bedffa21428ea/tests/elab/ProcessSpawn.lean

## T012 design: prepared libtest through the existing public focused entry

### Actual source and user-facing need

The current shared runner at focused_test.py blob `da24de2401b09f9c5bb089e22759fc7438dc5974` exposes only bun, pytest, mocha, vitest, playwright and node-script; its `--launcher` belongs to prepared Mocha. Its existing file checks admit Python or JavaScript/TypeScript according to those modes. It has no prepared native Rust entry. The existing `run_logged` owns the focused process bound, retained output and native outcome; the later report checks already reject missing or empty native reports. Extend those actual owners.

The receiving Cargo plan at `c135e3c794593c01dd60c28f2990e3ffb1dd20d1`, [feature001 tasks](https://github.com/dzackgarza/cargo/blob/c135e3c794593c01dd60c28f2990e3ffb1dd20d1/specs/001-native-build-observations/tasks.md), now assigns actual compiler-artifact harness discovery, fixed native selectors, verified archive consumers and first-use macro/test-support observation attachments. This is a local task-bearing candidate awaiting publication, not an existing product capability. Its independent plan review `1fe7fe9e` identified the earlier false prepared-entry assumption. Its native source evidence is `f751bd70/cargo-plan1-native-harness-source-evidence.json` (SHA256 `8be42fee4c284091ba80af5ec6afffc45de3e3158af90625aa252ec990a67a49`). The compiled harness can embed its Cargo fixture path, nightly eligibility and temporary-root configuration; the outer driver is insufficient identity evidence. Cargo owns preparation and those bindings; the common focused owner must accept the actual prepared executable.

An ordinary developer prepares the native harness through its private owner, then names one exact native case through the existing shared focused entry. The entry runs that existing binary once, preserves the native result and complete output, and records the actual caller/context. A private Cargo qualification command can use the same native-report validation after its own execution without acquiring a new focused timeout or execution policy. Neither interaction asks the developer to run another scheduler, recompile inside the focused command, or manually reconstruct a report.

Primary native authority is [the Rust compiler test-harness documentation](https://doc.rust-lang.org/rustc/tests/): `rustc --test` builds an executable linked to libtest; `--exact` matches the complete native test name. Native JSON is line-delimited and its reporter and `--report-time` require `-Z unstable-options`. Qualify the already declared dated nightly compiler tuple independently; do not infer compatibility from another compiler/channel or use a stable-channel override as qualification. The native report is stdout output; deprecated `--logfile` is not the selected JSON-report contract.

### Selected public interface and ownership

T012 extends the existing installed `ai-test-focus` entry with one native mode, rather than adding a new command or Cargo-specific dispatcher:

`ai-test-focus --runner libtest --file <repo-local.rs> --case <literal-native-name> --prepared-executable <absolute-binary> --prepared-executable-sha256 <expected-digest>`

The source file remains literal existing caller-repository provenance and is not advertised as a native file filter. Exactly one nonempty literal case and an existing digest-matching prepared executable are required. Pass the name as one native argument with `--exact` and the qualified native JSON/time options. Reject incompatible current-runner options; retain the existing caller lock, focused default60s bound, full native output, native status, timeout/interrupt behavior and cleanup owner. Preparation, build and installation of the harness or producer are absent from this entry. A selected native case's intrinsic fixture operation is not hidden harness preparation; the five Cargo jobserver build/install controls stay under their post-core private preparation/CI owner and governed budgets.

A single pure report validator in the same existing module consumes the retained native stream and actual native status. It requires exactly one matching nonignored native dispatch and terminal plus a complete consistent native suite/process outcome. Native expected-panic and wrong-panic classifications remain authoritative. Missing/malformed or inconsistent events, no case, multiple cases, another case and ignored-only output cannot establish successful focused execution. Preserve native reporter data separately from QC-owned log header/footer metadata, using the existing output/record ownership; no second general parser, test registry or store is introduced.

The same installed entry exposes a mutually exclusive report-only mode:

`ai-test-focus --runner libtest --file <repo-local.rs> --case <literal-native-name> --check-libtest-report <captured-native-report> --native-status <actual-status>`

This mode rejects execution-only inputs and performs no preparation, process launch or history ingestion. It uses the identical pure validator, signals invalid/incomplete selection or native failure, and does not replace the native result already retained in the caller's existing evidence. For private exact-case qualification, the Rust/CI owner registers its live native source before execution, then executes its own command under its own native policy, retains its actual report/status and verified source/compiler/harness identity, and invokes this pure report-only entry. It is not required to import a Python package from an isolated tool environment or inherit the focused60s policy. Public and private users therefore share the report contract without sharing inappropriate execution policy.

### First-use native case and fixture history

T012 is also the complete first-use libtest observation adapter for its own qualification and for the receiving Cargo work that runs before QC T005. The exact source resolution is Cargo `f751bd70/cargo-first-use-case-fixture-resolution.md` (SHA256 `3f70711fd6ed22a73e17b262c09724588b8cd2526b4d97b780531d59e5b89650`); its adjacent `cargo-first-use-case-fixture-sources.json` (SHA256 `78d00bc223aacb22449261b10c5af082b7f089e3bd1eb0773cffa32b6e49fcc9`) retains the primary excerpts, URLs and blob identities. These are source findings for future implementation, not recorded test results.

At the existing public focused owner, register the actual native JSON output source and its caller/harness/case context with the already-running T002 run-owned reader before the native invocation. T012 adds the native libtest decoder and observation mapping to that same reader/normalizer. It incrementally records actual dispatch, terminal native outcome, actual case duration and separate suite duration into the same run, preserving available unfinished/interrupted evidence. The normalizer follows retained native output using the original output owner and does not acquire native scheduling, cancellation or caller-wait ownership. It adds no collector, reader process, history store or replay pass.

Existing private Rust/CI execution uses that same published live native-source attachment before its unchanged native command, retains its original policy and budget, and supplies the actual native result at its finite cut. The actual released T002 native-ingress interface remains authoritative; Cargo does not invent another attachment spelling or import private Python internals. Private full-suite captures retain native concurrency and every reported case; the exact-one predicate is used for the designated single-case controls, while the complete ordinary suite retains its original acceptance. The subsequent report-only check remains pure validation: it neither creates missing observations nor re-ingests or duplicates the run's history. A final report file plus an outer process interval alone cannot pass first-use acceptance.

The selected rustc `cb1dc3302d6e598161c726988f4a6257fe5f2a74` supplies precise meanings. In `library/test/src/lib.rs` (blob `eea136c4`), TeWait is sent before run_test at410–412/436–439, while725–740 measures an Instant around the actual runnable and then applies native panic/result classification. `console.rs` (blob `b337fa78`)267–276 forwards dispatch and the actual CompletedTest.exec_time. `formatters/json.rs` (blob `df62d0fd`)20–26 writes complete lines,40–55 emits the native case seconds,109–114 emits named started, and198–214 retains suite duration separately. Normalize started as dispatch, never an actual body-start timestamp. Preserve the exact reported native case duration; reader receipt differences, outer elapsed time and suite duration cannot replace it. Intended completed measured controls require a valid actual exec_time; ignored, spawn-failed and interrupted cases retain their real no-execution or incomplete state without an invented terminal or duration. No Rust/libtest fork is required.

Actual owned fixture and nested-operation observations enter the released common native ingress at their own monotonic entry/return-or-unwind boundaries before their first exercise. T012's small independent rustc fixture includes real owned setup and nested work with these attachments, instead of proving only outer/test-level timing. The separate Cargo T001 implementer attaches its actual existing test owners before the first C01 or other affected case: `crates/cargo-test-macro/src/lib.rs` before paths::init_root256–264; existing per-test TLS/TestIdGuard in `cargo-test-support/src/paths.rs`64–96; actual ProjectBuilder::build328–368 and exercised template/file setup/update helpers; TestEnvCommandExt::test_env1403ff including its real cold rustup query; and actual Execs run/match_process/match_output1033–1211 boundaries. Preparation builds the attached harness before any such case is invoked. Existing product CARGO_LOG/Chrome tracing does not supply these test-support observations.

Use the canonical native case identity from the macro's module/function information and compare it to the actual native JSON name. Pinned `compiler/rustc_builtin_macros/src/test.rs` (blob `ed90d669`)257–261/295–302 excludes the crate-root component when building that name. Retain the existing per-test context and cleanup; do not use process-global current-case state or assume a thread name. Explicitly propagate the published common context at existing threaded_timeout1682–1688 and actual child-launch boundaries, including the cold setup query, while preserving ordinary environment cleanup/channel behavior. Distinguish cold setup from reuse, fixture/helper intervals from child-body intervals, and raw child status from expected-status assertions and libtest outcome. run_output only asserts existing output, build_command does not launch, and spawn failure creates no executed child. QC T011 retains actual descendant-process lifetimes; these semantic hooks do not replace it or alter Cargo T002/T003's native unit/result/delivery design. No every-function or universal instrumentation requirement is added.

Independent acceptance must show native dispatch and already-completed real setup/nested observations through the same ordinary reader while a controlled latch keeps the case running. After the actual native terminal, compare the normalized case duration to that emitted exec_time. An interrupted case retains its durable dispatch/helper observations and incomplete state, with no fabricated final duration. Include setup failure, expected nonzero child with passing native assertions, failing assertions, panic/unwind, cold/reused initialization, concurrent cases using the same helper, actual helper-thread context propagation and recording failure distinguished from native outcomes. The exact-selection/digest/private-policy controls remain mandatory. Cargo T004 still qualifies C01–C12, all five unchanged Make-present jobserver cases and the whole native suite; T005 uses the same attached fresh-consumer harness for archive C13. Neither this shared adapter nor these first-use helper attachments wait for downstream QC T005.

### Alternatives compared

A bare prepared harness already supports native exact selection but does not implement this repository's shared lock, logs, context and selected-result validation. A Cargo-specific wrapper would duplicate those existing shared owners. Using ordinary `cargo test` as the focused entry would permit harness preparation in the focused invocation and would not prove which compiled executable its fixtures exercise. Keep Cargo's ordinary complete native suite at its existing private/CI boundary.

[cargo2junit0.1.15](https://docs.rs/crate/cargo2junit/0.1.15/source/README.md) is an existing JSON-to-JUnit command; its published package [is not a library](https://docs.rs/crate/cargo2junit/0.1.15). It is appropriate for report conversion. That conversion alone does not supply the requested prepared-executable identity, expected exact case, native status agreement or native dispatch/terminal qualification; these remain this entry's acceptance obligations. Converting first would still require native lifecycle validation for the shared history and an additional prepared conversion command. Retain the actual native JSON, use the standard JSON decoder, and keep this bounded validation beside the existing JUnit/native result checks. This is a selected integration design, not a new reporting framework or a claim that a converter is generally unsuitable.

### Independent qualification and dependency order

A small real Rust libtest fixture, privately prepared with the declared compiler using `rustc --test`, qualifies this entire interface independently of Cargo's future producer. Complete controls cover exact pass/fail, expected/wrong panic, ignored/zero/wrong/multiple selections, literal metacharacter negative selection, malformed/missing/inconsistent reports, correct/wrong digest, timeout/signal, lock behavior, absence of preparation inside focused execution, report-only option rejection and absence of launch, and real private Rust/CI reuse under its original policy. The real latched, interrupted and fixture/nested controls in the first-use section are mandatory before receiving Cargo execution. Retain every complete native suite and all five unchanged non-skipped Cargo jobserver controls at their assigned owners. The focused fixture does not close that later full qualification.

After published QC T002/T011 and CAS T172, the separately allocated QC and Cargo implementers co-develop one complete qualification unit: T012 and Cargo001 T001–T004. The independent rustc fixture establishes the public ingress/validator first; actual Cargo macro/test-support/nested hooks and the required native producer sources are present before any affected case. Both owners complete only after all original controls and the actual maximal-feature/native matrix pass. Cargo T005 then publishes the tested primary release, QC T005 consumes it, and full QC T010 retains T012 and every original profile/work-kind obligation. Neither the early fixture nor a partially available interface closes a constituent task. The first-core T009 capability and CAS T172 remain independent of T012. The governing AI spec/research/graph and receiving Cargo tasks must reflect this complete distinct-owner order before full planning delivery.

### Central Rust coverage for the selected Cargo source

The later T012 release also owns the source-compatible correction to the existing private Rust test and Clippy gates. This is a material design decision, subject to independent design and specification review. The prior task-only native-CI-union substitution did not preserve the central feature-coverage obligation: upstream CI and QC's feature coverage are distinct and both remain required. Constitution R3 assigns this correction centrally; R4 does not authorize dropping valid nondefault features.

The actual source is [Cargo7eba9fe Cargo.toml](https://github.com/rust-lang/cargo/blob/7eba9fe95aa9abbde5f1b15cdb27cc7e7e8d6e4e/Cargo.toml) with its exact Cargo.lock and the already selected Rustcb1dc3302d6e598161c726988f4a6257fe5f2a74/nightly-2026-12-12-x86_64-unknown-linux-gnu tuple. The declared default selects http-transport-curl. The source comment requires exactly one HTTP transport. The locked gix0.90.0 forwards the two transport features to gix-transport0.62.0; that dependency's blocking connect implementation selects Curl when curl is enabled, and Reqwest only when reqwest is enabled without curl. It does not establish a compile-error rejection of the combined selection. A combined build therefore cannot establish actual Reqwest-dispatch coverage. The defect to reproduce is this coverage failure; do not prescribe or fabricate a compiler failure.

The root's additive features are vendored-openssl, vendored-libgit2, all-static and jemalloc. all-static includes both vendored features and curl's static-curl/force-system-lib-on-osx features. The optional cfg(not(windows)) openssl and openssl-src dependencies also supply implicit root features: all-static activates openssl, while openssl-src must be selected separately. The source census found no root cfg(feature="default") branch. Jemalloc is selected by the Cargo binary's actual global-allocator declaration. The exact locked source, target predicates and resolved dependency closure remain part of qualification; a feature label alone is insufficient.

For the already selected Linux tuple, the following two package-only configurations are the maximal source-admitted root feature closures. Run both complete native test invocations and both complete all-targets/deny-warnings Clippy invocations through the existing private owners:

| Configuration | Feature arguments appended to the original affected-package command |
| --- | --- |
| Curl with every additive root feature | `--features all-static,jemalloc,openssl-src`, with the ordinary default enabled |
| Reqwest with every additive root feature | `--no-default-features --features http-transport-reqwest,all-static,jemalloc,openssl-src` |

Use the actual root manifest and `-p cargo` so unrelated workspace dependents cannot reenable the default Curl transport in the Reqwest row. Preserve the original native test scope, and preserve `--all-targets -- -D warnings` for Clippy. The other discovered compatible package manifests retain their existing all-features commands. In particular, benchsuite, resolver-tests, xtask-bump-check and xtask-lint-docs have their own default-enabled Cargo dependencies; their unchanged native jobs remain separate. Do not apply a workspace-wide Reqwest switch or remove these packages to make that row pass. The two maximal closures retain every source-valid nondefault root feature under each transport; the original all-features gate did not require an exhaustive feature powerset, and this repair does not add one. Original default-feature jobs still cover the ordinary published producer.

Preserve the complete upstream native command union from [main.yml](https://github.com/rust-lang/cargo/blob/7eba9fe95aa9abbde5f1b15cdb27cc7e7e8d6e4e/.github/workflows/main.yml), blob ceaf18a3f3f02f765cbf8b8aa1f0d1d279ac4453, in addition to those central maximal-feature checks. This retains every source-required workspace/package, unstable, schema, wasm, resolver, bench, build-std, Clippy, documentation/semver, MSRV, timing-report and other native workflow row with its original platform/toolchain, source setup, public-network, external-tool and container conditions. Exact commands remain at the existing T012 task owner. Preserve every remaining QC check, original manifest, native outcome and caller execution policy. A passing default/native-CI union cannot substitute for the two maximal-feature rows, and their success cannot substitute for any upstream row.

The matrix is scoped to its actual compatible target, compiler, manifests, lockfile and source feature/dispatch contract. The pinned jemalloc build explicitly rejects only its declared unsupported targets; its OpenBSD/MSVC warnings do not prove incompatibility. Cargo's target-conditioned OpenSSL source must be evaluated for any other required target rather than applying the Linux row blindly. curl-sys gives force-system-lib-on-osx precedence on Apple, so all-static does not justify claiming that every linked artifact is static. Preserve other originally required target/platform coverage and qualify its valid maximal feature closures from that target's actual source predicates. Failure on a source-valid configuration requires repair at its actual owner; it never authorizes omission, a default-only retry, an invented target exclusion or weaker warning policy.

Eligibility is a centrally checked source-compatibility condition at the existing `_cargo-test`, `_clippy` and `scripts/ci-triage.py`/Check.command owners. It binds actual relevant feature/target declarations, lock resolution, transport dispatch source and native-policy inputs plus compiler/target identity. Planned instrumentation revisions remain eligible when those relevant inputs still satisfy the fixed contract; arbitrary relevant drift fails unsupported compatibility before a reduced matrix can run. A consumer flag, environment export, repository name, pathname or selected mode cannot grant eligibility. Ordinary compatible Rust callers retain all-features coverage. Keep ordinary `just test-ci` delegation and existing native command/result handling; no consumer exception, fallback, new dispatcher, registry, runner or feature-policy file is added.

Qualify this correction in one complete cross-repository unit comprising QC T012 and the already coupled Cargo001 T001–T004, with separate implementers at each owner. Their external inputs are the complete published QC T002/T011 interfaces and CAS T172. Source-only feature analysis and the independently rustc-prepared QC fixture may precede actual Cargo execution; neither closes T012. Before the first affected Cargo case, both owners install and qualify the actual live ingress/normalization, Cargo macro/test-support fixture and nested-process hooks, and the native producer sources on the compatible prepared tuple. Then use that real checkout under the existing fixture-caller owner, the declared compiler, actual resolved features and actual compiled producer/executable/harness identities. The existing `git_auth::http_auth_offered_gitoxide` native test reaches Cargo's oxide fetch, remote.connect and the locked transport branch, performs actual HTTP connections and retains its existing expected native status/authentication assertions. Run it unchanged against the actual prepared producer for each exclusive feature closure, retaining its existing intentional nightly-masquerade regression control and the complete original test suites separately. That historical test control does not qualify the new producer's compiler/channel. Inspect the resolved feature closure so a nominal Reqwest row with Curl reintroduced cannot pass. Exercise actual compiled feature-dependent assertions for every nondefault root feature, including jemalloc and implicit openssl-src, and actual native build/input/output evidence for selected vendor behavior. Preparation explicitly fixes and records relevant native build overrides; an override that defeats a required feature cannot silently certify its exercise.

Independent negative controls must demonstrate that the original combined selection/default-only substitute misses the required Reqwest or additive-feature coverage, and that the corrected real affected-source gate catches actual failing tests and deny-warning Clippy cases gated by the exclusive Reqwest and additive features. Keep ordinary additive-caller controls as well, unsupported-source/feature/target drift, consumer-setting attempts, genuine compilation/test failures and native result preservation. These are real source-compiled caller tests, not mocked argv, metadata-only checks or a generic fixture standing in for Cargo. All preparation and full qualification remain private/CI work; the public focused command still executes one already prepared native case and does not acquire a matrix or preparation step.

The primary Cargo producer/library/harness/archive and fresh C13 acceptance keep their separately fixed ordinary-default/Curl tuple. Maximal-feature qualification uses its own actual prepared artifacts and cannot silently relabel or replace that primary release. T012 and Cargo001 T001–T004 complete together only after their entire existing prepared-libtest/native-history, actual source-bootstrap/producer, C01–C12 and central feature/native coverage acceptance succeeds on that tuple. No constituent task is closed on an early interface, prepared fixture or source-only analysis. Cargo T005 then publishes and freshly qualifies its primary release before QC T005 consumes it; full T010 retains the complete result. Neither the coupled unit nor Cargo publication waits for the later QC T005 consumer. This replaces the earlier T012-complete→CargoT001 ordering: the real HTTP case itself calls setup_failed_auth_test, ProjectBuilder::build, test_env and Execs::run, so scheduling it before those actual hooks would lose required first-use observations. The independent small QC fixture still proves its own interface without future Cargo events; it does not substitute for the actual affected-source controls.

Source reconstruction is retained in the separate Cargo owner's f751bd70 artifacts: `cargo-plan3-locked-feature-source.json` (SHA2565168d72637677a8e113fff490661875e0707190dd2282a17e51f867a5c62d2d5), containing eight Cargo.lock-checksum-verified crate archives and their native source; and `cargo-plan3-root-feature-cfg-census.json` (SHA25670b97cad0788ad690c29b737258b155e92c0f30e3a9c0d2bfcb312f738701ab6), containing the Git-blob-verified root/workspace manifest and source census. The compact owner derivation is `cargo-plan3-feature-coverage-note.md` (SHA2560d06f85e3f340e33f52df2b5e11317a4756fd995f7400b174bf48b367293d6cc); its exact native transport bodies/tests are separately retained under the same artifact owner. These source deductions prescribe future implementation and native qualification; they are not evidence that this planning run performed those builds or passed those cases.
