import { afterAll, beforeAll, expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { main, nextIssue, workPackage } from "./itree-worker"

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

  const status = await main(["--repo", "dzackgarza/itree-e2e-scratch-foreign", "--target", work, "--artifact-dir", artifacts])

  expect(status).toBe(0)
  expect(JSON.parse(readFileSync(join(artifacts, "selected-issue.json"), "utf8"))).toEqual({ kind: "empty" })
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

test("the live queue selects an open issue whose work package carries its title and URL", () => {
  const selection = nextIssue("dzackgarza/ai-review-ci", work)

  if (selection.kind === "empty") throw new Error("dzackgarza/ai-review-ci has no ready work unit to select")
  const view = Bun.spawnSync(["gh", "issue", "view", String(selection.issue.number), "--repo", selection.issue.repo, "--json", "state,title,url"], { stdout: "pipe" })
  expect(JSON.parse(view.stdout.toString())).toEqual({ state: "OPEN", title: selection.issue.title, url: selection.issue.url })
  const pkg = workPackage(selection.issue, work)
  expect(pkg).toContain(selection.issue.title)
  expect(pkg).toContain(selection.issue.url)
}, 55_000)
