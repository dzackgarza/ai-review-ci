import { afterAll, expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { superviseGoal } from "./itree-worker"

const root = mkdtempSync(join(tmpdir(), "itree-worker-cleanup-"))

afterAll(() => {
  rmSync(root, { recursive: true, force: true })
})

function servers(): number {
  return Bun.spawnSync(["pgrep", "-f", "opencode serve --hostname 127.0.0.1"]).stdout.toString().split("\n").filter((line) => line !== "").length
}

test("a failure inside supervision stops the OpenCode server it started", async () => {
  const work = join(root, "work")
  const artifacts = join(root, "artifacts")
  mkdirSync(work)
  mkdirSync(artifacts)
  const issue = { repo: "dzackgarza/nonexistent-itree-boundary-probe", number: 7, title: "Probe", url: "https://github.com/dzackgarza/nonexistent-itree-boundary-probe/issues/7" }
  const config = { repo: issue.repo, target: work, artifactDir: artifacts, model: "nope/nope", callerWorkflowRef: `${issue.repo}/.github/workflows/worker.yml@refs/heads/main`, backoffSeconds: 1 }
  const before = servers()

  await expect(superviseGoal(config, issue, "itree/7", "Unused.", [])).rejects.toThrow("nope/nope is not in the OpenCode model catalog")

  expect(servers()).toBe(before)
}, 55_000)
