"""Two-arm evaluation of the pre-filter section of the disposition card.

Subcommands:
- arms     build the treatment and control skill copies from the pinned commit
"""

from __future__ import annotations

import io
import subprocess
import tarfile
from pathlib import Path

from cyclopts import App
from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SKILL = "skills/pr-feedback-triage"
ARMS = ("treatment", "control")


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


app = App(name="evaluate", help=__doc__)


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def load_pin() -> Pin:
    return Pin.model_validate_json((HERE / "pin.json").read_text())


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


if __name__ == "__main__":
    app()
