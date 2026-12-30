#!/usr/bin/env python3
"""Run independent development-CI diagnostics and retain every outcome.

Each existing QC recipe is run independently: a compiler failure cannot prevent
a test result or hide a later debt finding. Development repositories enforce
correctness while retaining debt as nonblocking evidence. Stabilized repositories
enforce every finding.

A workflow can split one run into parallel jobs, each of which runs one part:
``tests`` holds the test suites with their coverage reports and ``checks`` holds every
other check. In a Sage project, ``checks-static`` holds those of them that need no Sage
installation and ``checks-sage`` the rest; ``with-sage`` holds ``checks-sage`` and ``tests``
together, because the download of the Sage image takes several times as long as either. ``tests-I-of-N`` runs shard I of N of the suites, and ``coverage`` then
reads the coverage of all the shards together. ``all`` is the unsplit run.
"""
from __future__ import annotations

import argparse
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys


INFRA = Path(__file__).resolve().parents[1]
JUSTFILES = INFRA / "justfiles"


@dataclass(frozen=True)
class Check:
    id: str
    category: str
    file: str
    recipe: str
    args: tuple[str, ...] = ()

    def command(self) -> list[str]:
        if self.file == "caller":
            return ["just", self.recipe, *self.args]
        if self.file == "infra":
            return ["just", "-f", str(INFRA / "justfile"), "-d", ".", self.recipe, *self.args]
        return ["just", "-f", str(JUSTFILES / f"{self.file}.just"), "-d", ".", self.recipe, *self.args]


def check(id: str, category: str, file: str, recipe: str, *args: str) -> Check:
    return Check(id, category, file, recipe, tuple(args))


PYTHON = (
    check("python-tests", "correctness", "python", "_pytest_with_coverage"),
    check("python-syntax", "correctness", "python", "_python-syntax"),
    check("python-types", "debt", "python", "_mypy"),
    check("python-lint", "debt", "python", "_ci-ruff-check"),
    check("python-format", "debt", "python", "_ci-ruff-format"),
    check("python-dependencies", "debt", "python", "_deptry"),
    check("python-ast-rules", "debt", "python", "_ast-grep"),
    check("python-coverage", "debt", "python", "_diff-cover"),
    check("python-imports", "debt", "python", "_import-linter"),
    check("python-duplication", "debt", "python", "_jscpd-python"),
)
BUN = (
    check("bun-tests-and-coverage", "correctness", "bun", "_coverage"),
    check("bun-types", "debt", "bun", "_tsc"),
    check("bun-dependencies", "debt", "bun", "_knip"),
    check("bun-biome", "debt", "bun", "_biome"),
    check("bun-ast-rules", "debt", "bun", "_ast-grep"),
    check("bun-eslint", "debt", "bun", "_eslint"),
    check("bun-coverage", "debt", "bun", "_diff-cover"),
    check("bun-duplication", "debt", "bun", "_jscpd-bun"),
    check("bun-complexity", "debt", "bun", "_lizard-bun"),
    check("bun-slop", "debt", "bun", "_slop-scan"),
)
SAGE = (
    check("sage-tests", "correctness", "sage", "_sage-pytest-coverage"),
    check("sage-syntax", "correctness", "sage", "_sage-syntax"),
    check("sage-types", "debt", "sage", "_sage-mypy"),
    check("sage-python-lint", "debt", "python", "_ci-ruff-check"),
    check("sage-python-format", "debt", "python", "_ci-ruff-format"),
    check("sage-dead-code", "debt", "sage", "_vulture"),
    check("sage-ast-rules", "debt", "sage", "_sage-ast-grep"),
    check("sage-file-length", "debt", "sage", "_sage-file-length"),
    check("sage-dependencies", "debt", "python", "_deptry"),
    check("sage-python-ast-rules", "debt", "python", "_ast-grep"),
    check("sage-imports", "debt", "python", "_import-linter"),
    check("sage-duplication", "debt", "python", "_jscpd-python"),
    check("sage-complexity", "debt", "python", "_lizard-python", "15"),
    check("sage-coverage", "debt", "sage", "_sage-diff-cover"),
)
RUST = (
    check("rust-tests", "correctness", "rust", "_cargo-test"),
    check("rust-clippy", "debt", "rust", "_clippy"),
    check("rust-format", "debt", "rust", "_rustfmt"),
    check("rust-duplication", "debt", "rust", "_jscpd"),
    check("rust-complexity", "debt", "rust", "_lizard"),
    check("rust-codeql", "debt", "rust", "_codeql"),
)
LEAN = (
    check("lean-build", "correctness", "lean", "_lean-build"),
    check("lean-lint", "debt", "lean", "_lean-lint"),
    check("lean-axioms", "correctness", "lean", "lean-axiom-audit"),
    check("lean-placeholders", "debt", "lean", "lean-no-sorry"),
    check("lean-static-rules", "debt", "lean", "lean-semgrep"),
)
SHARED = (
    check("rust-build-cleanup", "correctness", "shared", "_check-rust-build-cleanup"),
    check("semgrep", "debt", "shared", "_semgrep"),
    check("shared-ast-rules", "debt", "shared", "_ast-grep"),
    check("vibecheck", "debt", "shared", "_vibecheck"),
    check("prose-slop", "debt", "shared", "_slop"),
    check("ai-slop", "debt", "shared", "_aislop"),
)
# Shared diagnostics are selected by declared project profile, not by a
# scanner's zero-file result. The Python-oriented slop scanners do not analyze Haskell.
# Keep only the shared scanners that inspect supported repository configuration.
SHARED_BY_PROFILE = {
    "python": SHARED,
    "sage": SHARED,
    "haskell": tuple(item for item in SHARED if item.id in {"semgrep", "shared-ast-rules"}),
    "rust": SHARED,
    "bun": SHARED,
    "bun-playwright": SHARED,
    "bun-python": SHARED,
}

