# Shared Sage runtime with Dropbox storage

## P1. Publish once for both machines

A researcher invokes `sage-docker-update` on a configured laptop or rack host. The command resolves the Linux amd64 manifest of `ghcr.io/dzackgarza/sage:develop` once. It reports publication progress and the selected immutable release digest. No manual layer selection or separate upload command is required.

- FR1. Use that source manifest digest as the shared release key. On a miss, process one layer at a time. Verify each compressed source digest and each uncompressed tar SHA-256 against the corresponding ordered DiffID in the original config. Recompress Zstandard as gzip without modifying tar bytes. Check each emitted gzip stream against the same DiffID. Preserve the exact config blob and layer order, including repeated layers.
- FR2. Package the derivative and its seek indexes together as SOCI v2. Store immutable content by digest in Dropbox under `Cloud Archive/sage-oci-registry`. Publish release metadata only after verifying all referenced objects. Reuse existing content across updates. Keep temporary storage proportional to the largest layer. Release staging space after use.
- FR3. A second host resolving that manifest must get the same derivative digest without downloading a full image. A failed transfer or identity mismatch must fail the command visibly before promotion. Do not modify GHCR.

Independent test. Publish the current production Sage manifest on bahamut, verify config, all ordered DiffIDs and the packaged indexes, then resolve the release again through the read-only registry. Independently resolve the shared release from Dropbox on rack. Compare both hosts' source and derivative digests and bytes transferred. Rack must obtain the same identities using metadata alone.

## P1. Run research commands

The operator configures system containerd, SOCI with background fetch disabled, namespace-scoped nerdctl invocation, the read-only Dropbox mount and a loopback Zot registry once per machine. This assignment deploys on bahamut. The same launcher and publication must be usable on rack without a host-specific layer list.

- FR4. Pull the immutable derivative in the Sage namespace using remote snapshots. Validate the candidate with Sage before replacing the active runtime. Incomplete publication, checkout conflicts or failed startup must leave the previous runtime usable. Repeating the update retains the active snapshot. After promotion remove only the superseded Sage container and its old image reference to release unused snapshots. Preserve unrelated Docker services.
- FR5. Retain the writable Sage and research checkouts, host links and Julia depot specified in [the host contract](../../SAGE-CONTAINER.md) at revision 19ecd59. A clean Sage source update may fast-forward to the image revision. Preserve local changes. Use matching image build products without copying the full image to the host. Run commands with the host UID and GID and a writable home. Preserve arguments, standard streams, terminal selection, cancellation, exit status, environment forwarding, working directory and Jupyter loopback access on port 8888.
- FR6. Limit local storage to active data, working checkouts, metadata and demand caches. The rclone VFS size target is 4 GiB by default. Open files can exceed it. Verify remote snapshot use from the SOCI journal and measure physical disk allocation and representative cold and warm command times.

Independent test. Run Sage, Pandoc, Lean, Julia and Jupyter through the installed launchers. Check every [host computation](../../SAGE-CONTAINER.md#verified-computations), including GAP, Singular, Macaulay2, Oscar/Hecke, the Sage Julia bridge and the Lake import of Mathlib. Check host file ownership and checkout identity. Exercise failed and successful replacement and repeated update. Inspect old image references, active mounts and database service continuity.

## Design basis

A direct lazy pull from GHCR omits Dropbox. A writable registry on a Dropbox S3 gateway failed on concurrent writes. Per-layer mounts require manual maintenance on each release. Immutable blobs behind a local read-only registry share the same data between machines. [SOCI v0.16.1](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/soci/soci_index.go) skips Zstandard layers. Its [v2 format](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/docs/soci-index-manifest-v2.md) links the seek index to the derivative. [Image removal](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/docs/debug.md) releases the associated snapshots.

## Host behavior

The following requirements retain the host interfaces of SAGE-CONTAINER.md, revision 19ecd59, sections Host workspace and Launcher behaviour.

Use the launcher's installation home for data under `.local/share/docker/volumes`. Keep `sage-tree/_data` as the Sage checkout, `sage-repos/_data` for research repositories, and `sage-julia/_data` as the first writable Julia depot before `/opt/julia-depot:`. Keep its package data and use the release's global environments. Maintain `~/gitclones/sage` and research links to these checkouts. Refuse collisions with real directories. Translate physical checkout working directories to `/sage` and `/repos`, preserving suffixes. Mount the host home and /tmp at their original paths.

Keep the existing ~/research, ~/sage-julia-bridge and ~/sage-mypy-plugin links to their research checkouts. Trash only stale links into missing managed checkouts. Recreate the container if its mount, environment or port options change even when the digest is unchanged.

Keep one canonical, attached develop checkout at sage-tree/_data and keep ~/gitclones/sage pointing to it. Fetch the fork's develop. Verify the image revision and current develop have identical Sage source, build inputs and Docker recipes. Permit differences confined to unrelated CI and project guidance. A stale image fails visibly. Refuse dirty or unresolved divergent source. Preserve local history.

Use the image's /sage as the base. Bind editable source directories individually under /sage, leaving .venv, builddir and build records image-backed. Before touching the current container, validate the candidate with its exact image source and matching products. Retain the old container when releasing the port. Check startup with the final directory mounts and perform a clean fast-forward as the final promotion operation. The directory mounts expose the updated contents in place. Validate Sage against that same source from the image during preparation, never against older bound files. On startup failure remove the candidate and restart the retained container without changing the host checkout. Verify a failed start after setup leaves the prior command and revision usable.

Pass PYTHONPATH, MYPYPATH, TMPDIR, SAGE_STARTUP_FILE, SAGE_CATEGORIES_GAP_PACKAGE_DIR, RESEARCH_EXPERIMENTS, RESEARCH_ARCHIVES and RESEARCH_SOURCE to Sage, Python, Jupyter and CAS commands. Document tools inherit exported variables except PATH, HOME, JULIA_DEPOT_PATH, PYTHONNOUSERSITE, PWD, OLDPWD, SHLVL, _, HOSTNAME, USER, LOGNAME, SHELL, DOCKER_HOST, LANG, LANGUAGE and LC_*.

Use the host .jupyter configuration. Append --ip=0.0.0.0 --port=8888 --no-browser --allow-root for lab, server and notebook inside the container with only loopback publication. Run each command in its own process group and terminate that group on cancellation or exit.
