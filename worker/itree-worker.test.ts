import { afterAll, beforeAll, describe, expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { MAX_RETRIES, MAX_SALVAGES, buildObjective, handOff, parseNext, redact, retryAction, selectModel, superviseGoal } from "./itree-worker"

const issue = { repo: "dzackgarza/example", number: 42, title: "Fix parser", url: "https://github.com/dzackgarza/example/issues/42" }

describe("parseNext", () => {
  test("an empty object is an empty queue", () => {
    expect(parseNext("dzackgarza/example", "{}\n")).toEqual({ kind: "empty" })
  })

  test("an issue object selects that issue", () => {
    const raw = JSON.stringify({ number: 42, title: "Fix parser", html_url: issue.url })
    expect(parseNext("dzackgarza/example", raw)).toEqual({ kind: "issue", issue })
  })
})

describe("selectModel", () => {
  const free = { input: 0, output: 0, cache: { read: 0, write: 0 } }
  const paid = { input: 3, output: 15, cache: { read: 0, write: 0 } }
  const model = (providerID: string, modelID: string, status: "active" | "deprecated", cost: typeof free) => ({ providerID, modelID, status, enabled: true, cost: [cost] })
  const catalog = [
    model("opencode", "beam-free", "deprecated", free),
    model("opencode", "paid-pro", "active", paid),
    model("opencode", "big-pickle", "active", free),
    model("anthropic", "claude-x", "active", paid),
  ]

  test("auto picks the first active free opencode model, skipping deprecated and paid ones", () => {
    expect(selectModel("auto", catalog)).toEqual({ providerID: "opencode", id: "big-pickle" })
  })

  test("an explicit model in the catalog is used as given", () => {
    expect(selectModel("anthropic/claude-x", catalog)).toEqual({ providerID: "anthropic", id: "claude-x" })
  })

  test("an explicit model missing from the catalog selects nothing", () => {
    expect(selectModel("opencode/gone", catalog)).toBeUndefined()
  })
})

describe("buildObjective", () => {
  test("a new branch objective names the package, the branch, and the closing pull request", () => {
    const objective = buildObjective(issue, "/artifacts/work-package.md", "itree/42", "new")
    expect(objective).toContain("/artifacts/work-package.md")
    expect(objective).toContain("itree/42")
    expect(objective).toContain("Closes #42")
  })

  test("a continuation objective says the earlier work is on the branch", () => {
    expect(buildObjective(issue, "/artifacts/work-package.md", "itree/42", "existing")).toContain("Earlier work on this issue is already on branch itree/42")
  })

})

describe("retryAction", () => {
  test("stops of one goal are retried with exponential backoff", () => {
    expect([0, 1, 2, 3].map((retries) => retryAction(retries, 60))).toEqual([
      { kind: "retry", delaySeconds: 60 },
      { kind: "retry", delaySeconds: 120 },
      { kind: "retry", delaySeconds: 240 },
      { kind: "retry", delaySeconds: 480 },
    ])
  })

  test("a stop after the last retry wedges the goal", () => {
    expect(retryAction(MAX_RETRIES, 60)).toEqual({ kind: "wedged" })
  })
})

describe("redact", () => {
  test("every secret value is replaced", () => {
    expect(redact("token ghs_abc and key sk-1 and ghs_abc", ["ghs_abc", "sk-1"])).toBe("token *** and key *** and ***")
  })
})

function git(args: ReadonlyArray<string>, cwd: string): string {
  const result = Bun.spawnSync(["git", ...args], { cwd, stdout: "pipe", stderr: "pipe" })
  if (result.exitCode !== 0) throw new Error(`git ${args.join(" ")}: ${result.stderr.toString()}`)
  return result.stdout.toString().trim()
}

describe("stop policy against a real OpenCode service whose provider returns 402", () => {
  const root = mkdtempSync(join(tmpdir(), "itree-worker-"))
  const home = join(root, "home")
  const origin = join(root, "origin.git")
  const work = join(root, "work")
  const artifacts = join(root, "artifacts")
  const probeIssue = { repo: "dzackgarza/nonexistent-itree-boundary-probe", number: 7, title: "Probe", url: "https://github.com/dzackgarza/nonexistent-itree-boundary-probe/issues/7" }
  const provider = Bun.serve({ port: 0, fetch: () => Response.json({ error: { message: "Insufficient credits", code: 402 } }, { status: 402 }) })

  beforeAll(() => {
    mkdirSync(join(home, ".config", "opencode"), { recursive: true })
    mkdirSync(artifacts)
    writeFileSync(join(home, ".config", "opencode", "opencode.json"), JSON.stringify({
      providers: { failprov: { name: "Fail", env: ["FAILPROV_API_KEY"], package: "@opencode/ai/providers/openai-compatible", settings: { baseURL: `http://127.0.0.1:${provider.port}/v1` }, models: { m: { name: "M" } } } },
    }))
    process.env.HOME = home
    process.env.FAILPROV_API_KEY = "unused"
    git(["init", "--bare", "-q", origin], root)
    git(["init", "-q", "-b", "main", work], root)
    git(["config", "user.name", "probe"], work)
    git(["config", "user.email", "probe@example.invalid"], work)
    git(["config", "core.hooksPath", "/dev/null"], work)
    writeFileSync(join(work, "README.md"), "probe\n")
    git(["add", "README.md"], work)
    git(["commit", "-q", "-m", "init"], work)
    git(["remote", "add", "origin", origin], work)
    git(["push", "-q", "origin", "main"], work)
    git(["checkout", "-q", "-b", "itree/7"], work)
  })

  afterAll(() => {
    provider.stop(true)
    rmSync(root, { recursive: true, force: true })
  })

  test("each wedged goal is retried, three are salvaged in new sessions, and the fourth hands the work to the issue branch", async () => {
    const config = { repo: probeIssue.repo, target: work, artifactDir: artifacts, model: "failprov/m", backoffSeconds: 0.01 }

    const outcome = await superviseGoal(config, probeIssue, "itree/7", "Create a.txt and commit it.", [])

    expect(outcome.kind).toBe("handoff")
    const paused = readFileSync(join(artifacts, "events.ndjson"), "utf8").split("\n").filter((line) => line.includes('"status":"paused"')).map((line) => JSON.parse(line).data.sessionID)
    expect(paused.length).toBe((MAX_SALVAGES + 1) * (MAX_RETRIES + 1))
    expect(new Set(paused).size).toBe(MAX_SALVAGES + 1)
    writeFileSync(join(work, "draft.txt"), "unfinished\n")
    const outputs = join(root, "github-output")
    writeFileSync(outputs, "")
    process.env.GITHUB_OUTPUT = outputs
    handOff(config, probeIssue, "itree/7", "probe stop")
    expect(git(["log", "-1", "--format=%s", "refs/heads/itree/7"], origin)).toBe("wip: hand off #7")
    expect(git(["show", "refs/heads/itree/7:draft.txt"], origin)).toBe("unfinished")
    expect(readFileSync(outputs, "utf8")).toBe("handoff_issue=7\nhandoff_branch=itree/7\nhandoff_reason<<HANDOFF_REASON\nprobe stop\nHANDOFF_REASON\n")
  }, 55_000)
})