QC_TOOLING = (
    check("qc-config-parse", "correctness", "infra", "check"),
    check("qc-tests", "correctness", "python", "_pytest_with_coverage"),
    check("qc-types", "debt", "python", "_mypy"),
    check("qc-lint", "debt", "python", "_ci-ruff-check"),
    check("qc-format", "debt", "python", "_ci-ruff-format"),
    check("qc-coverage", "debt", "python", "_diff-cover"),
    check("qc-dependencies", "debt", "python", "_deptry"),
    check("qc-imports", "debt", "python", "_import-linter"),
)


HASKELL = (
    check("haskell-toolchain", "correctness", "haskell", "_haskell-toolchain"),
    check("haskell-tests", "correctness", "haskell", "_haskell-tests"),
    check("haskell-typecheck", "correctness", "haskell", "_haskell-typecheck"),
    check("haskell-hlint", "debt", "haskell", "_haskell-hlint"),
    check("haskell-format", "debt", "haskell", "_haskell-format"),
)


def ci_checks(profile: str) -> tuple[Check, ...]:
    if profile == "python":
        return PYTHON + SHARED_BY_PROFILE["python"]
    if profile == "sage":
        return SAGE + SHARED_BY_PROFILE["sage"]
    if profile == "haskell":
        return HASKELL + SHARED_BY_PROFILE["haskell"]
    if profile == "rust":
        return RUST + SHARED_BY_PROFILE["rust"]
    if profile == "bun":
        return BUN + SHARED_BY_PROFILE["bun"]
    if profile == "bun-playwright":
        return BUN + (check("browser-app-boot", "correctness", "caller", "app-boot"),) + SHARED_BY_PROFILE["bun-playwright"]
    if profile == "bun-python":
        return PYTHON + BUN + SHARED_BY_PROFILE["bun-python"]
    if profile == "lean":
        return LEAN
    if profile == "docs-and-configs":
        return (check("document-links", "correctness", "docs-and-configs", "_check-links"),)
    if profile == "qc-tooling":
        return QC_TOOLING
    raise ValueError(f"Unknown profile: {profile}")


TEST_SUITES = frozenset({"_pytest_with_coverage", "_coverage", "_sage-pytest-coverage"})
COVERAGE_REPORTS = frozenset({"_diff-cover", "_sage-diff-cover"})
SAGE_CHECKS = frozenset({"_sage-syntax", "_sage-mypy", "_vulture", "_sage-ast-grep"})
SHARD = re.compile(r"tests-(?P<index>[1-9][0-9]*)-of-(?P<count>[1-9][0-9]*)")


