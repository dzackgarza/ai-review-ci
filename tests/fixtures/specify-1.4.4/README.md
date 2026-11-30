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
