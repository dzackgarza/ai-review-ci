<!-- GENERATED FROM plan.json — DO NOT EDIT -->

# Shared Sage runtime

- **Feature:** `003-sage-cloud`
- **Workflow:** `owner-sdd`

## Milestone v1.0: Shared Sage runtime
- **Deliverable:** Shared Sage runtime
- **Inspect:** `see plan.md`
- **Acceptance:** `just test`
- **Budget:** 11h

### U01 (T001) — 1h [standard]
Paths: scripts/sage-cloud.py, tests/test_sage_cloud.py, specs/003-sage-cloud/tasks.md
- [x] T001 Publish and resolve the immutable derivative (FR1–FR3). Implement digest resolution, per-layer verified gzip conversion and native SOCI indexing, Dropbox integrity checks and release reuse. Run `just test-file tests/test_sage_cloud.py` on a small real OCI layout with corruption and repeat cases. Verify publication of the current manifest on bahamut and compare identities and bytes with a metadata-only read on rack at deployment.
  - Acceptance: see spec.md and plan.md

### U02 (T002) — 1h [standard]
Paths: scripts/sage-docker, scripts/sage-cloud.py, SAGE-CONTAINER.md, specs/003-sage-cloud/tasks.md
- [x] T002 After T001 connect update and host commands to the immutable registry and Sage namespace (FR3–FR6). Document host setup and promotion. Verify failed candidate retention, successful replacement, old snapshot retirement and unchanged reuse. At deployment on bahamut perform both independent tests in spec.md, including the actual launchers, writable paths, cancellation, cold and warm use, disk allocation, SOCI events, and continuity of database services. Keep the previous runtime and data intact until validation succeeds.
  - Acceptance: see spec.md and plan.md

### U03 (T003) — 1h [standard]
Paths: scripts/sage-cloud.py, tests/test_sage_cloud.py, specs/003-sage-cloud/tasks.md
- [x] T003 Correct FR2 index serialization so the SOCI v0.16.1 fetcher can ingest the bytes under their published digest. Check the fixture against the native serializer and confirm remote snapshot preparation on bahamut.
  - Acceptance: see spec.md and plan.md

### U04 (T004) — 1h [standard]
Paths: scripts/sage-cloud.py, specs/003-sage-cloud/tasks.md
- [x] T004 Resume interrupted GHCR layer transfers using the fork's verified downloader for FR1 and FR3. Check reuse of completed layers and publication of layer 26.
  - Acceptance: see spec.md and plan.md

### U05 (T005) — 1h [standard]
Paths: scripts/sage-cloud.py, scripts/sage-docker, tests/test_sage_cloud.py, specs/003-sage-cloud/tasks.md
- [x] T005 Verify the release's seek indexes through the mounted cache before the first pull, outside SOCI's layer resolution timeout. Check a corrupt zTOC and confirm the production layer stays remote (FR4, FR6).
  - Acceptance: see spec.md and plan.md

### U06 (T006) — 1h [standard]
Paths: scripts/sage-docker, specs/003-sage-cloud/tasks.md
- [x] T006 Populate missing editable package build artifacts from the selected image for existing research checkouts without overwriting local files (FR5). Verify sageparse.source_map and Sage startup through the installed launchers.
  - Acceptance: see spec.md and plan.md

### U07 (T007) — 1h [standard]
Paths: scripts/sage-docker, specs/003-sage-cloud/tasks.md
- [x] T007 Preserve command exit status across nerdctl exec (FR5). Check exit 17, standard streams, cancellation and process group cleanup through the installed launcher.
  - Acceptance: see spec.md and plan.md

### U08 (T008) — 1h [standard]
Paths: SAGE-CONTAINER.md, specs/003-sage-cloud/spec.md, specs/003-sage-cloud/tasks.md
- [x] T008 Apply audit F1–F3. Use the shared release in the workstation example, verify Lean against the image record and restore the full host computations to acceptance.
  - Acceptance: see spec.md and plan.md

### U09 (T009) — 1h [standard]
Paths: scripts/sage-docker, specs/003-sage-cloud/tasks.md
- [x] T009 Use the selected image's Julia environments and bridge manifest while retaining the host depot and local checkout files. Verify Oscar, Hecke and the Sage Julia bridge on the host (FR5, audit F3).
  - Acceptance: see spec.md and plan.md

### U10 (T010) — 1h [standard]
Paths: scripts/sage-docker, SAGE-CONTAINER.md, specs/003-sage-cloud/tasks.md
- [x] T010 Use the release’s Lake configuration, package links and toolchain inside the container without editing dirty host projects. Verify Mathlib from lean-cas-dsl and retirement of the old Sage instance after replacement (FR4, FR5, audit F3).
  - Acceptance: see spec.md and plan.md

### U11 (T011, T012, T013, T014) — 1h [standard]
Paths: justfile, specs/003-sage-cloud/tasks.md
- [x] T011 Resolve the delivery install argument conflict. Refresh this checkout’s installed launchers on a no-argument workflow install and retain the existing QC provisioning interface. Verify the native install and launcher targets.
  - Acceptance: see spec.md and plan.md
- [ ] T012 Check the complete Sage release pulled by digest against the space available on each host. If it falls short, verify sustained savings from on-demand delivery. Run research commands from different projects on both hosts with the same release.
  - Acceptance: see spec.md and plan.md
- [ ] T013 Edit a selected project through the host and the container. After sync, continue on the peer with the same Git state and results.
  - Acceptance: see spec.md and plan.md
- [ ] T014 Compare local disk use for the same work before and after reclaiming redundant copies and obsolete builds. Include the image, its caches and the project files. Verify the work still runs.
  - Acceptance: see spec.md and plan.md