def shard_of(part: str) -> str | None:
    """Return the ``INDEX/COUNT`` of a shard part, in the form that test runners take."""
    match = SHARD.fullmatch(part)
    if match is None or int(match["index"]) > int(match["count"]):
        return None
    return f"{match['index']}/{match['count']}"


def needs_sage(spec: Check) -> bool:
    return spec.file == "sage" and spec.recipe in SAGE_CHECKS


def select_part(checks: tuple[Check, ...], part: str) -> tuple[Check, ...]:
    """Return the checks that one job of a split run owns."""
    if part == "all":
        return checks
    if part == "tests":
        recipes = TEST_SUITES | COVERAGE_REPORTS
        selected = tuple(spec for spec in checks if spec.recipe in recipes)
    elif part == "checks":
        selected = tuple(spec for spec in checks if spec.recipe not in TEST_SUITES | COVERAGE_REPORTS)
    elif part == "checks-static":
        selected = tuple(spec for spec in checks if spec.recipe not in TEST_SUITES | COVERAGE_REPORTS and not needs_sage(spec))
    elif part == "checks-sage":
        selected = tuple(spec for spec in checks if needs_sage(spec))
    elif part == "with-sage":
        if not any(needs_sage(spec) for spec in checks):
            raise ValueError("The part with-sage belongs to the sage profile")
        selected = tuple(spec for spec in checks if spec.recipe in TEST_SUITES | COVERAGE_REPORTS or needs_sage(spec))
    elif part == "coverage":
        selected = tuple(spec for spec in checks if spec.recipe in COVERAGE_REPORTS)
    elif shard_of(part) is not None:
        selected = tuple(spec for spec in checks if spec.recipe in TEST_SUITES)
    else:
        raise ValueError(f"Unknown part of a CI run: {part}")
    if not selected:
        raise ValueError(f"The part {part} of this CI run holds no check")
    return selected


def part_environment(part: str, report_dir: Path) -> dict[str, str]:
    """Return what the recipes of a shard or of the joint coverage report read."""
    shard = shard_of(part)
    if shard is None and part != "coverage":
        return {}
    directory = Path(os.environ.get("QC_COVERAGE_DIR", report_dir / "coverage")).resolve()
    environment = {"QC_COVERAGE_DIR": str(directory)}
    if shard is not None:
        environment["QC_TEST_SHARD"] = shard
    return environment


def ambient_checks(profile: str) -> tuple[Check, ...]:
    checks = []
    if profile in ("python", "sage", "bun", "bun-python", "bun-playwright", "rust"):
        checks.append(check("whole-tree-semgrep", "debt", "shared", "_ambient-semgrep"))
    if profile in ("python", "bun-python", "qc-tooling"):
        checks.append(check("python-maintenance", "debt", "python", "_ambient-python-debt"))
    if profile in ("bun", "bun-python", "bun-playwright"):
        checks.append(check("bun-maintenance", "debt", "bun", "_ambient-bun-debt"))
    return tuple(checks)


def compare_results(current: dict, previous: dict | None) -> dict:
    """Stable per-check burndown, without treating a missing baseline as zero failures."""
    now = {item["id"] for item in current["checks"] if item["status"] == "failed"}
    if previous is None or previous.get("profile") != current["profile"] or previous.get("tier") != current["tier"]:
        return {"baseline": "unavailable", "open": sorted(now), "new": [], "persistent": [], "resolved": []}
    old = {item["id"] for item in previous["checks"] if item["status"] == "failed"}
    return {
        "baseline": previous.get("generated_at", "available"),
        "open": sorted(now),
        "new": sorted(now - old),
        "persistent": sorted(now & old),
        "resolved": sorted(old - now),
    }



LOCATED = re.compile(
    r"^(?:(?:error|warning): )?(?P<path>[^\s:]+\.(?:py|pyi|sage|lean|rs|ts|tsx|js|jsx|toml|json|ya?ml|md))"
    r":(?P<line>[0-9]+)(?::[0-9]+)?:\s*(?P<message>.+)$"
)
PYTEST = re.compile(r"^(?:FAILED|ERROR)\s+(?P<node>\S+)(?:\s+-\s+(?P<message>.*))?$")


