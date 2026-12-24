# Research container

## Task and completion conditions

Use one research environment across projects, hosts and CI. The image supplies
compiled software and dependencies. Host editors, Git and the container share
writable project directories. The [current mounts](#set-up-another-host) keep
edits on the host. Cross-machine handoff and the direct GHCR trial have
[separate acceptance checks](specs/003-sage-cloud/tasks.md#cross-machine-acceptance).

| Requirement | Acceptance |
| --- | --- |
| Sage fork | Editable `/sage` checkout, compiled with its Meson build, running through its own Python environment |
| CAS tools | Working Julia, Oscar/Hecke, GAP, Macaulay2 and Singular, including the Sage Julia bridge |
| Research repositories | The image's `docker/research-repositories.txt` covers the relevant research sources; installed packages load from these checkouts |
| Host development | Ordinary host paths reach container source; edits are visible to the runtime; Git can commit and publish from those paths |
| Data preservation | Existing local branches, worktrees and files remain accessible after relocation |
| Shared builds | Consumers reuse the published image; Sage builds run in CI with reusable compiler/image caches |
| Local checks | Cheap configuration and launch checks run before a long CI build |
| Host operation | System containerd runs Sage with the SOCI snapshotter. The host commands run as the invoking user. |

## Use the image

The shared Linux amd64 image is `ghcr.io/dzackgarza/sage:develop`. It includes
Lean/Lake/elan, Sage with mypy and pytest, GAP, Julia with Oscar/Hecke,
Macaulay2, Singular, Normaliz, polymake, and CoxIter.

On a [configured workstation](#set-up-another-host), select the shared Dropbox release and run Sage.

```bash
sage-docker-update
sage -c 'assert matrix(QQ, [[2, 1], [1, 2]]).det() == 3'
```

Inside the image, Sage's Python is `/sage/.venv/bin/python`, the Sage source
is `/sage`, and the research checkouts are under `/repos`.

For CI, use the image as the job container; pin an immutable digest for
reproducible runs. See the working
[GitHub Actions consumer](https://github.com/dzackgarza/sage/blob/develop/.github/workflows/research-image-consumer.yml).

## Workstation use

Run `sage-docker-update` to select the current Linux amd64 release. The command checks the fork's develop branch against the image revision. The image inputs are the push paths of the fork's [image workflow](https://github.com/dzackgarza/sage/blob/develop/.github/workflows/research-environment-image.yml) at the fetched head. A build that lacks a change to one of them cannot replace the running environment. After a successful update, run `sage`, `sage-docker-python`, `jupyter`, `lean`, `julia`, `pandoc` and the other [host commands](scripts/sage-docker) as usual.

The [publisher](scripts/sage-cloud.py) keys each Dropbox release by the source manifest digest. On first use it verifies the tar data against the original ordered DiffIDs, recompresses one layer at a time, and uses the SOCI converter to index large layers. The gzip image keeps the original config. Zot serves the image and the accompanying SOCI v2 index through the loopback registry. An unchanged release needs only metadata to identify it. Keep the read-only mount and registry running while the image is in use.

## Set up another host

The launcher currently binds these paths relative to `~/.local/share/docker/volumes`. A bind mount hides the image contents at its target. Publishing an image to Dropbox leaves changes to those paths on the host. Before retiring any checkout, verify that another machine can recover its branches, linked worktrees, ignored data and edits from Dropbox. See the [workspace requirements](specs/003-sage-cloud/spec.md#p1-run-research-commands).

| Host directory | Container view |
| --- | --- |
| `sage-tree/_data` | Editable source directories under `/sage`. The image supplies `.venv`, `builddir` and the build records. |
| `sage-repos/_data` | `/repos` |
| `sage-julia/_data` | Writable depot `/julia`, ahead of `/opt/julia-depot` |

The host owner installs containerd, nerdctl, CNI plugins, Tini at `/usr/bin/docker-init`, SOCI, Zot, Skopeo, uv, yq, rclone, curl, Git and trash-cli. uv runs the publisher on the Python 3.14 that its script metadata declares. Register the [SOCI proxy](https://github.com/awslabs/soci-snapshotter/blob/v0.16.1/docs/getting-started.md) with system containerd. Enable remote snapshot annotations. Keep the other containers on their existing storage drivers.

Set these values in `/etc/soci-snapshotter-grpc/config.toml`. Put the mount timeout before the first table. Resolving a cold layer during restart can exceed the default 30 seconds.

```toml
mount_timeout_sec = 300

[background_fetch]
disable = true
```

After a reboot, check `journalctl -b -u soci-snapshotter` for successful startup. The service can appear active while it restores mounts. Measure `/var/lib/soci-snapshotter-grpc/soci/spancache` separately from the registry cache. The registry's size limit applies only to rclone.

The launcher uses `sudo -n /usr/bin/nerdctl --namespace sage --snapshotter soci --insecure-registry`. The operator must authorize this invocation. Access to rootful containers grants host root privileges even with the namespace fixed. The registry listens only on loopback.

Use OverlayFS with metadata-only copy enabled (`/sys/module/overlay/parameters/metacopy` reads `Y` on bahamut). The updater grants read access to Mathlib build files inside the candidate container. Metadata-only copy keeps this permission change from duplicating the compiled library. The container user's Git configuration trusts the image's Mathlib checkout and its dependency directories.

Configure rclone's `dropbox:` remote. Use the following user services under `~/.config/systemd/user`. Create `~/.local/state/sage-cloud/{cloud,cache,registry,bin}` and place the Zot executable in its bin directory.

`sage-cloud-mount.service`

```ini
[Unit]
Description=Read-only shared Sage OCI blobs
Wants=network-online.target
After=network-online.target

[Service]
Type=notify
ExecStartPre=-/usr/bin/fusermount3 -uz %h/.local/state/sage-cloud/cloud
ExecStart=/usr/bin/rclone mount "dropbox:Cloud Archive/sage-oci-registry" %h/.local/state/sage-cloud/cloud --read-only --vfs-cache-mode full --cache-dir %h/.local/state/sage-cloud/cache --vfs-cache-max-size 4G --vfs-cache-min-free-space 2G --vfs-cache-max-age 8760h --vfs-cache-poll-interval 10s --dir-cache-time 8760h --poll-interval 30s --buffer-size 4M --vfs-read-ahead 0
ExecStop=/usr/bin/fusermount3 -uz %h/.local/state/sage-cloud/cloud
Restart=on-failure

[Install]
WantedBy=default.target
```

`sage-cloud-registry.service`

```ini
[Unit]
Description=Local read-only Sage registry
Requires=sage-cloud-mount.service
After=sage-cloud-mount.service
PartOf=sage-cloud-mount.service

[Service]
ExecStartPre=/usr/bin/mountpoint -q %h/.local/state/sage-cloud/cloud
ExecStart=%h/.local/state/sage-cloud/bin/zot serve %h/.local/state/sage-cloud/zot.json
Restart=on-failure

[Install]
WantedBy=default.target
```

The registry's blobs never change, and Dropbox answers a burst of requests with a pause of 300 seconds for the whole mount. The cache therefore keeps bytes and directory listings until space is needed. rclone polls Dropbox every 30 seconds and drops the listings that changed.

Write the Zot configuration and enable the services.

```bash
state="$HOME/.local/state/sage-cloud"
jq -n --arg root "$state/registry" '{
  storage: {rootDirectory:$root, gc:false, dedupe:false},
  http: {address:"127.0.0.1", port:"15002",
         accessControl:{repositories:{"**":{anonymousPolicy:["read"]}}}},
  log:{level:"info"}
}' > "$state/zot.json"
systemctl --user daemon-reload
systemctl --user enable --now sage-cloud-mount.service sage-cloud-registry.service
scripts/sage-docker --install-launchers
sage-docker-update
```

The rclone cache has a size target. Open files can exceed it. SOCI also retains fetched spans until unused snapshots are reclaimed. An update removes the previous Sage image only after the replacement starts. A failed candidate leaves the previous environment available.

## Launcher behaviour

Edit project files directly in the writable checkout. Saving an edit does not rebuild the image. Run `sage-docker-update` to check the published image and fast-forward Sage to the fork’s default branch, `develop`. Git keeps unrelated working changes and stops if the update would overwrite local files, including ignored files. The release check compares committed source and build inputs to the published revision.

The container uses the release's Julia environments, Sage Julia bridge manifest and Lake project settings. The updater keeps these files and Lake dependencies under `~/.local/state/sage-cloud/environments` by release digest. Mathlib stays in the image. The container mounts these settings over the host versions. Edits to the host toolchain, Lake files and manifests remain on disk and do not change the running environment.

The host links in `~/gitclones` point to the writable checkouts. A conflicting real directory stops the update. Commands use the corresponding physical path inside `/sage`, `/repos` or `/julia`. The host home and `/tmp` retain their paths. The container uses a private writable home under `~/.local/state/sage-cloud`. The update links `.pandoc` of that home to `~/.pandoc` of the host, so Pandoc and its Lua filters read the data directory of the caller. Host files retain the invoking UID and GID.

Document tools receive exported variables except the container's home, user, locale and shell settings. Their `PATH` is the entries of the caller's `PATH` that the container's path does not hold, then the container's path, so a tool that the caller puts first on `PATH` in the host home or `/tmp` is the one that a filter runs. A launcher link that is called inside the container runs the tool of that name from the rest of `PATH`. The launcher itself needs only `sudo` and the tool directories `/usr/local/bin`, `/usr/bin` and `/bin`. The launcher lists the variables for Sage and CAS tools in `forwarded`. Jupyter reads the host's `.jupyter` configuration. Its server listens on port 8888 inside the container and the host exposes it at `127.0.0.1:8888`. The launcher terminates the command's process group on cancellation.

## Verified computations

| Consumer | Expected result verified on the host |
| --- | --- |
| Sage | Determinant of `[[2,1],[1,2]]` is `3` |
| GAP through Sage | `Size(SymmetricGroup(3))` is `6` |
| Singular and Macaulay2 through Sage | `1+1` is `2` |
| Oscar/Hecke | The number field defined by `x^2-2` has degree `2`; its generator squares to `2` |
| Sage Julia bridge | `1 // 2` converts to Sage's exact rational; Oscar's `ZZ(2)^10` converts to `1024` |
| Research session preamble | `ZZ(2)**10` is `1024` |
| Lean and Lake | Both select the toolchain recorded in the image's `/opt/lean-image.json`. From `~/gitclones/lean-cas-dsl`, `lake env lean` imports the shared Mathlib. |

## Release verification

Use `git -C ~/gitclones/sage rev-parse HEAD` for the source and the active release printed by `sage-docker-update` for the derivative. Check the service journal for remote snapshots and run the installed commands. The image workflow's build check covers the image before host mounts and launcher configuration.
