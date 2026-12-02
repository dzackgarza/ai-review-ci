import { afterAll, expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { superviseGoal } from "../itree-worker"

const root = mkdtempSync(join(tmpdir(), "itree-worker-live-"))

afterAll(() => {
  rmSync(root, { recursive: true, force: true })
})

function git(args: ReadonlyArray<string>, cwd: string): void {
  expect(Bun.spawnSync(["git", ...args], { cwd }).exitCode).toBe(0)
}

test("a free-model goal reaches complete and the worker then looks for the issue's pull request", async () => {
  const work = join(root, "work")
  const artifacts = join(root, "artifacts")
  mkdirSync(artifacts)
  git(["init", "-q", "-b", "itree/7", work], root)
  git(["config", "user.name", "probe"], work)
  git(["config", "user.email", "probe@example.invalid"], work)
  git(["config", "core.hooksPath", "/dev/null"], work)
  const issue = { repo: "dzackgarza/nonexistent-itree-boundary-probe", number: 7, title: "Probe", url: "https://github.com/dzackgarza/nonexistent-itree-boundary-probe/issues/7" }
  const config = { repo: issue.repo, target: work, artifactDir: artifacts, model: "auto", callerWorkflowRef: `${issue.repo}/.github/workflows/worker.yml@refs/heads/main`, backoffSeconds: 1 }

  const supervised = superviseGoal(config, issue, "itree/7", "Create a.txt containing the word one and commit it with git.", [])

  expect(supervised).rejects.toThrow("Could not resolve to a Repository")
  await supervised.then(() => undefined, () => undefined)
  expect(Bun.spawnSync(["git", "log", "--format=%s"], { cwd: work }).stdout.toString()).not.toBe("")
  expect(await Bun.file(join(artifacts, "events.ndjson")).text()).toContain('"status":"complete"')
}, 240_000)
