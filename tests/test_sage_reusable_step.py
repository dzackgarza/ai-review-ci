import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("sage_run_step", ROOT / "ci/sage-run-step.py")
assert SPEC is not None and SPEC.loader is not None
STEP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STEP)


def test_action_step_uses_caller_paths_and_scoped_credentials(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    action = tmp_path / "actions/cache/dist/restore-only/index.js"
    action.parent.mkdir(parents=True)
    action.write_text("""
const fs = require('node:fs');
const assert = require('node:assert/strict');
assert.equal(process.env.HOME, process.cwd());
assert.equal(process.env.INPUT_PATH, '~/cache\\nrelative');
assert.equal(process.env.INPUT_KEY, 'exact-key');
assert.equal(process.env['INPUT_RESTORE-KEYS'], 'prefix-');
assert.equal(process.env.ACTIONS_RUNTIME_TOKEN, 'scoped-service-token');
assert.equal(process.env.GH_TOKEN, undefined);
assert.equal(process.env.ACTIONS_ID_TOKEN_REQUEST_TOKEN, undefined);
fs.appendFileSync(process.env.GITHUB_OUTPUT, 'cache-hit=true\\n');
fs.appendFileSync(process.env.GITHUB_ENV, 'ACTIONS_RUNTIME_TOKEN=poison\\nSAFE=value\\n');
fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, 'restored\\n');
""")
    (state / "environment.json").write_text(json.dumps({"ACTIONS_RUNTIME_TOKEN": "stale", "GH_TOKEN": "stale-github", "INPUT_PATH": "stale"}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("INPUT_PATH", "~/cache\nrelative")
    monkeypatch.setenv("INPUT_KEY", "exact-key")
    monkeypatch.setenv("INPUT_RESTORE-KEYS", "prefix-")
    monkeypatch.setenv("ACTIONS_RUNTIME_TOKEN", "scoped-service-token")
    monkeypatch.setenv("GH_TOKEN", "must-not-reach-action")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "must-not-reach-action")
    node = shutil.which("node")
    assert node is not None
    assert STEP.main("cache-restore", state=state, actions=tmp_path / "actions", node=node) == 0
    assert (state / "last-output").read_text() == "cache-hit=true\n"
    assert (state / "last-summary").read_text() == "restored\n"
    assert json.loads((state / "environment.json").read_text()) == {"SAFE": "value"}


def test_action_step_rejects_arbitrary_entrypoint(tmp_path):
    with pytest.raises(ValueError, match="Unsupported Sage action"):
        STEP.main("../../untrusted.js", state=tmp_path, actions=tmp_path, node="node")


def test_reusable_workflow_keeps_caller_code_and_action_paths_inside_sage():
    import yaml

    job = yaml.safe_load((ROOT / ".github/workflows/_qc.yml").read_text())["jobs"]["qc"]
    steps = {step["name"]: step for step in job["steps"] if "name" in step}
    assert "container" not in job
    for name in (
        "Install QC commands", "Install QC system packages", "Install pandoc-flowmark (pinned)",
        "Trust the CI checkout", "Key the project CI environment cache", "Provision project CI environment",
        "Install project dependencies", "Resolve diff base on first branch push", "Fetch repository policy metadata",
        "Run QC tier", "Preserve current diagnostics as next branch baseline", "Run gh-boundary tests",
    ):
        assert steps[name]["shell"] == "qc-run {0}", name
    for name, step in steps.items():
        if not step.get("uses", "").startswith(("actions/cache/", "actions/upload-artifact@")):
            continue
        sage = steps[f"{name} (Sage caller)"]
        assert sage["uses"] == "actions/github-script@ed597411d8f924073f98dfc5c65a23a2325f34cd"
        assert "inputs.profile == 'sage' && inputs.tier == 'test-ci'" in sage["if"]
        assert "inputs.profile != 'sage' || inputs.tier != 'test-ci'" in step["if"]
        for key, value in step["with"].items():
            env_key = "QC_ACTION_" + key.upper().replace("-", "_")
            assert str(sage["env"][env_key]).lower() == str(value).lower(), (name, key)
        assert "ai-review-ci-sage/runner" in sage["with"]["script"]
    assert steps["Dispose the Sage caller and native build broker"]["if"].startswith("always()")


def test_sage_checkout_trust_covers_both_exact_mounted_repositories(tmp_path):
    import yaml

    home = tmp_path / "caller-home"
    workspace = tmp_path / "workspace"
    infra = home / "ai-review-ci"
    unrelated = home / "untrusted"
    for repository in (workspace, infra, unrelated):
        repository.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repository)], check=True)
    env = {**os.environ, "HOME": str(home), "GITHUB_WORKSPACE": str(workspace),
           "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1", "LC_ALL": "C"}

    def inspect(repository):
        return subprocess.run(["git", "-C", str(repository), "rev-parse", "--is-inside-work-tree"],
                              env=env, capture_output=True, text=True)

    for repository in (workspace, infra, unrelated):
        denied = inspect(repository)
        assert denied.returncode != 0 and "dubious ownership" in denied.stderr
    job = yaml.safe_load((ROOT / ".github/workflows/_qc.yml").read_text())["jobs"]["qc"]
    trust = next(step for step in job["steps"] if step.get("name") == "Trust the CI checkout")
    subprocess.run(["bash", "-eo", "pipefail", "-c", trust["run"]], env=env, check=True)
    for repository in (workspace, infra):
        trusted = inspect(repository)
        assert trusted.returncode == 0, trusted.stderr
        assert trusted.stdout.strip() == "true"
    denied = inspect(unrelated)
    assert denied.returncode != 0 and "dubious ownership" in denied.stderr