def extract_findings(spec: Check, logfile: Path, exit_code: int) -> list[dict]:
    """Return identified failures, retaining their source location and full log."""
    if exit_code == 0:
        return []
    findings: dict[str, dict] = {}
    with logfile.open(encoding="utf-8", errors="replace") as stream:
        for raw_line in stream:
            line = raw_line.strip()
            match = PYTEST.match(line)
            if match:
                location = match["node"]
                number = None
                message = match["message"] or "pytest case failed"
            else:
                match = LOCATED.match(line)
                if not match:
                    continue
                location = match["path"]
                number = int(match["line"])
                message = match["message"]
            code = re.search(r"\[([a-z][a-z0-9-]+)\]$", message)
            rule = code.group(1) if code else ""
            normalized = " ".join(message.split())[:500]
            signature = "\x00".join((spec.id, location, rule, normalized))
            key = hashlib.sha256(signature.encode()).hexdigest()[:20]
            findings[key] = {
                "id": key, "check": spec.id, "category": spec.category,
                "location": location, "line": number, "rule": rule,
                "message": normalized, "log": logfile.name,
            }
    if not findings:
        key = hashlib.sha256((spec.id + "\x00unparsed-failure").encode()).hexdigest()[:20]
        findings[key] = {
            "id": key, "check": spec.id, "category": spec.category,
            "location": None, "line": None, "rule": "CHECK_FAILED",
            "message": f"Check returned {exit_code}; inspect {logfile.name}",
            "log": logfile.name,
        }
    return list(findings.values())


def compare_findings(current: dict, previous: dict | None) -> dict:
    """Findings-level debt movement; an older check-only report is not a baseline."""
    active = {item["id"] for item in current["findings"]}
    if (
        previous is None or "findings" not in previous
        or previous.get("profile") != current["profile"]
        or previous.get("tier") != current["tier"]
    ):
        return {"baseline": "unavailable", "open": sorted(active),
                "new": [], "persistent": [], "resolved": []}
    prior = {item["id"] for item in previous["findings"]}
    return {"baseline": previous.get("generated_at", "available"),
            "open": sorted(active), "new": sorted(active - prior),
            "persistent": sorted(active & prior), "resolved": sorted(prior - active)}


