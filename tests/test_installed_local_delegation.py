"""Real downstream Just recipes retain the installed shared local-check contract."""

from pathlib import Path

import pytest

from ai_review_ci.doctor import doctor_preflight
from ai_review_ci.gates import check_delegation
from tests.test_doctor import create_target


@pytest.mark.parametrize("invalid", ["", "swapped", "ignored-error", "local-ci"])
def test_installed_checkpoint_delegation(tmp_path: Path, invalid: str) -> None:
    target = create_target(tmp_path, "python")
    justfile = target / "justfile"
    source = justfile.read_text()
    source = source.replace("just -f ~/ai-review-ci/justfiles/python.just -d . test-commit", "ai-review-ci local-check --scope staged")
    source = source.replace("just -f ~/ai-review-ci/justfiles/python.just -d . test-push", "ai-review-ci local-check --scope push")
    if invalid == "swapped":
        source = source.replace("--scope staged", "--scope push")
    elif invalid == "ignored-error":
        source = source.replace("--scope push", "--scope push || true")
    elif invalid == "local-ci":
        source = source.replace("just -f ~/ai-review-ci/justfiles/python.just -d . test-ci", "ai-review-ci local-check --scope push")
    justfile.write_text(source)
    if invalid:
        with pytest.raises(SystemExit):
            check_delegation(target, "python")
        with pytest.raises(SystemExit):
            doctor_preflight(target)
    else:
        check_delegation(target, "python")
        doctor_preflight(target)
