# /// script
# requires-python = ">=3.14"
# ///
import json
import subprocess
import sys
from pathlib import Path

REPO = "ghcr.io/dzackgarza/sage"
WORKFLOW = ".github/workflows/research-environment-image.yml"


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
    workflow = subprocess.check_output([*git, "show", f"{head}:{WORKFLOW}"], text=True)
    inputs = subprocess.check_output(["yq", ".on.push.paths[]", "-"], input=workflow, text=True)
    pathspecs = [f":(glob){path}" for path in inputs.splitlines()]
    if subprocess.check_output([*git, "diff", "--name-only", revision, head, "--", *pathspecs]):
        sys.exit(f"Published image {revision} lacks current develop inputs at {head}")
    print(image, head)


if __name__ == "__main__":
    prepare()
