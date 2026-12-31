# Research container

## Task and completion conditions

Use one research environment for Sage and the other algebra systems across projects, hosts and CI. The image supplies
compiled software and dependencies. Host editors, Git and the container share
writable project directories. The [current mounts](#set-up-another-host) keep
edits on the host. Cross-machine handoff and the direct GHCR trial have
[separate acceptance checks](specs/003-sage-cloud/tasks.md#cross-machine-acceptance).

Nothing works inside the container. It is an environment that the host uses, so that every system gets the same
compiled tools. Agents, shells, editors, Git, SSH and the workflow run on the host. A host command calls a launcher,
the launcher runs one tool in the container on the mounted project directories, and the result returns to the host.
The container holds no SSH keys and no credentials of the host. Run on the host each step that needs Git or a login.

| Requirement | Acceptance |
| --- | --- |
| Sage fork | Editable `/sage` checkout, compiled with its Meson build, running through its own Python environment |
| CAS tools | Working Julia, Oscar/Hecke, GAP, Macaulay2 and Singular, including the Sage Julia bridge |
| Research repositories | The image's `docker/research-repositories.txt` covers the relevant research sources; installed packages load from these checkouts |
| Host development | Ordinary host paths reach container source; edits are visible to the runtime; Git can commit and publish from those paths |
| Data preservation | Existing local branches, worktrees and files remain accessible after relocation |
| Shared builds | Consumers reuse the published image; Sage builds run in CI with reusable compiler/image caches |
| Local checks | Cheap configuration and launch checks run before a long CI build |
| Host operation | Docker runs Sage from the complete image, pulled from GHCR. The host commands run as the invoking user. |

## Use the image

A job takes the image of what it runs, because every run downloads its image before
the first check starts. The download sizes are in the image's
[Size table](https://github.com/dzackgarza/sage/blob/develop/docker/SAGE-ENVIRONMENT.md#size).

| A job that runs | Image |
| --- | --- |
| Sage, GAP, Julia with Oscar/Hecke, Macaulay2, Singular, Normaliz, polymake or CoxIter | `ghcr.io/dzackgarza/sage:develop` |
| TeX, pandoc and [pandoc-config](https://github.com/dzackgarza/pandoc-config) only | `ghcr.io/dzackgarza/sage:develop-documents`, described in [The documents image](https://github.com/dzackgarza/sage/blob/develop/docker/SAGE-ENVIRONMENT.md#the-documents-image) |
| Lean and Mathlib only | `ghcr.io/dzackgarza/sage:develop-lean`, described under "The Lean image for CI" in the same document |
| None of these | no container |

The Sage image also holds the document tools and Lean, with the same versions, so a
job that needs both takes the Sage image alone. The reusable workflow `_qc.yml` uses
the Sage image for the `sage` profile only.

On a [configured workstation](#set-up-another-host), pull the Sage release and run Sage.
The host's document commands run in that same container, so a workstation needs no
second image.

```bash
sage-docker-update
sage -c 'assert matrix(QQ, [[2, 1], [1, 2]]).det() == 3'
```

Inside the Sage image, Sage's Python is `/sage/.venv/bin/python`, the Sage source
is `/sage`, and the research checkouts are under `/repos`.

For CI, use the image as the job container; pin an immutable digest for
reproducible runs. See the working
[GitHub Actions consumer](https://github.com/dzackgarza/sage/blob/develop/.github/workflows/research-image-consumer.yml).

## Workstation use

Run `sage-docker-update` to select the current Linux amd64 release. The command pulls the image and reads the develop revision it was built from. It refuses an image whose revision is not in the history of develop, and fast-forwards the Sage checkout to that revision, so the source matches the compiled products. After a successful update, run `sage`, `sage-docker-python`, `jupyter`, `lean`, `julia`, `pandoc` and the other [host commands](scripts/sage-docker) as usual.

The [release resolver](scripts/sage-cloud.py) records the digest of `ghcr.io/dzackgarza/sage:develop`. On a Linux amd64 host with the Docker overlay2 image store, install regctl at `~/.local/libexec/sage/regctl` to use the host checkouts. The updater reuses matching base layers, verifies the remaining downloads and filters the repository layer before Docker stores it. The workstation image keeps the files needed to prepare the mounts. Standalone CI jobs use the published image with its checkouts.

The updater checks free space before the import. Compressed layer sizes give an estimate. Docker can use more space while unpacking the layers. The running release stays available until the replacement starts. A host that already uses a mounted image needs regctl for subsequent updates.

## Set up another host

The launcher binds these host directories. A bind mount hides the image contents at its target.

| Host directory | Container view |
| --- | --- |
| `~/Dropbox/repos/sage` | Editable source directories under `/sage`. The image supplies `.venv`, `builddir` and the build records. |
| `~/Dropbox/repos` | `/repos` |
| `~/.local/share/sage-julia` | Writable depot `/julia`, ahead of `/opt/julia-depot` |

The host needs Docker, uv, yq and Git, and free disk space for the complete image (39 GB uncompressed in December 2026). Judge the space after every superseded image store is removed, not beside it. Under rootless Docker the container's root is the invoking user, so the launcher passes no `--user`; under rootful Docker it passes the caller's UID and GID. The container user's Git configuration trusts the image's Mathlib checkout and its dependency directories.

```bash
git clone --branch develop https://github.com/dzackgarza/sage ~/Dropbox/repos/sage
mkdir -p ~/.local/share/sage-julia
scripts/sage-docker --install-launchers
sage-docker-update
```

## Launcher behaviour

Edit project files directly in the writable checkout. Saving an edit does not rebuild the image. Run `sage-docker-update` to check the published image and fast-forward Sage to the fork’s default branch, `develop`. Git keeps unrelated working changes and stops if the update would overwrite local files, including ignored files. The release check compares committed source and build inputs to the published revision.

The container uses the release's Julia environments, Sage Julia bridge manifest and Lake project settings. The updater keeps these files and Lake dependencies under `~/.local/state/sage/environments` by release digest. Mathlib stays in the image. The container mounts these settings over the host versions. Edits to the host toolchain, Lake files and manifests remain on disk and do not change the running environment.

Commands started below `~/Dropbox/repos` or the Julia depot use the corresponding physical path inside `/sage`, `/repos` or `/julia`. The host home and `/tmp` retain their paths. The container uses a private writable home under `~/.local/state/sage`. The update links `.pandoc` of that home to `~/.pandoc` of the host, so Pandoc and its Lua filters read the data directory of the caller. Host files retain the invoking UID and GID.

Document tools receive exported variables except the container's home, user, locale and shell settings. Their `PATH` is the entries of the caller's `PATH` that the container's path does not hold, then the container's path, so a tool that the caller puts first on `PATH` in the host home or `/tmp` is the one that a filter runs. A launcher link that is called inside the container runs the tool of that name from the rest of `PATH`. The launcher itself needs only `sudo` and the tool directories `/usr/local/bin`, `/usr/bin` and `/bin`. The launcher lists the variables for Sage and CAS tools in `forwarded`. Jupyter reads the host's `.jupyter` configuration. Its server listens on port 8888 inside the container and the host exposes it at `127.0.0.1:8888`. The launcher terminates the command's process group on cancellation.

### Lean releases other than the one of the image

The image holds one Lean release. Elan reads the `lean-toolchain` file of the working directory, and the shared Lean checks refuse a release that is not installed. Keep each other pinned release on the host, in `~/.local/share/elan`. `sage-docker-update` links the releases of that directory into `/opt/elan/toolchains` of each new container. A release that Elan installs in `/opt/elan` itself is lost with the container.

Add a release (about 3.4 GB) and link it into the running container:

```bash
docker exec -e ELAN_HOME="$HOME/.local/share/elan" sage-research elan toolchain install leanprover/lean4:v4.37.0
docker exec sage-research ln -s "$HOME/.local/share/elan/toolchains/leanprover--lean4---v4.37.0" /opt/elan/toolchains/
```

`elan toolchain list` then shows the release, and `lake --version` in a checkout that pins it prints it.

## Verified computations

| Consumer | Expected result verified on the host |
| --- | --- |
| Sage | Determinant of `[[2,1],[1,2]]` is `3` |
| GAP through Sage | `Size(SymmetricGroup(3))` is `6` |
| Singular and Macaulay2 through Sage | `1+1` is `2` |
| Oscar/Hecke | The number field defined by `x^2-2` has degree `2`; its generator squares to `2` |
| Sage Julia bridge | `1 // 2` converts to Sage's exact rational; Oscar's `ZZ(2)^10` converts to `1024` |
| Research session preamble | `ZZ(2)**10` is `1024` |
| Lean and Lake | Both select the release that `lean-toolchain` of the checkout pins, and without a pin the one recorded in the image's `/opt/lean-image.json`. From `~/Dropbox/repos/lean-cas-dsl`, `lake env lean` imports the shared Mathlib. |

## Release verification

Use `git -C ~/Dropbox/repos/sage rev-parse HEAD` for the source and the active release printed by `sage-docker-update` for the image. Run the installed commands. The image workflow's build check covers the image before host mounts and launcher configuration.
