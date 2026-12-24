# Shared research container and Dropbox workspace

The cross-machine architecture and acceptance criteria live in `~/coordinator/specs/004-shared-storage/spec.md`. This feature owns image publication, launchers and the container’s access to writable projects.

The Sage container provides the complete reproducible research environment. Use the same release across projects and hosts. Start with a standard GHCR pull by digest. Retain on-demand delivery only if the full image takes too much space and the savings remain substantial after normal work, including caches.

## Image delivery

When the complete image fits alongside active projects and builds, pull the same GHCR digest on both hosts. This satisfies image delivery.

The [original publication requirements and test (FR1–FR3)](https://github.com/dzackgarza/ai-review-ci/blob/d58905067c3d59dc6ca9fa644985f53d42bc2f3d/specs/003-sage-cloud/spec.md#p1-publish-once-for-both-machines) document the deployed system on bahamut. They apply only to that on-demand system.

## P1. Run research commands

- FR4. Run the selected immutable release. Validate it with Sage before replacing the active runtime. Preserve the previous runtime on failure and release obsolete snapshots after a successful update. Keep unrelated Docker services intact.
- FR5. Migrate the writable Sage and research trees and Julia package data into the container workspace. Preserve history, branches, worktrees, uncommitted edits, untracked files and user data. Host tools and container tools must see the same files. Run commands with the host UID and GID and a writable home. Preserve arguments, standard streams, terminal selection, cancellation, exit status, environment forwarding, working directory and Jupyter loopback access on port 8888.
- FR6. Use Dropbox desktop selective sync for writable projects. Mount each selected checkout once so host and container share edits and results. Keep disposable builds local.

Independent test. Run Sage, Pandoc, Lean, Julia and Jupyter through the installed launchers. Check every [host computation](../../SAGE-CONTAINER.md#verified-computations), including GAP, Singular, Macaulay2, Oscar/Hecke, the Sage Julia bridge and the Lake import of Mathlib. Check host file ownership and checkout identity. Exercise failed and successful replacement and repeated update. Inspect old image references, active mounts and database service continuity.

## Design basis

### Current deployment

FR2 and FR3 place the indexed copy in Dropbox and leave GHCR unchanged. SOCI provides on-demand loading. Dropbox supplies storage for a second copy of the release.

A writable registry on a Dropbox S3 gateway failed on concurrent writes. Per-layer mounts require manual maintenance on each release. Immutable blobs behind a local read-only registry share the same data between machines. [SOCI v0.16.1](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/soci/soci_index.go) skips Zstandard layers. Its [v2 format](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/docs/soci-index-manifest-v2.md) links the seek index to the derivative. [Image removal](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/docs/debug.md) releases the associated snapshots.

### Disk savings

Reuse installed tools across projects. Reclaim redundant copies and obsolete builds. Compare disk use for the same work with the complete toolchain available. Include retained image caches and copies hidden by mounts.

## Host behavior

The host interface preserves paths and access to the container workspace.

Keep host access through `~/gitclones/sage` and the research links. Preserve the original paths and relative working directories inside `/sage`, `/repos` and `/julia`. Use the release's global Julia environments. Refuse collisions with real directories. Mount the host home and /tmp at their original paths.

Keep the existing ~/research, ~/sage-julia-bridge and ~/sage-mypy-plugin links to their research checkouts. Trash only stale links into missing managed checkouts. Recreate the container if its mount, environment or port options change even when the digest is unchanged.

Keep one canonical, attached develop checkout in the container. Fetch the fork's develop. Verify the image revision and current develop have identical Sage source, build inputs and Docker recipes. These inputs are the push paths of .github/workflows/research-environment-image.yml at the fetched develop head, the list that starts an image build. Permit differences confined to paths outside that list. Reject stale products and unresolved divergence. Preserve local history.

Expose the shared writable projects under /sage and /repos. The image supplies matching compiled products. Before activation verify that the migrated work matches the original, including ignored user data. Preserve the original until recovery from Dropbox is proven. On failure restore the previous runtime and revision.

Independent test. Edit through the host and the container. Confirm each sees the same files. Select the project on a second machine and verify its full state. Verify later edits propagate automatically. Exercise real applications after reboot and during a Dropbox delay. Confirm one replica per selected host, no redundant checkouts and no replication of disposable build output.

Pass PYTHONPATH, MYPYPATH, TMPDIR, SAGE_STARTUP_FILE, SAGE_CATEGORIES_GAP_PACKAGE_DIR, RESEARCH_EXPERIMENTS, RESEARCH_ARCHIVES and RESEARCH_SOURCE to Sage, Python, Jupyter and CAS commands. Document tools inherit exported variables except PATH, HOME, JULIA_DEPOT_PATH, PYTHONNOUSERSITE, PWD, OLDPWD, SHLVL, _, HOSTNAME, USER, LOGNAME, SHELL, DOCKER_HOST, LANG, LANGUAGE and LC_*.

Use the host .jupyter configuration. Append --ip=0.0.0.0 --port=8888 --no-browser --allow-root for lab, server and notebook inside the container with only loopback publication. Run each command in its own process group and terminate that group on cancellation or exit.
