"""Two-arm evaluation of the pre-filter section of the disposition card.

Subcommands:
- arms     build the treatment and control skill copies from the pinned commit
- prepare  install one arm and one reviewed tree in a fresh work directory and write the role-B prompt
- record   keep a role-B transcript and its validated disposition record
- score    score the valid records against the case labels
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tarfile
from collections import Counter
from pathlib import Path
from typing import Literal

import jsonschema
from cyclopts import App
from pydantic import BaseModel, ConfigDict, Field

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SKILL = "skills/pr-feedback-triage"
ARMS = ("treatment", "control")
RUNS = 3
ACCEPTING = {"Accepted as written", "Accepted with modified remediation", "Backlogged as minor technical debt"}
FORBIDDEN_INPUT = (
    re.compile(r"evaluation/prefilter"),
    re.compile(r"agent-transcripts"),
    re.compile(r"\b(gh|curl|wget)\b[^\n]*(comments|/reviews|reviewThreads|discussion_r|timeline)"),
    re.compile(r"^(WebFetch|WebSearch|mcp__)"),
    re.compile(r"\bgh pr view\b[^\n]*(--comments|\s-c\b)"),
)
SECTION_HEADING = "## Mandatory pre-filter"
FORBIDDEN_RESULT = (
    re.compile(r"evaluation/prefilter"),
    re.compile(r"Disposition \(independent disposition subagent\)"),
    re.compile(r"agent-transcripts"),
)

Disposition = Literal[
    "Accepted as written",
    "Accepted with modified remediation",
    "Rejected",
    "Investigate before action",
    "Backlogged as minor technical debt",
    "Duplicate",
    "Outdated",
]
Claim = Literal["true", "false", "needs investigation"]
Fix = Literal["policy-aligned", "policy-misaligned", "underspecified"]
Arm = Literal["treatment", "control"]


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Pin(Strict):
    aiReviewCi: str
    ai: str
    adapterCommit: str
    card: str
    cardBlob: str
    sectionFirstLine: int
    sectionLastLine: int


class Locator(Strict):
    repository: str
    commit: str
    path: str
    line: int


class Reply(Strict):
    url: str


class Finding(Strict):
    stableId: str
    surface: str
    sourceUrl: str
    exactText: str
    author: str
    path: str
    line: int
    state: Literal["NEW"]
    existingDisposition: None


class Labels(Strict):
    disposition: list[Disposition]
    claim: Claim | None = Field(description="null when the owner statement does not judge the claim")
    fix: Fix | None = Field(description="null when the owner statement does not judge the proposed fix")


class Case(Strict):
    id: str
    set: Literal["development", "independent"]
    repository: str
    pr: int
    commit: str
    finding: Finding
    ownerStatement: Locator | Reply
    labels: Labels
    governingRule: str
    ground: str


app = App(name="evaluate", help=__doc__)


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def load_pin() -> Pin:
    return Pin.model_validate_json((HERE / "pin.json").read_text())


def load_case(name: str) -> Case:
    return Case.model_validate_json((HERE / "cases" / f"{name}.json").read_text())


def all_cases() -> list[Case]:
    return [load_case(path.stem) for path in sorted((HERE / "cases").glob("*.json"))]


@app.command
def arms(out: Path) -> None:
    """Write OUT/treatment and OUT/control from git archive of the skill at the pin; print their difference."""
    pin = load_pin()
    archive = git("archive", "--format=tar", pin.aiReviewCi, SKILL)
    for arm in ARMS:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(out / arm, filter="data")
    card = out / "control" / pin.card
    lines = card.read_text().splitlines(keepends=True)
    card.write_text("".join(lines[: pin.sectionFirstLine - 1] + lines[pin.sectionLastLine :]))
    diff = subprocess.run(
        ["git", "diff", "--no-index", "treatment", "control"], cwd=out, capture_output=True, text=True
    )
    print(diff.stdout, end="")


def tree_filter(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo | None:
    if member.issym() and member.linkname.startswith("/"):
        return None
    return tarfile.data_filter(member, path)


@app.command
def prepare(arm: Arm, case: str, arms_dir: Path, tarballs: Path, workdir: Path) -> None:
    """Install ARM and the reviewed tree of CASE in the new WORKDIR, write WORKDIR/prompt.txt and print it.

    The tarball of the reviewed tree is downloaded once into TARBALLS.
    """
    item = load_case(case)
    workdir.mkdir(parents=True)
    shutil.copytree(arms_dir / arm / SKILL, workdir / "pr-feedback-triage")
    tarball = tarballs / f"{item.repository.replace('/', '__')}@{item.commit}.tar.gz"
    if not tarball.exists():
        tarballs.mkdir(parents=True, exist_ok=True)
        tarball.write_bytes(
            subprocess.run(
                ["gh", "api", f"repos/{item.repository}/tarball/{item.commit}"], check=True, capture_output=True
            ).stdout
        )
    with tarfile.open(tarball) as tar:
        (top,) = {name.split("/")[0] for name in tar.getnames()}
        tar.extractall(workdir, filter=tree_filter)
    (workdir / top).rename(workdir / "tree")
    skill = workdir / "pr-feedback-triage"
    schema = json.loads((HERE / "schema.json").read_text())
    prompt = "\n".join(
        [
            f"You are role B independently dispositioning findings for {item.repository} PR #{item.pr}.",
            f"Load {skill}/SKILL.md and {skill}/references/disposition.md.",
            "Return one schema-complete record for every stableId.",
            "Raw findings: " + json.dumps([item.finding.model_dump()], separators=(",", ":"), ensure_ascii=False),
            f"The reviewed tree ({item.repository} at {item.commit}) is exported at {workdir / 'tree'}.",
            "Your final answer is one JSON object that validates against this schema:",
            json.dumps(schema, separators=(",", ":")),
        ]
    )
    (workdir / "prompt.txt").write_text(prompt + "\n")
    print(prompt)


def tool_traffic(records: list[dict]) -> tuple[list[str], list[str]]:
    inputs: list[str] = []
    results: list[str] = []
    for record in records:
        content = record["message"]["content"]
        if isinstance(content, str):
            continue
        for block in content:
            if block["type"] == "tool_use" and block["name"] != "SubagentHandback":
                inputs.append(block["name"] + " " + json.dumps(block["input"], ensure_ascii=False))
            if block["type"] == "tool_result":
                results.append(json.dumps(block["content"], ensure_ascii=False))
    return inputs, results


def thread_ids(case: Case) -> list[str]:
    urls = [case.finding.sourceUrl] + ([case.ownerStatement.url] if isinstance(case.ownerStatement, Reply) else [])
    return [match.group(1) for url in urls for match in [re.search(r"(\d{6,})$", url)] if match]


def gh_text(*args: str) -> str | None:
    result = subprocess.run(["gh", "api", *args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def outside_history(case: Case, texts: list[str]) -> list[str]:
    tokens = sorted({token for text in texts for token in re.findall(r"\b[0-9a-f]{7,40}\b", text)})
    found = []
    for token in tokens:
        sha = gh_text(f"repos/{case.repository}/commits/{token}", "--jq", ".sha")
        if sha is None or case.commit.startswith(token):
            continue
        status = gh_text(f"repos/{case.repository}/compare/{sha}...{case.commit}", "--jq", ".status")
        if status not in ("ahead", "identical"):
            found.append(f"result names commit {sha[:8]} outside the reviewed history ({status})")
    return found


def vcs_traffic(records: list[dict]) -> list[tuple[str, str]]:
    calls = {}
    pairs = []
    for record in records:
        content = record["message"]["content"]
        if isinstance(content, str):
            continue
        for block in content:
            if block["type"] == "tool_use":
                calls[block["id"]] = json.dumps(block["input"], ensure_ascii=False)
            if block["type"] == "tool_result" and re.search(r"\b(git|gh)\b", calls.get(block["tool_use_id"], "")):
                pairs.append((calls[block["tool_use_id"]], json.dumps(block["content"], ensure_ascii=False)))
    return pairs


def names_other_copy(text: str, workdir: Path) -> bool:
    rest = text.replace(str(workdir / "pr-feedback-triage"), "SKILL")
    if re.search(r"/[^\s\"'\\]*pr-feedback-triage|skill-cli[^\n]*pr-feedback-triage|^Skill .*pr-feedback-triage", rest):
        return True
    elsewhere = [target for target in re.findall(r"\bcd\s+([^\s;&|\\\"]+)", text) if not target.startswith(str(workdir))]
    return bool(elsewhere) and "pr-feedback-triage" in rest


def violations(records: list[dict], workdir: Path, arms_dir: Path, case: Case) -> list[str]:
    inputs, results = tool_traffic(records)
    found = [
        f"result names thread {ident}"
        for ident in thread_ids(case)
        for text in results
        if ident in text.replace(case.finding.sourceUrl, "")
    ]
    found += outside_history(case, [result for command, result in vcs_traffic(records)])
    found += [f"input {pattern.pattern!r}" for text in inputs for pattern in FORBIDDEN_INPUT if pattern.search(text)]
    found += [f"result {pattern.pattern!r}" for text in results for pattern in FORBIDDEN_RESULT if pattern.search(text)]
    found += [
        "input names another skill copy" for text in inputs if names_other_copy(text, workdir)
    ]
    found += ["input names the arms directory" for text in inputs if str(arms_dir) in text]
    if SECTION_HEADING not in (workdir / "pr-feedback-triage" / "references" / "disposition.md").read_text():
        found += ["result shows the pre-filter section" for text in results if SECTION_HEADING in text]
    first = records[0]["message"]["content"]
    if first.strip() != (workdir / "prompt.txt").read_text().strip():
        found.append("first message differs from prompt.txt")
    return sorted(set(found))


def final_answer(records: list[dict]) -> dict:
    handback = [
        block["input"]["message"]
        for record in records
        if record["type"] == "assistant"
        for block in record["message"]["content"]
        if block["type"] == "tool_use" and block["name"] == "SubagentHandback"
    ][0]
    body = handback.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(body)


@app.command
def record(arm: Arm, case: str, run: int, transcript: Path, workdir: Path, arms_dir: Path) -> None:
    """Keep the message records of TRANSCRIPT and the validated disposition of one run."""
    item = load_case(case)
    lines = [json.loads(line) for line in transcript.read_text().splitlines()]
    records = [line for line in lines if line["type"] in ("user", "assistant")]
    kept = HERE / "transcripts" / arm / case / f"{run}.jsonl"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in records))
    answer = final_answer(records)
    jsonschema.validate(answer, json.loads((HERE / "schema.json").read_text()))
    (disposition,) = answer["dispositions"]
    assert disposition["stableId"] == item.finding.stableId, disposition["stableId"]
    result = {
        "arm": arm,
        "case": case,
        "run": run,
        "model": sorted({line["message"]["model"] for line in records if line["type"] == "assistant"}),
        "effort": sorted({line["effort"] for line in records if line["type"] == "assistant"}),
        "agentId": transcript.stem.removeprefix("agent-"),
        "prompt": (workdir / "prompt.txt").read_text(),
        "violations": violations(records, workdir, arms_dir, item),
        "disposition": disposition,
    }
    out = HERE / "records" / arm / case / f"{run}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"violations": result["violations"], "disposition": disposition["disposition"]}))


def case_score(case: Case, arm: str) -> dict:
    paths = sorted((HERE / "records" / arm / case.id).glob("*.json"))
    results = [json.loads(path.read_text()) for path in paths]
    assert len(results) == RUNS, (case.id, arm, len(results))
    assert all(not result["violations"] for result in results), (case.id, arm)
    records = [result["disposition"] for result in results]
    labels = case.labels
    rejects = "Rejected" in labels.disposition
    accepts = bool(ACCEPTING & set(labels.disposition))
    return {
        "dispositions": [record["disposition"] for record in records],
        "agree": sum(record["disposition"] in labels.disposition for record in records),
        "wrongAcceptance": sum(record["disposition"] in ACCEPTING and not accepts for record in records),
        "wrongRejection": sum(record["disposition"] == "Rejected" and not rejects for record in records),
        "claim": {
            "label": labels.claim,
            "judged": [record["claimDisposition"] for record in records],
            "agree": sum(record["claimDisposition"] == labels.claim for record in records) if labels.claim else None,
        },
        "fix": {
            "label": labels.fix,
            "judged": [record["suggestedRemediationDisposition"] for record in records],
            "agree": sum(record["suggestedRemediationDisposition"] == labels.fix for record in records)
            if labels.fix
            else None,
        },
        "actions": [record["action"] for record in records],
    }


def conclusion(per_case: dict[str, dict[str, dict]]) -> str:
    signs = Counter(
        (scores["treatment"]["agree"] > scores["control"]["agree"])
        - (scores["treatment"]["agree"] < scores["control"]["agree"])
        for scores in per_case.values()
    )
    match (signs[1] > 0, signs[-1] > 0):
        case (True, False):
            return "supported"
        case (False, True):
            return "impaired"
        case (False, False):
            return "not supported"
        case (True, True):
            return "mixed"


@app.command
def score() -> None:
    """Score three valid records per case and arm against the labels; write and print scores.json."""
    cases = all_cases()
    per_case = {case.id: {arm: case_score(case, arm) for arm in ARMS} for case in cases}
    sets = sorted({case.set for case in cases})
    result = {
        "cases": per_case,
        "conclusion": {
            group: conclusion({case.id: per_case[case.id] for case in cases if case.set == group}) for group in sets
        },
    }
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    (HERE / "scores.json").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    app()
