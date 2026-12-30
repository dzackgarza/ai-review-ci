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


def import_mounted_image(image: str, config: dict) -> None:
    """Docker can reuse the active image's consecutive matching layers."""
    from sage_mounted import checkout_layer, load

    layers = config["rootfs"]["diff_ids"]
    root = subprocess.check_output(["docker", "info", "--format", "{{.DockerRootDir}}"], text=True).strip()
    manifest = json.loads(subprocess.check_output([
        REGCTL, "manifest", "get", "--platform", "linux/amd64", image, "--format", "raw-body",
    ]))
    sizes = [layer["size"] for layer in manifest["layers"]]
    current = subprocess.run(["docker", "inspect", "--format", "{{.Image}}", "sage-research"],
                             capture_output=True, text=True)
    shared = 0
    history = [entry for entry in config.get("history", []) if not entry.get("empty_layer")]
    if current.returncode == 0:
        record, = json.loads(subprocess.check_output(["docker", "image", "inspect", current.stdout.strip()]))
        for old, new, entry in zip(record["RootFS"]["Layers"], layers, history):
            if old != new or checkout_layer(entry):
                break
            shared += 1
    estimate = 2 * sum(sizes[shared:])
    free = shutil.disk_usage(root).free
    if free < estimate:
        sys.exit(f"Sage import needs about {estimate / 2**30:.1f} GiB or more, {free / 2**30:.1f} GiB free at {root}")
    load(REGCTL, image, config, manifest["layers"], shared)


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
        import_mounted_image(image, config)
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
    active = subprocess.run(["docker", "inspect", "--format", '{{index .Config.Labels "local.sage.mount"}}',
                             "sage-research"], capture_output=True, text=True)
    if active.stdout.strip() == "/repos":
        sys.exit("The mounted Sage image needs regctl for updates")
    subprocess.run(["docker", "pull", "--quiet", tag], stdout=sys.stderr, check=True)
    record, = json.loads(subprocess.check_output(["docker", "image", "inspect", tag]))
    revision = record["Config"]["Labels"]["org.opencontainers.image.revision"]
    image, = [name for name in record["RepoDigests"] if name.startswith(REPO + "@")]
    if subprocess.run([*git, "merge-base", "--is-ancestor", revision, head]).returncode:
        sys.exit(f"Published image {revision} is not in the history of develop at {head}")
    print(image, revision)


if __name__ == "__main__":
    prepare()
