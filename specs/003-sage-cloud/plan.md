# Publish and run the shared Sage image

## Publication

Keep the existing host command and replace its eager Docker pull. Python 3.14 supplies gzip, Zstandard, HTTP and hashing. Skopeo resolves the platform manifest. Fetch layers by digest and reuse verified staged source blobs where present. The source of truth is the original config's ordered DiffIDs. Stream each tar through deterministic gzip and check both streams. Use the installed SOCI v0.16.1 converter on a single-layer OCI layout at a time. Collect its native zTOC descriptors in image order and use the [v2 manifest and annotation rules](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/soci/soci_convert.go) and the [OCI layout](https://github.com/opencontainers/image-spec/blob/v1.1.0/image-layout.md) for publication. Keep small layers locally readable under the SOCI threshold.

The production source has 15,352,175,541 compressed layer bytes. Standalone SOCI duplicates its input twice. Per-layer conversion avoids that peak. The largest source layer has 3,286,453,951 bytes. Stage each layer in temporary storage, close it after upload and compare Dropbox hashes. Use rclone immutable transfers to the existing shared blob directory. Save reusable layer descriptors by source identity only after verification. Publish the native Zot repository index last. Reuse it from rack and bahamut. An interrupted upload leaves no active release pointing at incomplete data.

## Runtime

Keep the loopback registry and the existing launcher names. Select the immutable release by digest. Use container-owned writable workspace data. Preserve Julia data, environment forwarding, process cancellation and port 8888. Verify that changes reach Dropbox and can be recovered before retiring the old storage.

## Acceptance and delivery

Use the existing focused test-file recipe on a small real compressed OCI fixture for publication. Exercise the host update on bahamut at the delivery boundary. The production transfer is an explicit deployment, separate from test discovery. Compare source and release identities and transfer sizes on rack and bahamut. Inspect actual remote snapshot events and physical allocation. Check the installed commands, checkout ownership and unrelated services against both independent tests in spec.md. A failed activation preserves the former runtime. Record live evidence privately in the workflow run.

The registry distributes immutable image layers. Writable data needs separate publication and recovery. File access through the former rack overlay could stall applications on remote reads. Test the application with delayed storage and a cold cache.

For FR4 compare the current fork revision with the image source and build inputs. Reject stale products. Keep host links stable across activation. Verify failed activation preserves the prior command and revision.
