"""Run the existing native build contracts through the real mounted Sage broker.

This file is explicitly selected by the hosted Sage boundary job; ordinary
host pytest retains every original local and host-protocol regression.
"""
from pathlib import Path
import os

import pytest

from tests import test_justfiles as fixtures
private_recipe_failure_mode = fixtures.private_recipe_failure_mode


@pytest.fixture(autouse=True, scope="module")
def mounted_broker() -> None:
    endpoint = Path("/run/ai-review-ci")
    assert (endpoint / "native-build.sock").is_socket()
    assert os.statvfs(endpoint).f_flag & os.ST_RDONLY
    assert not Path("/var/run/docker.sock").exists()
    assert not Path("/run/docker.sock").exists()
    assert not Path("/opt/ai-review-ci/runner").exists()


@pytest.mark.parametrize("location", ["configured-hook", "runtime", "unconfigured-hook", "transitive-build", "inactive-build"])
def test_sage_hatch_ownership(tmp_path: Path, location: str) -> None:
    fixtures.test_aislop_distinguishes_hatch_build_hook_ownership(tmp_path, location)


def test_sage_source_build_isolation(tmp_path: Path) -> None:
    fixtures.test_aislop_hatch_source_build_isolation(tmp_path, "external")


@pytest.mark.parametrize("constraint_source", ["external", "manifest", "external-symlink"])
def test_sage_nested_constraints(tmp_path: Path, constraint_source: str) -> None:
    fixtures.test_aislop_hatch_nested_source_build_constraints(tmp_path, constraint_source, "external")


@pytest.mark.parametrize("case", ["discovery-writes", "symlink-hook", "host-filesystem", "host-environment", "git-context"])
def test_sage_native_boundary(tmp_path: Path, case: str) -> None:
    fixtures.test_aislop_hatch_native_boundary(tmp_path, case, "external")


@pytest.mark.parametrize("changed_input", ["constraint", "local-source"])
def test_sage_changed_inputs(tmp_path: Path, changed_input: str) -> None:
    fixtures.test_aislop_hatch_rejects_inputs_changed_during_native_install(tmp_path, changed_input, "external")


def test_sage_network_boundary(tmp_path: Path) -> None:
    fixtures.test_aislop_hatch_host_bridge_install_network_discovery_offline(tmp_path, "external")
