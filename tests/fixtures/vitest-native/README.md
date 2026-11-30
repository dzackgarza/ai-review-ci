# Native Vitest evidence

These reports were emitted together by the prepared Vitest 2.1.9 JUnit and JSON
reporters. They have not been synthesized. Each run selected one temporary
`addition.test.ts` with `--globals --no-file-parallelism --maxWorkers=1`.

The assertion case ran `test('addition', () => { expect(2 + 3).toBe(6); });`.
The collection case prepended `import './missing-module.ts';` to that source.
Both native processes returned 1. The collection failure produced a synthetic
JUnit testcase despite executing no test; its JSON assertionResults is empty.
The other run reported one actual failed assertion.

The tests use these paired native reports to verify classification, require the
companion report, and exercise stale-evidence rejection through real Git hooks
and the public red-commit command. Native full logs remain in the originating
checkout's ignored Git metadata.
