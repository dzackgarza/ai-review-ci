import { appendFileSync, mkdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { parseArgs } from "node:util"
import { randomBytes } from "node:crypto"
import { OpenCode, type ModelInfo } from "@opencode/client"

export const MAX_SALVAGES = 3
export const MAX_RETRIES = 4
export const TIME_BUDGET_MINUTES = 330
const SECRET_ENV_NAMES = ["GH_TOKEN", "GITHUB_TOKEN", "OPENCODE_API_KEY"] as const

export type Issue = { repo: string; number: number; title: string; url: string }
export type QueueSelection = { kind: "empty" } | { kind: "issue"; issue: Issue }
export type ModelRef = { providerID: string; id: string }
export type BranchState = "new" | "existing"
export type RetryAction = { kind: "retry"; delaySeconds: number } | { kind: "wedged" }
type GoalStatus = "active" | "paused" | "complete"
type Goal = { status: GoalStatus; reason?: string }
type Stop = { kind: "paused"; reason: string } | { kind: "complete-without-pr"; reason: string }
type Outcome = { kind: "complete"; pr: string } | { kind: "handoff"; reason: string }
type GoalResult = Outcome | { kind: "wedged"; reason: string }

export function parseNext(repo: string, raw: string): QueueSelection {
  const payload = JSON.parse(raw) as { number?: number; title?: string; html_url?: string }
  if (payload.number === undefined) return { kind: "empty" }
  if (payload.title === undefined || payload.html_url === undefined) throw new Error(`itree next returned an incomplete issue: ${raw}`)
  return { kind: "issue", issue: { repo, number: payload.number, title: payload.title, url: payload.html_url } }
}

export type CatalogModel = Pick<ModelInfo, "providerID" | "modelID" | "status" | "enabled" | "cost">

export function selectModel(requested: string, catalog: ReadonlyArray<CatalogModel>): ModelRef | undefined {
  const usable = catalog.filter((model) => model.enabled && model.status !== "deprecated")
  const free = (model: CatalogModel) => model.providerID === "opencode" && model.cost.every((cost) => cost.input === 0 && cost.output === 0)
  const chosen = requested === "auto" ? usable.find(free) : usable.find((model) => `${model.providerID}/${model.modelID}` === requested)
  return chosen === undefined ? undefined : { providerID: chosen.providerID, id: chosen.modelID }
}

export function buildObjective(issue: Issue, packagePath: string, branch: string, state: BranchState): string {
  const lines = [
    `Resolve itree issue #${issue.number} in ${issue.repo}: ${issue.title} (${issue.url}).`,
    `Its complete work package (issue body, comments and ancestor context) is in ${packagePath}. Read all of it before you start.`,
  ]
  if (state === "existing") lines.push(`Earlier work on this issue is already on branch ${branch}, which is checked out. Read its commits and continue from them.`)
  lines.push(
    `Do the work on branch ${branch}. Commit as you go and push the branch to origin.`,
    `The goal is met only when the issue's requirements are implemented and verified, every change is committed and pushed to ${branch}, and an open pull request from ${branch} has a body that contains "Closes #${issue.number}".`,
  )
  return lines.join("\n")
}

export function retryAction(retries: number, backoffSeconds: number): RetryAction {
  if (retries >= MAX_RETRIES) return { kind: "wedged" }
  return { kind: "retry", delaySeconds: backoffSeconds * 2 ** retries }
}

export function redact(text: string, secrets: ReadonlyArray<string>): string {
  return secrets.filter((secret) => secret.length > 0).reduce((current, secret) => current.split(secret).join("***"), text)
}

function run(command: ReadonlyArray<string>, cwd: string): string {
  const result = Bun.spawnSync([...command], { cwd, stdout: "pipe", stderr: "pipe" })
  if (result.exitCode !== 0) throw new Error(`${command.slice(0, 3).join(" ")} failed (exit ${result.exitCode}): ${result.stderr.toString().trim()}`)
  return result.stdout.toString()
}

function succeeds(command: ReadonlyArray<string>, cwd: string): boolean {
  return Bun.spawnSync([...command], { cwd, stdout: "ignore", stderr: "ignore" }).exitCode === 0
}

function sleep(seconds: number): Promise<"timer"> {
  return new Promise((resolve) => setTimeout(() => resolve("timer"), seconds * 1000))
}

export type Config = {
  repo: string
  target: string
  artifactDir: string
  model: string
  backoffSeconds: number
}

function writeSummary(config: Config, text: string): void {
  writeFileSync(join(config.artifactDir, "summary.md"), text)
  const stepSummary = process.env.GITHUB_STEP_SUMMARY
  if (stepSummary !== undefined) appendFileSync(stepSummary, text)
}

function openPullRequest(issue: Issue, branch: string, cwd: string): string {
  return run(["gh", "pr", "list", "--repo", issue.repo, "--head", branch, "--state", "open", "--json", "url", "--jq", ".[0].url // \"\""], cwd).trim()
}

function checkoutIssueBranch(branch: string, cwd: string): BranchState {
  if (!succeeds(["git", "ls-remote", "--exit-code", "--heads", "origin", branch], cwd)) {
    run(["git", "checkout", "-B", branch], cwd)
    return "new"
  }
  run(["git", "fetch", "origin", `refs/heads/${branch}`], cwd)
  run(["git", "checkout", "-B", branch, "FETCH_HEAD"], cwd)
  return "existing"
}

export function handOff(config: Config, issue: Issue, branch: string, reason: string): void {
  run(["git", "add", "-A"], config.target)
  if (run(["git", "status", "--porcelain"], config.target).trim() !== "") run(["git", "commit", "-m", `wip: hand off #${issue.number}`], config.target)
  run(["git", "push", "origin", `HEAD:refs/heads/${branch}`], config.target)
  const outputs = process.env.GITHUB_OUTPUT
  if (outputs === undefined) throw new Error("GITHUB_OUTPUT is not set, so the handoff job cannot receive the handoff")
  appendFileSync(outputs, `handoff_issue=${issue.number}\nhandoff_branch=${branch}\nhandoff_reason<<HANDOFF_REASON\n${reason}\nHANDOFF_REASON\n`)
}

function freePort(): number {
  const probe = Bun.serve({ port: 0, fetch: () => new Response() })
  const port = probe.port
  probe.stop(true)
  if (port === undefined) throw new Error("no free port for the OpenCode server")
  return port
}

async function startServer(cwd: string): Promise<{ client: Client; server: Bun.Subprocess }> {
  const password = randomBytes(24).toString("base64url")
  const baseUrl = `http://127.0.0.1:${freePort()}`
  const server = Bun.spawn(["opencode", "serve", "--hostname", "127.0.0.1", "--port", baseUrl.split(":")[2]], {
    cwd,
    env: { ...process.env, OPENCODE_SERVER_PASSWORD: password },
    stdout: "ignore",
    stderr: "inherit",
  })
  const authorization = `Basic ${btoa(`opencode:${password}`)}`
  for (let waited = 0; waited < 60; waited += 1) {
    const status = await fetch(`${baseUrl}/api/session`, { headers: { authorization } }).then((response) => response.status, () => 0)
    if (status === 200) return { client: OpenCode.make({ baseUrl, headers: { authorization } }), server }
    if (server.exitCode !== null) throw new Error(`opencode serve exited with ${server.exitCode}`)
    await sleep(1)
  }
  server.kill()
  throw new Error("opencode serve did not become ready within 60 seconds")
}

type Client = ReturnType<typeof OpenCode.make>
type GoalChange = { sessionID: string; goal: Goal | null }

function isGoalChange(data: object): data is GoalChange {
  return "sessionID" in data && typeof data.sessionID === "string" && "goal" in data
}

async function logSessionEvents(client: Client, path: string, secrets: ReadonlyArray<string>, signal: AbortSignal): Promise<void> {
  for await (const event of client.event.subscribe({ signal })) {
    if ("data" in event && typeof event.data === "object" && event.data !== null && "sessionID" in event.data) appendFileSync(path, `${redact(JSON.stringify(event), secrets)}\n`)
  }
}

async function chooseModel(client: Client, requested: string): Promise<ModelRef> {
  for (let waited = 0; waited < 60; waited += 1) {
    const chosen = selectModel(requested, (await client.model.list()).data)
    if (chosen !== undefined) return chosen
    await sleep(0.5)
  }
  throw new Error(requested === "auto" ? "the OpenCode model catalog has no active free opencode model" : `${requested} is not in the OpenCode model catalog`)
}

export async function superviseGoal(config: Config, issue: Issue, branch: string, objective: string, secrets: ReadonlyArray<string>): Promise<Outcome> {
  const { client, server } = await startServer(config.target)
  const subscriptions = new AbortController()
  return runSession(client, config, issue, branch, objective, secrets, subscriptions).finally(async () => {
    subscriptions.abort()
    server.kill()
    await server.exited
  })
}

async function runSession(client: Client, config: Config, issue: Issue, branch: string, objective: string, secrets: ReadonlyArray<string>, subscriptions: AbortController): Promise<Outcome> {
  const model = await chooseModel(client, config.model)
  const logging = logSessionEvents(client, join(config.artifactDir, "events.ndjson"), secrets, subscriptions.signal)
  const goals = client.event.subscribe({ types: ["rpc.opencode.goal.changed"], signal: subscriptions.signal })[Symbol.asyncIterator]()
  const deadline = sleep(TIME_BUDGET_MINUTES * 60)
  const salvageObjective = `${objective}\nAn earlier goal session for this issue stopped. Continue from the working tree and the commits on ${branch}.`
  let outcome: Outcome | undefined
  for (let salvages = 0; outcome === undefined; salvages += 1) {
    const session = await client.session.create({ location: { directory: config.target }, model })
    const result = await followGoal(client, goals, deadline, session.id, config, issue, branch, salvages === 0 ? objective : salvageObjective)
    if (result.kind !== "wedged") outcome = result
    else if (salvages === MAX_SALVAGES) outcome = { kind: "handoff", reason: result.reason }
  }
  subscriptions.abort()
  await logging
  return outcome
}

type GoalEvents = ReturnType<ReturnType<Client["event"]["subscribe"]>[typeof Symbol.asyncIterator]>

async function followGoal(client: Client, goals: GoalEvents, deadline: Promise<"timer">, sessionID: string, config: Config, issue: Issue, branch: string, objective: string): Promise<GoalResult> {
  await client.session.command({ sessionID, name: "goal", text: objective })
  let retries = 0
  while (true) {
    const next = await Promise.race([goals.next(), deadline])
    if (next === "timer") return { kind: "handoff", reason: `the run reached its ${TIME_BUDGET_MINUTES}-minute budget` }
    if (next.done) throw new Error("the OpenCode event stream ended")
    const data = next.value.data
    if (typeof data !== "object" || data === null || !isGoalChange(data)) continue
    if (data.sessionID !== sessionID || data.goal === null || data.goal.status === "active") continue
    const stop = classify(data.goal, issue, branch, config.target)
    if (stop === "met") return { kind: "complete", pr: openPullRequest(issue, branch, config.target) }
    const action = retryAction(retries, config.backoffSeconds)
    if (action.kind === "wedged") return { kind: "wedged", reason: stop.reason }
    retries += 1
    await sleep(action.delaySeconds)
    const text = stop.kind === "paused" ? "resume" : `${objective}\nThe previous goal was judged complete, but no open pull request from ${branch} exists. Open it.`
    await client.session.command({ sessionID, name: "goal", text })
  }
}

function classify(goal: Goal, issue: Issue, branch: string, cwd: string): Stop | "met" {
  if (goal.status === "paused") return { kind: "paused", reason: goal.reason ?? "the goal paused" }
  if (openPullRequest(issue, branch, cwd) !== "") return "met"
  return { kind: "complete-without-pr", reason: "the goal was judged complete without an open pull request" }
}

export function nextIssue(repo: string, cwd: string): QueueSelection {
  return parseNext(repo, run(["itree", "next", "--json", repo], cwd))
}

export function workPackage(issue: Issue, cwd: string): string {
  return run(["itree", "work", `${issue.repo}#${issue.number}`], cwd)
}

export async function main(argv: ReadonlyArray<string>): Promise<number> {
  const { values } = parseArgs({
    args: [...argv],
    options: {
      repo: { type: "string" },
      target: { type: "string" },
      "artifact-dir": { type: "string" },
      model: { type: "string", default: "auto" },
    },
    strict: true,
  })
  if (values.repo === undefined || values.target === undefined || values["artifact-dir"] === undefined) {
    throw new Error("--repo, --target and --artifact-dir are required")
  }
  const config: Config = {
    repo: values.repo,
    target: values.target,
    artifactDir: values["artifact-dir"],
    model: values.model,
    backoffSeconds: 60,
  }
  if (config.artifactDir.startsWith(config.target)) throw new Error(`--artifact-dir must be outside ${config.target}`)
  mkdirSync(config.artifactDir, { recursive: true })
  const secrets = SECRET_ENV_NAMES.map((name) => process.env[name] ?? "")
  const selection = nextIssue(config.repo, config.target)
  writeFileSync(join(config.artifactDir, "selected-issue.json"), JSON.stringify(selection, null, 2))
  if (selection.kind === "empty") {
    writeSummary(config, `## itree worker\n\nNo ready work unit in ${config.repo}.\n`)
    return 0
  }
  const issue = selection.issue
  const branch = `itree/${issue.number}`
  const state = checkoutIssueBranch(branch, config.target)
  const existingPr = openPullRequest(issue, branch, config.target)
  if (existingPr !== "") {
    writeSummary(config, `## itree worker\n\n#${issue.number} already has an open pull request: ${existingPr}\n`)
    return 0
  }
  const packagePath = join(config.artifactDir, "work-package.md")
  writeFileSync(packagePath, workPackage(issue, config.target))
  const objective = buildObjective(issue, packagePath, branch, state)
  writeFileSync(join(config.artifactDir, "objective.md"), objective)
  const outcome = await superviseGoal(config, issue, branch, objective, secrets)
  return finish(config, issue, branch, outcome)
}

function finish(config: Config, issue: Issue, branch: string, outcome: Outcome): number {
  switch (outcome.kind) {
    case "complete":
      writeSummary(config, `## itree worker\n\n#${issue.number} is done: ${outcome.pr}\n`)
      return 0
    case "handoff":
      handOff(config, issue, branch, outcome.reason)
      writeSummary(config, `## itree worker\n\n#${issue.number} handed off on \`${branch}\`: ${outcome.reason}\n`)
      return 0
  }
}

if (import.meta.main) process.exit(await main(Bun.argv.slice(2)))
