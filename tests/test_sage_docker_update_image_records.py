"""After sage-docker-update the sage-tree checkout is at the release's revision and the build records are the release's."""

from pathlib import Path

import pytest

from tests import sage_runtime
from tests.test_sage_docker_update import IMAGE, RECORDS, SageHome, git


pytestmark = pytest.mark.host_boundary
PREVIOUS_IMAGE = "ghcr.io/dzackgarza/sage@sha256:" + "a" * 64


def test_update_replaces_the_previous_release_and_its_build_records(tmp_path: Path) -> None:
    sage = SageHome(tmp_path, {"sage-research": {"running": "true", "sage.config": "previous", "sage.image": PREVIOUS_IMAGE}})

    result = sage.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert sage.resolved.read_text() == PREVIOUS_IMAGE
    assert git("rev-parse", "HEAD", cwd=sage.tree) == sage.revisions[1]
    for record in RECORDS:
        assert (sage.tree / record).read_text() == f"current {record}\n", record
    container = sage_runtime.containers(sage.state)
    assert list(container) == ["sage-research"]
    assert container["sage-research"]["sage.image"] == IMAGE
    assert container["sage-research"]["running"] == "true"
    assert ["rmi", PREVIOUS_IMAGE] in sage_runtime.calls(sage.state)
