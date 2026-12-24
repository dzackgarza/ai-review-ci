# /// script
# requires-python = ">=3.14"
# ///
import gzip
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import time
from compression import zstd
from pathlib import Path
from tempfile import TemporaryDirectory

REMOTE = "dropbox:Cloud Archive/sage-oci-registry"
REPO = "ghcr.io/dzackgarza/sage"
WORKFLOW = ".github/workflows/research-environment-image.yml"
OCI = "application/vnd.oci.image."
PLATFORM = {"os": "linux", "architecture": "amd64"}
INDEX = "com.amazon.soci.index-digest"
IMAGE = "com.amazon.soci.image-manifest-digest"
LAYOUT = b'{"imageLayoutVersion":"1.0.0"}'


def encode(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def descriptor(blobs: Path, data: bytes, media: str) -> dict:
    ref = digest(data)
    (blobs / ref[7:]).write_bytes(data)
    return {"mediaType": media, "digest": ref, "size": len(data)}


def fetch(ref: str, cache: Path, work: Path) -> Path:
    path = cache / ref[7:]
    if not path.exists():
        path = work / ref[7:]
        helper = runpy.run_path(str(Path.home() / "gitclones/sage/docker/sage-image.py"))
        image = REPO.removeprefix("ghcr.io/")
        helper["fetch_blob"](helper["token"](image), image, ref, path)
    elif file_digest(path) != ref:
        raise ValueError(f"Incorrect source digest for {path}")
    return path


def read_remote(path: str) -> dict | None:
    result = subprocess.run(["rclone", "cat", path, "--retries", "1"], capture_output=True)
    if result.returncode in (3, 4):
        return None
    if result.returncode:
        raise RuntimeError(result.stderr.decode())
    return json.loads(result.stdout)


def upload(source: Path, target: str) -> None:
    subprocess.run([
        "rclone", "copy" if source.is_dir() else "copyto", source, target,
        "--immutable", "--checksum", "--transfers", "1", "--checkers", "1",
        "--stats", "1m", "--stats-one-line", "--stats-log-level", "NOTICE",
    ], check=True)


def convert(source: Path, media: str, diff_id: str, work: Path, blobs: Path) -> dict:
    packed = work / "layer.gz"
    opener = {OCI + "layer.v1.tar+zstd": zstd.open, OCI + "layer.v1.tar+gzip": gzip.open}
    raw_hash = hashlib.sha256()
    with opener[media](source, "rb") as raw, packed.open("wb") as output:
        with gzip.GzipFile(filename="", mode="wb", fileobj=output, compresslevel=6, mtime=0) as gz:
            while block := raw.read(1024**2):
                raw_hash.update(block)
                gz.write(block)
    if "sha256:" + raw_hash.hexdigest() != diff_id:
        raise ValueError(f"Incorrect uncompressed source digest for {source}")
    with gzip.open(packed) as gz:
        if "sha256:" + hashlib.file_digest(gz, "sha256").hexdigest() != diff_id:
            raise ValueError(f"Gzip output differs from {diff_id}")
    ref = file_digest(packed)
    size = packed.stat().st_size
    packed.rename(blobs / ref[7:])
    return {"mediaType": OCI + "layer.v1.tar+gzip", "digest": ref, "size": size}


def index_layer(layer: dict, diff_id: str, work: Path, blobs: Path) -> dict:
    layout = work / "input"
    store = layout / "blobs/sha256"
    store.mkdir(parents=True)
    name = layer["digest"][7:]
    os.link(blobs / name, store / name)
    config = PLATFORM | {"rootfs": {"type": "layers", "diff_ids": [diff_id]}}
    manifest = {"schemaVersion": 2, "mediaType": OCI + "manifest.v1+json",
                "config": descriptor(store, encode(config), OCI + "config.v1+json"), "layers": [layer]}
    root = descriptor(store, encode(manifest), manifest["mediaType"])
    (layout / "oci-layout").write_bytes(LAYOUT)
    (layout / "index.json").write_bytes(encode({"schemaVersion": 2, "manifests": [root]}))
    out = work / "output"
    subprocess.run(["soci", "convert", "--standalone", "--format", "oci-dir", layout, out],
                   stdout=sys.stderr, env=os.environ | {"TMPDIR": str(work)}, check=True)
    generated = out / "blobs/sha256"
    top = json.loads((out / "index.json").read_bytes())["manifests"][0]
    entries = json.loads((generated / top["digest"][7:]).read_bytes())["manifests"]
    artifact = next(item for item in entries if "artifactType" in item)
    index = json.loads((generated / artifact["digest"][7:]).read_bytes())
    ztoc, = index["layers"]
    if ztoc["annotations"]["com.amazon.soci.image-layer-digest"] != layer["digest"]:
        raise ValueError("SOCI indexed a different layer")
    filename = ztoc["digest"][7:]
    shutil.move(generated / filename, blobs / filename)
    return ztoc


def publish(source: bytes, cache: Path, remote: str) -> str:
    key = digest(source)[7:]
    release = f"{remote}/images/{key}"
    previous = read_remote(release + "/index.json")
    if previous:
        return previous["manifests"][-1]["digest"]
    image = json.loads(source)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        metadata = root / "metadata"
        metadata.mkdir()
        cfg = fetch(image["config"]["digest"], cache, root)
        shutil.copyfile(cfg, metadata / cfg.name)
        diff_ids = json.loads(cfg.read_bytes())["rootfs"]["diff_ids"]
        layers = []
        indexes = []
        for number, (item, diff_id) in enumerate(zip(image["layers"], diff_ids, strict=True), 1):
            ref = item["digest"]
            print(f"Layer {number}/{len(diff_ids)} {ref}", file=sys.stderr, flush=True)
            location = f"{remote}/layers/{ref[7:]}.json"
            record = read_remote(location)
            if record is None:
                with TemporaryDirectory(dir=root) as scratch:
                    work = Path(scratch)
                    blobs = work / "publish"
                    blobs.mkdir()
                    original = fetch(ref, cache, work)
                    layer = convert(original, item["mediaType"], diff_id, work, blobs)
                    record = {"diffID": diff_id, "layer": layer}
                    if layer["size"] >= 10 * 1024**2:
                        record["ztoc"] = index_layer(layer, diff_id, work, blobs)
                    upload(blobs, remote + "/blobs/sha256")
                    receipt = work / "layer.json"
                    receipt.write_bytes(encode(record))
                    upload(receipt, location)
            if record["diffID"] != diff_id:
                raise ValueError(f"Published layer differs from {diff_id}")
            layers.append(record["layer"])
            if "ztoc" in record:
                indexes.append({field: record["ztoc"][field] for field in
                                ("mediaType", "digest", "size", "annotations")})
        if not indexes:
            raise ValueError("No seekable layers in this release")
        media = OCI + "manifest.v1+json"
        artifact = "application/vnd.amazon.soci.index.v2+json"
        index = {"schemaVersion": 2, "mediaType": media,
                 "config": descriptor(metadata, b"{}", artifact), "layers": indexes,
                 "annotations": {"com.amazon.soci.build-tool-identifier": "AWS SOCI CLI v0.2"}}
        soci = descriptor(metadata, json.dumps(index, separators=(",", ":")).encode(), media)
        image["layers"] = layers
        image.setdefault("annotations", {})[INDEX] = soci["digest"]
        main = descriptor(metadata, encode(image), media)
        main.update(platform=PLATFORM, annotations=image["annotations"])
        soci.update(platform=PLATFORM, artifactType=artifact, annotations={IMAGE: main["digest"]})
        combined = {"schemaVersion": 2, "mediaType": OCI + "index.v1+json", "manifests": [main, soci]}
        top = descriptor(metadata, encode(combined), combined["mediaType"])
        upload(metadata, remote + "/blobs/sha256")
        top["annotations"] = {"org.opencontainers.image.ref.name": "image"}
        catalog = {"schemaVersion": 2, "manifests": [main, soci, top]}
        (root / "oci-layout").write_bytes(LAYOUT)
        (root / "index.json").write_bytes(encode(catalog))
        upload(root / "oci-layout", release + "/oci-layout")
        upload(root / "index.json", release + "/index.json")
        return top["digest"]


def resolve() -> bytes:
    command = ["skopeo", "inspect", "--raw"]
    index = json.loads(subprocess.check_output([*command, f"docker://{REPO}:develop"]))
    ref, = [entry["digest"] for entry in index["manifests"] if entry["platform"] == PLATFORM]
    source = subprocess.check_output([*command, f"docker://{REPO}@{ref}"])
    if digest(source) != ref:
        raise ValueError("Source manifest digest mismatch")
    return source


def verify_indexes(blobs: Path, ref: str) -> None:
    manifest = (blobs / ref[7:]).read_bytes()
    if digest(manifest) != ref:
        raise ValueError(f"Incorrect SOCI manifest digest for {ref}")
    for entry in json.loads(manifest)["layers"]:
        expected = entry["digest"]
        if file_digest(blobs / expected[7:]) != expected:
            raise ValueError(f"Incorrect seek index digest for {expected}")


def prepare(active: str) -> None:
    home = Path.home()
    state = home / ".local/state/sage-cloud"
    tree = home / ".local/share/docker/volumes/sage-tree/_data"
    git = ["git", "-C", str(tree)]
    if subprocess.check_output([*git, "branch", "--show-current"]).strip() != b"develop":
        sys.exit("Sage needs the canonical develop checkout")
    subprocess.run([*git, "fetch", "origin", "develop"], check=True)
    head = subprocess.check_output([*git, "rev-parse", "origin/develop"], text=True).strip()
    subprocess.run([*git, "merge-base", "--is-ancestor", "HEAD", head], check=True)
    manifest = resolve()
    identity = digest(manifest)[7:]
    staged = home / ".cache/sage-cloud-publish" / identity / "source/blobs/sha256"
    config = json.loads(manifest)["config"]["digest"]
    with TemporaryDirectory() as scratch:
        data = json.loads(fetch(config, staged, Path(scratch)).read_bytes())
    revision = data["config"]["Labels"]["org.opencontainers.image.revision"]
    workflow = subprocess.check_output([*git, "show", f"{head}:{WORKFLOW}"], text=True)
    inputs = subprocess.check_output(["yq", ".on.push.paths[]", "-"], input=workflow, text=True)
    pathspecs = [f":(glob){path}" for path in inputs.splitlines()]
    if subprocess.check_output([*git, "diff", "--name-only", revision, head, "--", *pathspecs]):
        sys.exit(f"Published image {revision} lacks current develop inputs at {head}")
    cloud = state / "cloud"
    if not cloud.is_mount():
        sys.exit("Start sage-cloud-mount.service before updating Sage")
    release = publish(manifest, staged, REMOTE)
    name = f"sage/{identity}"
    local = state / "registry" / name
    if not (local / "index.json").exists():
        local.mkdir(parents=True, exist_ok=True)
        if not (local / "blobs").is_symlink():
            (local / "blobs").symlink_to(cloud / "blobs")
        subprocess.run(["rclone", "copy", f"{REMOTE}/images/{identity}", local, "--checksum"], check=True)
    if (local / "blobs").resolve() != cloud / "blobs":
        sys.exit("Registry storage does not point to the Dropbox mount")
    combined = local / "blobs/sha256" / release[7:]
    for _ in range(35):
        if combined.is_file():
            break
        time.sleep(1)
    if file_digest(combined) != release:
        sys.exit("The mounted release digest does not match the published index")
    address = "127.0.0.1:15002"
    url = f"http://{address}/v2/{name}/manifests/{release}"
    probe = ["curl", "-fs", "-H", "Accept: " + OCI + "index.v1+json", url]
    if subprocess.run(probe, stdout=subprocess.DEVNULL).returncode:
        subprocess.run(["systemctl", "--user", "restart", "sage-cloud-registry.service"], check=True)
    response = subprocess.check_output([*probe, "--retry-connrefused", "--retry", "5"])
    if digest(response) != release:
        sys.exit("Zot served an unexpected Sage release")
    image = f"{address}/{name}@{release}"
    if image != active:
        verify_indexes(local / "blobs/sha256", json.loads(response)["manifests"][1]["digest"])
    print(image, head)


if __name__ == "__main__":
    prepare(sys.argv[1])
