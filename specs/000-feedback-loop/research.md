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

### Required native source-owner producer

The pinned source does not provide the complete observation interface that T006
needs. The smallest source-level candidate is an optional native observation
sink at the existing Lake execution boundaries: actual fresh-action start and
outcome in `Build/Common.lean`, actual cache/fetch/reuse decisions, and original
job identity/outcome before `Job/Register.lean` renews it or `Build/Run.lean`
filters its report. Reuse native job/context identity; preserve scheduling,
memoization, cancellation and results. A public configuration/entry point must
make these observations available to the QC adapter. This is an implementation
obligation in the Lean/Lake source owner, not a currently available public API
or a QC-local change to a consumed dependency.

The coordinator must establish the actual source repository and create its own
spec and decomposed tasks for a separately allocated implementer before final
plan publication. This design identifies the source boundary and does not
claim those future task-stage artifacts are already published. The receiving
producer must publish an exact tested
Lean/Lake revision/interface, with cold build, cache reuse, changed dependency,
failure and interrupted-work controls; QC T006 then consumes that release.
The owner/task locator is presently unresolved and must be replaced with real
receiving task IDs and an explicit dependency before final plan publication.
No fork, toolchain installation or native implementation is performed by this
planning change. The current QC source comparison does not claim the missing
producer is complete.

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

## Remaining profile closure

The captured [CI profile selection][triage-owner] includes Python, Sage, Lean,
Bun, Bun/Playwright, Bun/Python, Rust, docs/configs and QC-tooling. The focused
runner's native branches are pytest, Bun, Mocha, Vitest, Playwright and standalone
Node scripts. Its JUnit handling presently checks counts/status; it does not
supply missing nested durations. The later adapters retain this entire matrix:

| Owner task | Existing native surface retained | Complete remaining obligation |
| --- | --- | --- |
| T004 | [Bun recipes][bun-owner], the actual focused native reporters, caller-selected scripts and browser app-boot | Preserve whichever runner the caller actually selected, consume its real reports/events and instrument actual preparation/construction/nested work. A standalone Node script has no native JUnit/test count; do not fabricate one. |
| T005 | [Rust recipes][rust-owner]: actual Cargo build/test commands for each discovered manifest | Preserve native build/test outcomes and observe their actual constituent work. Do not assert an existing per-test JSON/timing export where the current command has none; integration must provide the missing observations. |
| T007 | [Docs/config recipes][docs-owner], [QC-tooling recipes][tooling-owner], shared checks, CI preparation and nested delegation | Record the actual selected link/config/build/analysis operations and their nested work through the same publication interface. Python already present in QC-tooling uses T003; it is not introduced into other profiles solely for timing. |
| T010 | All T001–T009 profiles, work kinds and execution paths | Execute the complete matrix and publish its actual release. A core-ready T009 release cannot mark these remaining paths complete. |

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
The selected-core clauses of contract001 T001/T002, contract002 T001, leaves089
T001, formal010 T001 and cas001 T160 require that release before their first
setup/build/check. Contract001 T003 and leaves000 T001 integrate the same tuple
with their real harness/feedback consumers; their final acceptance is not a
circular prerequisite of preparing the first port. The shared
[timing graph][graph] records these acyclic dependencies.

T004/T005/T007 complete the remaining profiles through the same shared publication
interface. T010 retains the entire current profile/work-kind matrix, failed,
interrupted and concurrent runs, source/input comparison and fresh-checkout durability.
Its full release feeds AI000 T002–T003, leaves000 T003 and contract
[feature001 T035][contract-tasks] after the initial T003 adoption, governed by the
contract repository's sole feedback specification. Cas T056 consumes both complete
integrations. No producer is gated by T172; no unselected adapter becomes an accidental
core prerequisite. No original all-profile obligation is omitted or marked complete.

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
