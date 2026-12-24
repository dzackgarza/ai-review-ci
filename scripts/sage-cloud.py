# /// script
# requires-python = ">=3.14"
# ///
import json
import subprocess
import sys
from pathlib import Path

REPO = "ghcr.io/dzackgarza/sage"


def prepare() -> None:
    tree = Path.home() / "Dropbox/repos/sage"
    git = ["git", "-C", str(tree)]
    if subprocess.check_output([*git, "branch", "--show-current"]).strip() != b"develop":
        sys.exit("Sage needs the canonical develop checkout")
    subprocess.run([*git, "fetch", "origin", "develop"], check=True)
    head = subprocess.check_output([*git, "rev-parse", "origin/develop"], text=True).strip()
    subprocess.run([*git, "merge-base", "--is-ancestor", "HEAD", head], check=True)
    tag = f"{REPO}:develop"
    subprocess.run(["docker", "pull", "--quiet", tag], stdout=sys.stderr, check=True)
    record, = json.loads(subprocess.check_output(["docker", "image", "inspect", tag]))
    revision = record["Config"]["Labels"]["org.opencontainers.image.revision"]
    image, = [name for name in record["RepoDigests"] if name.startswith(REPO + "@")]
    if subprocess.run([*git, "merge-base", "--is-ancestor", revision, head]).returncode:
        sys.exit(f"Published image {revision} is not in the history of develop at {head}")
    print(image, revision)


if __name__ == "__main__":
    prepare()
