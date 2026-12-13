# Shared Sage runtime

T001–T011 cover the original deployment and launcher checks. Their results concern the host paths used at the time. The cross-machine migration has separate acceptance below.

### Unit 1: T001

Paths: scripts/sage-cloud.py, tests/test_sage_cloud.py, specs/003-sage-cloud/tasks.md

- [x] T001 Publish and resolve the immutable derivative (FR1–FR3). Implement digest resolution, per-layer verified gzip conversion and native SOCI indexing, Dropbox integrity checks and release reuse. Run `just test-file tests/test_sage_cloud.py` on a small real OCI layout with corruption and repeat cases. Verify publication of the current manifest on bahamut and compare identities and bytes with a metadata-only read on rack at deployment.

### Unit 2: T002

Paths: scripts/sage-docker, scripts/sage-cloud.py, SAGE-CONTAINER.md, specs/003-sage-cloud/tasks.md

- [x] T002 After T001 connect update and host commands to the immutable registry and Sage namespace (FR3–FR6). Document host setup and promotion. Verify failed candidate retention, successful replacement, old snapshot retirement and unchanged reuse. At deployment on bahamut perform both independent tests in spec.md, including the actual launchers, writable paths, cancellation, cold and warm use, disk allocation, SOCI events, and continuity of database services. Keep the previous runtime and data intact until validation succeeds.

Each unit is one workflow commit. The existing native hooks own syntax checks and CI owns the suite. Publication and live service acceptance require the configured hosts and run separately from fixture discovery.

### Unit 3: T003

Paths: scripts/sage-cloud.py, tests/test_sage_cloud.py, specs/003-sage-cloud/tasks.md

- [x] T003 Correct FR2 index serialization so the SOCI v0.16.1 fetcher can ingest the bytes under their published digest. Check the fixture against the native serializer and confirm remote snapshot preparation on bahamut.

### Unit 4: T004

Paths: scripts/sage-cloud.py, specs/003-sage-cloud/tasks.md

- [x] T004 Resume interrupted GHCR layer transfers using the fork's verified downloader for FR1 and FR3. Check reuse of completed layers and publication of layer 26.

### Unit 5: T005

Paths: scripts/sage-cloud.py, scripts/sage-docker, tests/test_sage_cloud.py, specs/003-sage-cloud/tasks.md

- [x] T005 Verify the release's seek indexes through the mounted cache before the first pull, outside SOCI's layer resolution timeout. Check a corrupt zTOC and confirm the production layer stays remote (FR4, FR6).

### Unit 6: T006

Paths: scripts/sage-docker, specs/003-sage-cloud/tasks.md

- [x] T006 Populate missing editable package build artifacts from the selected image for existing research checkouts without overwriting local files (FR5). Verify sageparse.source_map and Sage startup through the installed launchers.

### Unit 7: T007

Paths: scripts/sage-docker, specs/003-sage-cloud/tasks.md

- [x] T007 Preserve command exit status across nerdctl exec (FR5). Check exit 17, standard streams, cancellation and process group cleanup through the installed launcher.

### Unit 8: T008

Paths: SAGE-CONTAINER.md, specs/003-sage-cloud/spec.md, specs/003-sage-cloud/tasks.md

- [x] T008 Apply audit F1–F3. Use the shared release in the workstation example, verify Lean against the image record and restore the full host computations to acceptance.

### Unit 9: T009

Paths: scripts/sage-docker, specs/003-sage-cloud/tasks.md

- [x] T009 Use the selected image's Julia environments and bridge manifest while retaining the host depot and local checkout files. Verify Oscar, Hecke and the Sage Julia bridge on the host (FR5, audit F3).

### Unit 10: T010

Paths: scripts/sage-docker, SAGE-CONTAINER.md, specs/003-sage-cloud/tasks.md

- [x] T010 Use the release’s Lake configuration, package links and toolchain inside the container without editing dirty host projects. Verify Mathlib from lean-cas-dsl and retirement of the old Sage instance after replacement (FR4, FR5, audit F3).

### Unit 11: T011

Paths: justfile, specs/003-sage-cloud/tasks.md

- [x] T011 Resolve the delivery install argument conflict. Refresh this checkout’s installed launchers on a no-argument workflow install and retain the existing QC provisioning interface. Verify the native install and launcher targets.

### Cross-machine acceptance

- [ ] T012 Compare [direct GHCR delivery](plan.md#direct-ghcr-trial) with the deployed registry and ordinary pull under coordinator T002. Include the smaller image comparison. Verify a failed candidate preserves the running release. Verify the installed computations on both hosts.
- [ ] T013 Verify the selected Dropbox folders under coordinator T001, T003 and T007. Check FR5–FR6 through host links and container mounts, including staged and unstaged work after a release refresh, peer handoff, exclusion and reselection. Confirm generated build scratch stays local.
- [ ] T014 Verify the combined disk budget, throttling and sleep checks under coordinator T005, T006 and T008. Use the coordinator T009 outage for activation and recovery. Verify new edits on the peer before retiring former volumes.
