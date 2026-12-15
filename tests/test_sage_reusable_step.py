import importlib.util
import json
import os
from pathlib import Path
import shutil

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
