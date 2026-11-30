# Native Spec Kit fixtures

These unmodified upstream source bytes come from GitHub Spec Kit v1.4.4, commit
`c8133f463a586879e3af6dfd2864beb8995a8764`:

- `setup-plan.sh.txt`: `scripts/bash/setup-plan.sh`
- `workflow.yml.txt`: `workflows/speckit/workflow.yml`

The test stages these data files at their native installed paths and invokes the
real managed Git hook. It also stages modified bytes and a forged local manifest,
then checks that copying native content to an authored path does not exempt it.
The `.txt` suffix identifies fixture data, not a source program in this repository.
The upstream MIT license is retained in `LICENSE.txt`.

The guard's other accepted assets were compared to that same upstream commit.
`check-prerequisites.sh` and `setup-tasks.sh` use the upstream
`shared_infra._resolve_dynamic_command_refs` rendering for the generic integration:
`$(format_speckit_command NAME "$REPO_ROOT")` becomes `/speckit.NAME`.
All other recognized asset bytes are unchanged. Repository-local manifests are
not the source of the accepted hashes.
