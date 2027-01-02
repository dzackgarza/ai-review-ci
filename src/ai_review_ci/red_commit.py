"""Commit a verified regression and publish its checkpoint on the owner's main."""

import math
import os
import shlex
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from typing import Annotated, NoReturn

from cyclopts import Parameter

from ai_review_ci.doctor import _github_repo
from ai_review_ci.focused_test import git_path, junit_counts, run_logged

RED_PROOF_TRAILER = "Red-Proof"

_SKILL_POINTER = (
    'Use ai-review-ci red-commit --issue <issue> --test-command "<focused command>" -m "<message>". '
    "The command must produce native JUnit evidence. See git-integration-workflow and test-guidelines."
)


def _reject(message: str) -> NoReturn:
    print(f"red-commit rejected: {message}\n{_SKILL_POINTER}", file=sys.stderr)
    sys.exit(1)


def _git_output(target: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(["git", *args], cwd=target, input=stdin, text=True, stdout=subprocess.PIPE, check=True).stdout.strip()


def _require_managed_gate(target: Path) -> None:
    """Use the installed hook's exemption predicate without duplicating its policy."""
    hook = Path(_git_output(target, "rev-parse", "--git-path", "hooks/pre-commit"))
    hook = (target / hook).resolve()
    exemption = hook.with_name("qc-exempt.sh")
    if not hook.is_file() or not os.access(hook, os.X_OK) or not exemption.is_file():
        _reject("no installed ai-review-ci pre-commit gate; commit normally with git commit.")
    result = subprocess.run(
        ["sh", "-e", "-c", '. "$1"; qc_should_gate pre-commit', str(hook), str(exemption)],
        cwd=target,
    )
    if result.returncode != 0:
        _reject("QC-exempt repository or unavailable gate; commit normally with git commit.")


def _candidate_proof(target: Path, tree: str, base: str, command: list[str], report: Path, timeout: float) -> int:
    """Test the exact staged tree without exposing the caller's checkout or index."""
    local_git_vars = set(_git_output(target, "rev-parse", "--local-env-vars").splitlines())
    env = {key: value for key, value in os.environ.items() if key not in local_git_vars}
    python = target / ".venv/bin/python"
    if python.is_file():
        env["AI_REVIEW_CI_TEST_PYTHON"] = str(python)
    logs = git_path(target, "--path-format=absolute", "--git-common-dir") / "ai-review-ci" / "red-commit"
    logs.mkdir(parents=True, exist_ok=True)
    evidence = Path(mkdtemp(prefix="run-", dir=logs))
    with TemporaryDirectory(prefix="ai-review-ci-red-commit-") as tmp:
        checkout = Path(tmp) / "candidate"
        subprocess.run(
            ["git", "worktree", "add", "--detach", "--no-checkout", str(checkout), base],
            cwd=target, env=env, check=True,
        )
        try:
            subprocess.run(["git", "read-tree", "--reset", "-u", tree], cwd=checkout, env=env, check=True)
            env["PYTHONPATH"] = os.pathsep.join(
                [str(checkout / "src"), str(checkout), *filter(None, [env.get("PYTHONPATH", "")])]
            )
            recipe = subprocess.run(["just", "--show", "test-commit"], cwd=checkout, env=env, stdout=subprocess.DEVNULL)
            if recipe.returncode != 0:
                _reject("the staged candidate has no runnable test-commit recipe.")
            output = (checkout / report).resolve()
            native_reports = (output, Path(f"{output}.json"))
            if any(not path.resolve().is_relative_to(checkout) or path.exists() for path in native_reports):
                _reject("the JUnit report and native companion must be new files inside the isolated candidate, not tracked or stale evidence.")
            env["AI_REVIEW_CI_JUNIT_REPORT"] = str(output)
            try:
                status = run_logged(command, checkout, timeout, evidence / "output.log", env)
            except OSError as error:
                _reject(f"the test runtime is unavailable: {error}")
            for source, name in zip(native_reports, ("junit.xml", "junit.xml.json")):
                if source.is_file():
                    shutil.copyfile(source, evidence / name)
            if status not in (0, 1):
                _reject(f"the test command returned operational status {status}, not a behavioral failure. Full log: {evidence / 'output.log'}")
            try:
                count, failures, errors = junit_counts(output)
            except (OSError, ET.ParseError, ValueError) as error:
                _reject(f"no fresh valid JUnit evidence from the test command: {error}")
            if count == 0 or errors:
                _reject(f"not a behavioral red proof: executed={count}, failing cases={failures}, runner errors={errors}. Evidence: {evidence}")
            if status != 1 or failures == 0:
                _reject(f"the selected tests did not establish a behavioral failure: exit={status}, failing cases={failures}. Evidence: {evidence}")
            print(f"Verified {failures} failing test case(s), no runner errors. Evidence: {evidence}")
            return failures
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(checkout)], cwd=target, env=env, check=True)


