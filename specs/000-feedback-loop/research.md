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

## Selected implementation boundary

Extend those existing producers/readers with one shared run/child context and
native event integration. Preserve exact native outcomes, selectors, caller
root and process ownership. Capture setup, fixtures, build, construction and
nested work where they run. Each existing profile retains its own native tools;
no profile receives pytest merely to generate history. A surrounding command
duration does not substitute for missing constituent observations.

The shared contract is defined at ai feature000 and its existing global runbook.
Finalized history is tracked under caller `records/timing/`, with one run-owned
JSONL file. Existing live/pending stores and CI artifacts feed normal authorized
workflow publication at a recorded evidence cut. Later publication-hook events
remain durable pending records. Recorders neither commit nor rerun the measured
work. Artifact expiry is no longer the durability policy; legacy observations
retain only the context they actually recorded.

Adding a separate archive service or consumer-owned recorder is unnecessary.
Narrowing coverage or dropping repository-carried durability would contradict
the existing default. The work introduces no performance threshold, local
silencing mechanism or additional test installation in focused/hook tiers.

## Dependencies and acceptance

The shared [timing dependency graph][graph] is the checked cross-owner graph;
the existing Spec Kit task files remain the allocation/completion authority.
All receiving work is after cas-dsl T172, never a dependency of its core focused
checks. A separate ai implementer supplies the exact contract; the separate QC
implementer publishes the fully supported native profile/work-kind matrix and
public recorder/reader interface before consumers start.

Acceptance is through real fixture callers and fresh checkouts, including two
source/input revisions, actual nested work, failed/interrupted/concurrent runs,
all current profiles and the live focused/hook/CI/acceptance paths. This checks
the existing complete requirement; a pytest-only or artifact-only result does
not discharge it. Documentation completion does not close ai#84.

[issue]: https://github.com/dzackgarza/ai/issues/84
[graph]: https://github.com/dzackgarza/ai/blob/main/specs/000-feedback-loop/timing-dependencies.dot
