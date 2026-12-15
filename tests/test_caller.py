import os
from pathlib import Path

from caller import VALUE


def test_actual_sage_caller_setup():
    assert VALUE == 7
    assert os.environ["QC_FIXTURE_PROVISIONED"] == "1"
    assert (Path.home() / ".cache/qc-reusable-fixture/marker").read_text() == "fixture-547\n"
    assert Path(".fixture-cache/marker").read_text() == "fixture-547\n"
    assert Path("/run/ai-review-ci/native-build.sock").is_socket()
    assert not Path("/var/run/docker.sock").exists()
    assert not Path("/run/docker.sock").exists()
