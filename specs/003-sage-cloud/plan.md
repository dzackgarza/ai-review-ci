# Publish and run the shared Sage image

Use the ordinary GHCR pull when the complete image fits alongside active projects and builds. Compare the deployed system below only if image storage prevents that. Count retained snapshots and caches when deciding whether it saves enough space.

## Deployed publication on bahamut

The installed updater resolves the platform manifest with Skopeo. Python 3.14 supplies gzip, Zstandard, HTTP and hashing. Fetch layers by digest and reuse verified staged source blobs where present. The source of truth is the original config's ordered DiffIDs. Stream each tar through deterministic gzip and check both streams. Use the installed SOCI v0.16.1 converter on a single-layer OCI layout at a time. Collect its native zTOC descriptors in image order and use the [v2 manifest and annotation rules](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/soci/soci_convert.go) and the [OCI layout](https://github.com/opencontainers/image-spec/blob/v1.1.0/image-layout.md) for publication. Keep small layers locally readable under the SOCI threshold.

Size temporary storage from the selected manifest's largest layer. Per-layer conversion avoids staging the complete image. Close each layer after upload and compare Dropbox hashes. Use rclone immutable transfers to the existing shared blob directory. Save reusable layer descriptors by source identity only after verification. Publish the native Zot repository index last. Reuse it from rack and bahamut. An interrupted upload leaves no active release pointing at incomplete data.

## Runtime

Keep the existing launchers and immutable release. Bind selected Dropbox project folders at `/repos/NAME`. For Sage, bind editable sources and Git data under `/sage` and use the release's matching compiled products. Point host tools at the same files. Verify the work is recoverable before retiring a former copy.

Keep generated output such as `.lake/build` and Cargo's `target` local. Use the build tools to clean obsolete output. Preserve edited dependencies, Julia data and research results.

## Acceptance and delivery

Use the installed launchers to run the same research work on both hosts. Check release identity and shared edits. Compare the disk space occupied by the runtime, projects and builds before and after cleanup on each host.

For FR4 compare the current fork revision with the image source and build inputs. Reject stale products. Keep host links stable across activation. Verify failed activation preserves the prior command and revision.
