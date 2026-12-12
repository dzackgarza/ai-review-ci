# Publish and run the shared Sage image

## Publication

Keep the existing host command and replace its eager Docker pull. Python 3.14 supplies gzip, Zstandard, HTTP and hashing. Skopeo resolves the platform manifest. Fetch layers by digest and reuse verified staged source blobs where present. The source of truth is the original config's ordered DiffIDs. Stream each tar through deterministic gzip and check both streams. Use the installed SOCI v0.16.1 converter on a single-layer OCI layout at a time. Collect its native zTOC descriptors in image order and use the [v2 manifest and annotation rules](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/soci/soci_convert.go) and the [OCI layout](https://github.com/opencontainers/image-spec/blob/v1.1.0/image-layout.md) for publication. Keep small layers locally readable under the SOCI threshold.

The production source has 15,352,175,541 compressed layer bytes. Standalone SOCI duplicates its input twice. Per-layer conversion avoids that peak. The largest source layer has 3,286,453,951 bytes. Stage each layer in temporary storage, close it after upload and compare Dropbox hashes. Use rclone immutable transfers to the existing shared blob directory. Save reusable layer descriptors by source identity only after verification. Publish the native Zot repository index last. Reuse it from rack and bahamut. An interrupted upload leaves no active release pointing at incomplete data.

## Runtime

Keep the read-only rclone mount, the loopback Zot instance and system SOCI. Install only verified metadata locally and reference the mounted blobs. Select by index digest. Keep the existing executable names and argument dispatch in scripts/sage-docker. Start the candidate separately from the current Sage runtime. Use host-owned bind mounts and the original volume paths. Keep image build products visible and the checkout editable. Protect dirty or divergent checkouts. Validate the candidate before switching the selected runtime and retiring its predecessor. Scope removal to the previous Sage release. Preserve Julia data, environment forwarding, process cancellation and port 8888.

## Acceptance and delivery

Use the existing focused test-file recipe on a small real compressed OCI fixture for publication. Exercise the host update on bahamut at the delivery boundary. The production transfer is an explicit deployment, separate from test discovery. Compare source and release identities and transfer sizes on rack and bahamut. Inspect actual remote snapshot events and physical allocation. Check the installed commands, checkout ownership and unrelated services against both independent tests in spec.md. A failed activation preserves the former runtime. Record live evidence privately in the workflow run.

A single shared release replaces per-host layer units. The registry owns distribution and SOCI owns seeking. No Docker storage driver change, writable Dropbox filesystem, separate update daemon or mutable release database is needed.

For FR4 retain the single attached Sage develop checkout. Compare the current fork revision and the image's source and build trees. Reject stale products. Validate candidate startup using its exact image source before changing the shared checkout. Protect the active container and keep the host link fixed. Activate only a clean fast-forward and matching editable mounts. Verify failure after setup leaves the selected command and revision unchanged.
