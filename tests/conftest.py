"""Shared fixtures: a real scratch checkout and grounded candidate reports.

The report models validate every cited path and line range against the
process CWD, so every test that touches validation runs inside a real
checkout tree built on disk — no synthetic stand-ins.
"""

from pathlib import Path
from typing import Any

import pytest

JsonDict = dict[str, Any]

APP_FILE = "src/app.py"
APP_LINES = 12
TEST_FILE = "tests/test_app.py"
TEST_LINES = 8


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A real reviewed-checkout tree, with CWD moved into it."""
    root = tmp_path / "checkout"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / APP_FILE).write_text("".join(f"line {i}\n" for i in range(1, APP_LINES + 1)))
    (root / TEST_FILE).write_text("".join(f"assert {i}\n" for i in range(1, TEST_LINES + 1)))
    monkeypatch.chdir(root)
    return root


def slop_finding(**overrides: Any) -> JsonDict:
    finding: JsonDict = {
        "tier": "tier1",
        "label": "SLOP",
        "category": "bridge-burning",
        "policy_code": None,
        "location": {"path": APP_FILE, "start_line": 2, "end_line": 4},
        "violated_invariant": "Every error path fails loudly, but this code substitutes a synthetic default on failure",
        "proof_command": "rg '2>/dev/null' src/app.py",
        "pattern": "stderr-suppression-with-fallback",
        "task_narrative": "Fetch the diff and abort on failure",
        "slop_narrative": "Suppressed stderr and returned an empty diff instead",
        "why_it_matters": "masked failure: reviews run on empty input",
        "user_surprise": "review passes although the diff fetch failed",
        "existential_justification": "graceful degradation",
        "failure_mode": "asymmetric-risk-model (#20)",
        "evidence": [{"kind": "diff-snippet", "path": APP_FILE, "lines": [2, 4]}],
    }
    finding.update(overrides)
    return finding


def slop_candidate(**overrides: Any) -> JsonDict:
    candidate: JsonDict = {
        "schema_version": 1,
        "report_type": "slop",
        "review_scope": [APP_FILE],
        "findings": [slop_finding()],
    }
    candidate.update(overrides)
    return candidate


LEAN_PROJECT = {
    ".gitignore": ".lake/\n",
    "lakefile.toml": 'name = "demo"\ndefaultTargets = ["Demo"]\n[[lean_lib]]\nname = "Demo"\n',
    "Demo.lean": "import Demo.Far\n",
    "Demo/Base.lean": "def base (n : Nat) : Nat := n + 1\n",
    "Demo/Near.lean": "import Demo.Base\n\ndef near : Nat := base 2\n",
    "Demo/Far.lean": "import Demo.Near\n\ntheorem far : near = 3 := rfl\n",
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A Git repository with a built Lake library of three modules, each importing the one before."""
    from tests.test_development_tiers import git
    from tests.test_local_feedback import commit, gate, published, put
    from tests.test_timing_history import require_command

    require_command("lake")
    repo = tmp_path / "repo"
    repo.mkdir()
    published(repo, LEAN_PROJECT)
    status, output = gate(repo, ["lake", "build"])
    assert status == 0, output
    put(repo, {"lake-manifest.json": (repo / "lake-manifest.json").read_text()})
    commit(repo, {})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return repo
