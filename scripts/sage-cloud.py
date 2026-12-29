# /// script
# requires-python = ">=3.14"
# ///
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = "ghcr.io/dzackgarza/sage"
REGCTL = Path.home() / ".local/libexec/sage/regctl"


def check_load_space(image: str, layers: list[str]) -> None:
    """Docker stages the export on disk while unpacking the new layer suffix."""
    root = subprocess.check_output(["docker", "info", "--format", "{{.DockerRootDir}}"], text=True).strip()
    manifest = json.loads(subprocess.check_output([
        REGCTL, "manifest", "get", "--platform", "linux/amd64", image, "--format", "raw-body",
    ]))
    sizes = [layer["size"] for layer in manifest["layers"]]
    current = subprocess.run(["docker", "inspect", "--format", "{{.Image}}", "sage-research"],
                             capture_output=True, text=True)
    shared = 0
    if current.returncode == 0:
        record, = json.loads(subprocess.check_output(["docker", "image", "inspect", current.stdout.strip()]))
        for old, new in zip(record["RootFS"]["Layers"], layers):
            if old != new:
                break
            shared += 1
    estimate = sum(sizes) + sum(sizes[shared:])
    free = shutil.disk_usage(root).free
    if free < estimate:
        sys.exit(f"Sage import needs about {estimate / 2**30:.1f} GiB or more, {free / 2**30:.1f} GiB free at {root}")


def mounted_release(tag: str, git: list[str], head: str) -> None:
    digest = subprocess.check_output([REGCTL, "image", "digest", tag], text=True).strip()
    image = f"{REPO}@{digest}"
    local = "localhost/sage-mounted:" + digest.removeprefix("sha256:")
    platform = ["--platform", "linux/amd64"]
    config = json.loads(subprocess.check_output([REGCTL, "image", "inspect", *platform, image, "--format", "raw-body"]))
    revision = config["config"]["Labels"]["org.opencontainers.image.revision"]
    subprocess.run([*git, "merge-base", "--is-ancestor", revision, head], check=True)
    inspect = ["docker", "image", "inspect", local]
    cached = subprocess.run(inspect, capture_output=True)
    if cached.returncode:
        check_load_space(image, config["rootfs"]["diff_ids"])
        converter = Path(__file__).with_name("sage_mounted.py")
        subprocess.run([
            "bash", "-eo", "pipefail", "-c",
            '"$1" image export --platform linux/amd64 "$2" | "$3" "$4" "$2" | docker load >&2',
            "sage-mount", REGCTL, image, sys.executable, converter,
        ], check=True)
        cached = subprocess.run(inspect, capture_output=True, check=True)
    record, = json.loads(cached.stdout)
    labels = record["Config"]["Labels"]
    if (labels.get("local.sage.source") != image or labels.get("local.sage.mount") != "/repos"
            or labels.get("org.opencontainers.image.revision") != revision):
        sys.exit("The local Sage image does not match the published release")
    print(image, revision, local)


def prepare() -> None:
    tree = Path.home() / "Dropbox/repos/sage"
    git = ["git", "-C", str(tree)]
    if subprocess.check_output([*git, "branch", "--show-current"]).strip() != b"develop":
        sys.exit("Sage needs the canonical develop checkout")
    subprocess.run([*git, "fetch", "origin", "develop"], check=True)
    head = subprocess.check_output([*git, "rev-parse", "origin/develop"], text=True).strip()
    subprocess.run([*git, "merge-base", "--is-ancestor", "HEAD", head], check=True)
    tag = f"{REPO}:develop"
    if REGCTL.is_file():
        mounted_release(tag, git, head)
        return
    subprocess.run(["docker", "pull", "--quiet", tag], stdout=sys.stderr, check=True)
    record, = json.loads(subprocess.check_output(["docker", "image", "inspect", tag]))
    revision = record["Config"]["Labels"]["org.opencontainers.image.revision"]
    image, = [name for name in record["RepoDigests"] if name.startswith(REPO + "@")]
    if subprocess.run([*git, "merge-base", "--is-ancestor", revision, head]).returncode:
        sys.exit(f"Published image {revision} is not in the history of develop at {head}")
    print(image, revision)


if __name__ == "__main__":
    prepare()
