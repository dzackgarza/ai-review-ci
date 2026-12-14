import { afterAll, beforeAll, expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { main } from "./itree-worker"

const infra = resolve(import.meta.dir, "..")
const root = mkdtempSync(join(tmpdir(), "itree-worker-selection-"))
const work = join(root, "work")

beforeAll(() => {
  mkdirSync(work)
  Bun.spawnSync(["git", "init", "-q", "-b", "main", work])
})

afterAll(() => {
  rmSync(root, { recursive: true, force: true })
})

test("an empty itree queue exits 0 and records the empty selection", async () => {
  const artifacts = join(root, "empty-artifacts")
  const repo = "dzackgarza/itree-empty-queue-fixture"
  const fixture = Bun.spawnSync(["gh", "api", `repos/${repo}`, "--jq", ".archived"])
  expect(fixture.exitCode).toBe(0)
  expect(fixture.stdout.toString().trim()).toBe("true")

  const status = await main(["--repo", repo, "--target", work, "--artifact-dir", artifacts])

  expect(status).toBe(0)
  expect(JSON.parse(readFileSync(join(artifacts, "selected-issue.json"), "utf8"))).toEqual({ kind: "empty" })
  expect(readFileSync(join(artifacts, "summary.md"), "utf8")).toContain(`No ready work unit in ${repo}.`)
  expect(readdirSync(artifacts).sort()).toEqual(["selected-issue.json", "summary.md"])
  expect(Bun.spawnSync(["git", "-C", work, "symbolic-ref", "HEAD"]).stdout.toString().trim()).toBe("refs/heads/main")
  expect(Bun.spawnSync(["git", "-C", work, "status", "--porcelain"]).stdout.toString()).toBe("")
}, 55_000)

test("a failed itree lookup fails the runner recipe and publishes its crash summary", () => {
  const artifacts = join(root, "crash-artifacts")
  const stepSummary = join(root, "step-summary.md")

  const result = Bun.spawnSync(["just", "-f", join(infra, "ci", "runner.just"), "run-itree-worker"], {
    cwd: work,
    env: { ...process.env, GITHUB_WORKSPACE: work, GITHUB_REPOSITORY: "dzackgarza/nonexistent-itree-boundary-probe", GITHUB_STEP_SUMMARY: stepSummary, WORKER_ARTIFACT_DIR: artifacts, WORKER_MODEL: "auto" },
    stdout: "pipe",
    stderr: "pipe",
  })

  expect(result.exitCode).not.toBe(0)
  const summary = readFileSync(join(artifacts, "summary.md"), "utf8")
  expect(summary).toContain(`status ${result.exitCode}`)
  expect(readFileSync(stepSummary, "utf8")).toBe(summary)
}, 55_000)
