# Publish and run the shared Sage image

## Deployed publication on bahamut

The installed updater resolves the platform manifest with Skopeo. Python 3.14 supplies gzip, Zstandard, HTTP and hashing. Fetch layers by digest and reuse verified staged source blobs where present. The source of truth is the original config's ordered DiffIDs. Stream each tar through deterministic gzip and check both streams. Use the installed SOCI v0.16.1 converter on a single-layer OCI layout at a time. Collect its native zTOC descriptors in image order and use the [v2 manifest and annotation rules](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/soci/soci_convert.go) and the [OCI layout](https://github.com/opencontainers/image-spec/blob/v1.1.0/image-layout.md) for publication. Keep small layers locally readable under the SOCI threshold.

Size temporary storage from the selected manifest's largest layer. Per-layer conversion avoids staging the complete image. Close each layer after upload and compare Dropbox hashes. Use rclone immutable transfers to the existing shared blob directory. Save reusable layer descriptors by source identity only after verification. Publish the native Zot repository index last. Reuse it from rack and bahamut. An interrupted upload leaves no active release pointing at incomplete data.

## Direct GHCR trial

The estimate in `~/coordinator/specs/004-shared-storage/research.md` supports lazy loading for this release. Parent T002 compares the cost of an ordinary pull, a smaller build and SOCI. Compare the two registries with identical indexed content to isolate the cost of the Dropbox relay.

Use the Sage fork's image build to emit compatible gzip layers and the native SOCI v2 index. Publish under a separate trial reference on GHCR. Verify the intended platform, source revision, config, ordered DiffIDs and index after publication. Resolve the same digest on both hosts and exercise remote snapshots directly from GHCR with background fetch disabled. Leave the active release intact. Compare cold and warm reads, restoration, upgrades and peak and retained space. Parent T002 verifies direct delivery. Production replacement and retirement belong to the combined T009 cutover.

## Runtime

Keep the existing launcher names and select the immutable release by digest. The installed launcher binds local Docker volume directories. Leave those bindings intact during the image trial. At cutover use standard Dropbox selective sync and bind the real directories under `~/Dropbox/repos/NAME` at `/repos/NAME`. For Sage bind editable directories and `.git` under `/sage` while keeping the release's `.venv` and `builddir`. Link the ordinary host paths into the same selected folders. Reject missing sources. Preserve Julia data, environment forwarding, process cancellation and port 8888. Verify peer recovery before retiring old storage.

Use `~/.cache/sage-build/<release>/<project>/<worktree>/` on each host for reproducible build scratch. Redirect generated subdirectories such as `.lake/build` and Cargo's `target` there inside the container. Preserve edited dependencies and research results in Dropbox. Apply the quota and retirement checks in coordinator T005. CI owns compiler and BuildKit caches. The shared image supplies the prebuilt environment.

## Acceptance and delivery

Use the existing focused test-file recipe on a small real compressed OCI fixture for publication. Exercise the host update on bahamut at the delivery boundary. The production transfer is an explicit deployment, separate from test discovery. Compare source and release identities and transfer sizes on rack and bahamut. Inspect actual remote snapshot events and physical allocation. Check the installed commands, checkout ownership and unrelated services against both independent tests in spec.md. A failed activation preserves the former runtime. Record live evidence privately in the workflow run.

Dropbox synchronization runs independently of image publication. Verify handoff of staged, unstaged and untracked work in both directions without rebuilding or issuing synchronization commands. Test the application with delayed storage and a cold cache.

For FR4 compare the current fork revision with the image source and build inputs. Reject stale products. Keep host links stable across activation. Verify failed activation preserves the prior command and revision.