def _head(target: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "HEAD"],
        cwd=target, text=True, stdout=subprocess.PIPE, check=False,
    )
    if result.returncode == 1:
        return ""
    result.check_returncode()
    return result.stdout.strip()


def _publication(target: Path, head: str) -> str:
    """Only the owner's existing main can receive an automatic checkpoint."""
    if "origin" not in _git_output(target, "remote").splitlines():
        return ""
    urls = _git_output(target, "remote", "get-url", "--push", "--all", "origin").splitlines()
    if not any(_github_repo(url).startswith("dzackgarza/") for url in urls):
        return ""
    if len(urls) != 1 or _git_output(target, "branch", "--show-current") != "main":
        _reject("Use main with one owned push destination for the checkpoint.")
    url = urls[0]
    tip = _git_output(target, "ls-remote", "--heads", url, "refs/heads/main").split()
    if not head or tip != [head, "refs/heads/main"]:
        _reject("Reconcile main with its published head before starting another checkpoint.")
    return url


def _publish(target: Path, url: str, parent: str, tree: str, command: list[str]) -> str:
    revision = _head(target)
    if _git_output(target, "log", "-1", "--format=%P %T", revision).split() != [parent, tree]:
        _reject("The checkpoint changed during the commit. Reconcile it before continuing.")
    env = os.environ.copy()
    if command[0] == "env":
        for word in command[1:]:
            if "=" not in word:
                break
            if word.startswith("AI_REVIEW_CI_TEST_PYTHON="):
                env["AI_REVIEW_CI_TEST_PYTHON"] = word.split("=", 1)[1]
    if _git_output(target, "remote", "get-url", "--push", "--all", "origin") != url:
        _reject("The push destination changed during the proof. Reconcile the checkpoint.")
    subprocess.run(["git", "push", "origin", f"{revision}:refs/heads/main"], cwd=target, env=env, check=True)
    _git_output(target, "fetch", "--no-tags", "--quiet", url, "refs/heads/main")
    _git_output(target, "merge-base", "--is-ancestor", revision, "FETCH_HEAD")
    return revision


def red_commit(
    *,
    issue: int,
    message: Annotated[str, Parameter(name=["-m", "--message"])],
    test_command: str,
    junit_report: Path = Path("red-proof.xml"),
    timeout: float = 60,
    target: Path = Path("."),
) -> None:
    """Verify and commit a red proof, publishing it on the owner's main.

    The focused command runs without a shell in an isolated staged worktree.
    It must exit 1 and produce a fresh native JUnit report with an actual failing
    test case and no runner errors. Syntax-pass hooks are expected and remain
    active for the commit. No hook is bypassed.

    junit_report is relative to the isolated worktree. The shared focused
    runner uses the supplied AI_REVIEW_CI_JUNIT_REPORT environment variable;
    other runners must receive their native report option in test_command.
    The source checkout's prepared .venv interpreter is exposed to the shared
    runner through AI_REVIEW_CI_TEST_PYTHON; test source stays in the isolated
    snapshot. Ignored environments are not copied. Complete logs and reports
    are retained under the Git directory.
    """
    if issue <= 0:
        _reject(f"--issue must be a positive owning-issue number (got {issue}).")
    if not message.strip():
        _reject("a commit message describing the red proof is required (-m).")
    command = shlex.split(test_command)
    if not command:
        _reject("--test-command must select a real focused test.")
    if junit_report.is_absolute() or ".." in junit_report.parts:
        _reject("--junit-report must be a relative output path inside the isolated candidate.")
    if not math.isfinite(timeout) or timeout <= 0:
        _reject("--timeout must be a finite positive number.")
    target = Path(_git_output(target.resolve(), "rev-parse", "--show-toplevel"))
    _require_managed_gate(target)
    tree = _git_output(target, "write-tree")
    head = _head(target)
    destination = _publication(target, head)
    base = head or _git_output(
        target, "commit-tree", _git_output(target, "mktree", stdin=""),
        "-m", "Temporary empty baseline for red proof",
    )
    failures = _candidate_proof(target, tree, base, command, junit_report, timeout)
    if _head(target) != head or _git_output(target, "write-tree") != tree:
        _reject("HEAD or staged candidate changed during the proof; run it again.")
    body = (
        f"{message.rstrip()}\n\n{RED_PROOF_TRAILER}: #{issue}\n"
        f"Red-Test: {shlex.join(command)}\n"
        f"Red-Result: {failures} failing test case(s); zero runner errors; native exit 1."
    )
    subprocess.run(["git", "commit", "-m", body], cwd=target, check=True)
    if destination:
        revision = _publish(target, destination, head, tree, command)
        print(f"Published {revision} on main for issue #{issue}. Land the green fix next.")
        return
    print(f"Red proof committed for issue #{issue} with the ordinary hooks active. Land the green fix next.")
