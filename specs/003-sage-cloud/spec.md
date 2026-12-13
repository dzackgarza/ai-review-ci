# Shared research container and Dropbox workspace

The cross-machine architecture and acceptance criteria live in `~/coordinator/specs/004-shared-storage/spec.md`. This feature owns image publication, launchers and the container’s access to writable projects.

FR1–FR4 describe the deployed image path on bahamut. Their conversion, Dropbox and loopback registry requirements apply only to that path. The target is a single indexed release on GHCR. The [direct GHCR trial](plan.md#direct-ghcr-trial) must preserve release identity, integrity, remote loading and failed update recovery. FR5–FR6 apply to either image source.

## P1. Publish once for both machines

A researcher invokes `sage-docker-update` on a configured laptop or rack host. The command resolves the Linux amd64 manifest of `ghcr.io/dzackgarza/sage:develop` once. It reports publication progress and the selected immutable release digest. No manual layer selection or separate upload command is required.

- FR1. Use that source manifest digest as the shared release key. On a miss, process one layer at a time. Verify each compressed source digest and each uncompressed tar SHA-256 against the corresponding ordered DiffID in the original config. Recompress Zstandard as gzip without modifying tar bytes. Check each emitted gzip stream against the same DiffID. Preserve the exact config blob and layer order, including repeated layers.
- FR2. Package the derivative and its seek indexes together as SOCI v2. Store immutable content by digest in Dropbox under `Cloud Archive/sage-oci-registry`. Publish release metadata only after verifying all referenced objects. Reuse existing content across updates. Keep temporary storage proportional to the largest layer. Release staging space after use.
- FR3. A second host resolving that manifest must get the same derivative digest without downloading a full image. A failed transfer or identity mismatch must fail the command visibly before promotion. Do not modify GHCR.

Independent test. Publish the current production Sage manifest on bahamut, verify config, all ordered DiffIDs and the packaged indexes, then resolve the release again through the read-only registry. Independently resolve the shared release from Dropbox on rack. Compare both hosts' source and derivative digests and bytes transferred. Rack must obtain the same identities using metadata alone.

## P1. Run research commands

The operator configures system containerd, SOCI with background fetch disabled, namespace-scoped nerdctl invocation, the read-only Dropbox mount and a loopback Zot registry once per machine. This assignment deploys on bahamut. The same launcher and publication must be usable on rack without a host-specific layer list.

- FR4. Pull the immutable derivative in the Sage namespace using remote snapshots. Validate the candidate with Sage before replacing the active runtime. Incomplete publication, checkout conflicts or failed startup must leave the previous runtime usable. Repeating the update retains the active snapshot. After promotion remove only the superseded Sage container and its old image reference to release unused snapshots. Preserve unrelated Docker services.
- FR5. Migrate the writable Sage and research trees and Julia package data into the container workspace. Preserve history, branches, worktrees, uncommitted edits, untracked files and user data. Host tools and container tools must see the same files. Run commands with the host UID and GID and a writable home. Preserve arguments, standard streams, terminal selection, cancellation, exit status, environment forwarding, working directory and Jupyter loopback access on port 8888.
- FR6. Use standard Dropbox desktop selective sync for writable projects. Each selected checkout occupies its full local size and Dropbox propagates changes automatically. Preserve pending writes, edits and results. Limit disposable [local build output](plan.md#runtime) separately. Measure selected folders, containerd, SOCI, registry caches, writable layers, build outputs and former volumes together. Verify active reads and saves remain local during throttling.

Independent test. Run Sage, Pandoc, Lean, Julia and Jupyter through the installed launchers. Check every [host computation](../../SAGE-CONTAINER.md#verified-computations), including GAP, Singular, Macaulay2, Oscar/Hecke, the Sage Julia bridge and the Lake import of Mathlib. Check host file ownership and checkout identity. Exercise failed and successful replacement and repeated update. Inspect old image references, active mounts and database service continuity.

## Design basis

### Current deployment

FR2 and FR3 place the indexed copy in Dropbox and leave GHCR unchanged. SOCI provides on-demand loading. Dropbox supplies storage for a second copy of the release.

A writable registry on a Dropbox S3 gateway failed on concurrent writes. Per-layer mounts require manual maintenance on each release. Immutable blobs behind a local read-only registry share the same data between machines. [SOCI v0.16.1](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/soci/soci_index.go) skips Zstandard layers. Its [v2 format](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/docs/soci-index-manifest-v2.md) links the seek index to the derivative. [Image removal](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/docs/debug.md) releases the associated snapshots.

### Target image delivery

The Dockerfile describes how to reproduce the software. GHCR already distributes the built image. Publishing compatible gzip layers and the SOCI v2 index together in GHCR would let each host fetch the required ranges without a second publication, rclone mount or local Zot registry. The Zstandard limitation explains the conversion step, independent of where the result is stored.

The parent plan in `~/coordinator/specs/004-shared-storage/plan.md`, section “Immutable releases”, uses an ordinary GHCR pull as the baseline. FR1–FR4 describe the existing SOCI design. Its successful operation alone cannot justify wider deployment. No measured benefit currently justifies the second registry copy.

Before extending SOCI, apply parent task T002. Estimate and then verify the net GiB saved on each host after normal work, updates and restarts, including all caches and staging. Require a substantial, sustained saving that closes the measured disk shortfall for builds and release updates. Account for index production, snapshotter maintenance, mount recovery and cold read delays. Verify index retention and remote reads separately for direct GHCR delivery. Neither distribution method synchronizes writable projects.

## Host behavior

The host interface preserves paths and access to the container workspace.

Keep host access through `~/gitclones/sage` and the research links. Preserve the original paths and relative working directories inside `/sage`, `/repos` and `/julia`. Use the release's global Julia environments. Refuse collisions with real directories. Mount the host home and /tmp at their original paths.

Keep the existing ~/research, ~/sage-julia-bridge and ~/sage-mypy-plugin links to their research checkouts. Trash only stale links into missing managed checkouts. Recreate the container if its mount, environment or port options change even when the digest is unchanged.

Keep one canonical, attached develop checkout in the container. Fetch the fork's develop. Verify the image revision and current develop have identical Sage source, build inputs and Docker recipes. Permit differences confined to unrelated CI and project guidance. Reject stale products and unresolved divergence. Preserve local history.

Expose the shared writable projects under /sage and /repos. The image supplies matching compiled products. Before activation verify that the migrated work matches the original, including ignored user data. Preserve the original until recovery from Dropbox is proven. On failure restore the previous runtime and revision.

Independent test. Edit through the host and the container. Confirm each sees the same files. Select the project on a second machine and verify its full state. Verify later edits propagate automatically. Exercise real applications after reboot and during a Dropbox delay. Confirm one replica per selected host, no redundant checkouts and no replication of disposable build output.

Pass PYTHONPATH, MYPYPATH, TMPDIR, SAGE_STARTUP_FILE, SAGE_CATEGORIES_GAP_PACKAGE_DIR, RESEARCH_EXPERIMENTS, RESEARCH_ARCHIVES and RESEARCH_SOURCE to Sage, Python, Jupyter and CAS commands. Document tools inherit exported variables except PATH, HOME, JULIA_DEPOT_PATH, PYTHONNOUSERSITE, PWD, OLDPWD, SHLVL, _, HOSTNAME, USER, LOGNAME, SHELL, DOCKER_HOST, LANG, LANGUAGE and LC_*.

Use the host .jupyter configuration. Append --ip=0.0.0.0 --port=8888 --no-browser --allow-root for lab, server and notebook inside the container with only loopback publication. Run each command in its own process group and terminate that group on cancellation or exit.