def run(
    profile: str,
    tier: str,
    report_dir: Path,
    *,
    enforcement: str = "none",
    caller_checks: tuple[Check, ...] = (),
    part: str = "all",
) -> int:
    if enforcement not in ("none", "correctness", "all"):
        raise ValueError(f"Unknown enforcement mode: {enforcement}")
    checks = select_part((ci_checks(profile) if tier == "ci" else ambient_checks(profile)) + caller_checks, part)
    if len({spec.id for spec in checks}) != len(checks):
        raise ValueError("Duplicate CI diagnostic check ID")
    report_dir.mkdir(parents=True, exist_ok=True)
    results = []
    findings = []
    for spec in checks:
        logfile = report_dir / f"{spec.id}.log"
        command = spec.command()
        print(f"[{spec.category}] {spec.id}", flush=True)
        with logfile.open("w", encoding="utf-8") as stream:
            try:
                env = {**os.environ, "AI_REVIEW_CI_FAILURE_MODE": "triage", **part_environment(part, report_dir)}
                process = subprocess.Popen(
                    command, env=env, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, errors="replace",
                )
                assert process.stdout is not None
                for line in process.stdout:
                    stream.write(line)
                    stream.flush()
                    sys.stdout.write(line)
                    sys.stdout.flush()
                exit_code = process.wait()
            except OSError as error:
                stream.write(f"Unable to launch check: {error}\n")
                exit_code = 127
        check_findings = extract_findings(spec, logfile, exit_code)
        findings.extend(check_findings)
        results.append(
            {
                "finding_count": len(check_findings),
                "id": spec.id,
                "category": spec.category,
                "status": "passed" if exit_code == 0 else "failed",
                "exit_code": exit_code,
                "command": command,
                "log": logfile.name,
            }
        )

    failures = [r for r in results if r["status"] == "failed"]
    payload = {
        "schema_version": 1,
        "phase": "development",
        "profile": profile,
        "tier": tier,
        "part": part,
        "enforcement": enforcement,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checks": results,
        "findings": findings,
        "failed_checks": len(failures),
    }
    (report_dir / "results.json").write_text(json.dumps(payload, indent=2) + "\n")
    baseline_path = report_dir / "previous-results.json"
    previous = None
    if baseline_path.is_file():
        try:
            previous = json.loads(baseline_path.read_text())
        except (ValueError, OSError):
            pass
    burndown = compare_results(payload, previous)
    burndown["finding_burndown"] = compare_findings(payload, previous)
    (report_dir / "burndown.json").write_text(json.dumps(burndown, indent=2) + "\n")
    summary = [
        f"## {profile} {tier}{'' if part == 'all' else f' ({part})'} — development diagnostics",
        "",
        f"{len(results) - len(failures)} passed; {len(failures)} failed. Failures are recorded, not waived.",
        "",
        "| Check | Class | Result | Evidence |",
        "|---|---|---|---|",
    ]
    for result in results:
        summary.append(f"| {result['id']} | {result['category']} | {result['status']} | {result['log']} |")
    summary += [
        "", "### Burndown", "",
        "Previous matching CI snapshot unavailable." if burndown["baseline"] == "unavailable" else
        f"{len(burndown['new'])} newly failing; {len(burndown['persistent'])} persistent; {len(burndown['resolved'])} resolved.",
        "Open checks: " + (", ".join(burndown["open"]) if burndown["open"] else "none"),
        "",
        f"{len(findings)} individual findings retained.",
        ("Previous finding snapshot unavailable." if burndown["finding_burndown"]["baseline"] == "unavailable"
         else (f"{len(burndown['finding_burndown']['new'])} new; "
               f"{len(burndown['finding_burndown']['persistent'])} persistent; "
               f"{len(burndown['finding_burndown']['resolved'])} resolved findings.")),
        "", "Logs, results.json and burndown.json are retained as CI artifacts.",
        {
            "none": "Findings are recorded without blocking publication.",
            "correctness": "Correctness failures block publication; debt remains diagnostic.",
            "all": "All findings block publication (stabilized phase).",
        }[enforcement],
    ]
    markdown = "\n".join(summary) + "\n"
    (report_dir / "summary.md").write_text(markdown)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as output:
            output.write(markdown)
    print(f"Recorded {len(results)} checks ({len(failures)} failures) in {report_dir}", flush=True)
    blocking_failures = [
        result
        for result in failures
        if enforcement == "all" or (enforcement == "correctness" and result["category"] == "correctness")
    ]
    return 1 if blocking_failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile")
    parser.add_argument("--tier", choices=["ci", "ambient"], default="ci")
    parser.add_argument("--report-dir", type=Path, default=Path(os.environ.get("QC_TRIAGE_DIR", ".qc-triage")))
    parser.add_argument(
        "--enforcement",
        choices=("none", "correctness", "all"),
        default=os.getenv("QC_ENFORCEMENT", "none"),
        help="Failure classes that make the command fail",
    )
    parser.add_argument(
        "--part", default=os.environ.get("QC_PART", "all"),
        help="Part of a split run: all, tests, checks, tests-I-of-N or coverage",
    )
    parser.add_argument(
        "--caller-check", nargs=2, action="append", default=[], metavar=("ID", "RECIPE"),
        help="Include a consuming repository's own Just recipe as an independent debt check",
    )
    args = parser.parse_args()
    try:
        for item_id, recipe in args.caller_check:
            if not re.fullmatch(r"[a-z][a-z0-9-]*", item_id):
                raise ValueError(f"Invalid caller check ID: {item_id!r}")
            if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", recipe):
                raise ValueError(f"Invalid caller recipe name: {recipe!r}")
        extras = tuple(check(item_id, "debt", "caller", recipe) for item_id, recipe in args.caller_check)
        return run(
            args.profile, args.tier, args.report_dir,
            enforcement=args.enforcement,
            caller_checks=extras,
            part=args.part,
        )
    except ValueError as error:
        parser.error(str(error))
    return 2


if __name__ == "__main__":
    sys.exit(main())
