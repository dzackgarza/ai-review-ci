# Hand-over of unfinished ai-review-ci work (2026-12-24)

Base: origin/main at 6785d7f. Working notes, the current state of each item and copies of the
open workflow run directories: /mnt/project-files/.task-notes/cmsg_01QNzju4Q9mhwkQDnSbTUmeg9xHdbenLpMX3GwXnf8GizY/

| Patch | Item | Origin | Applies to the base |
| --- | --- | --- | --- |
| 594-red-tests.patch | #594 red tests (push tests the pushed commit; pre-push names left-out edits) | commit cf8afe3 of run 25dc2f28, unpushed; tests/ only | 3-way (6785d7f changed the same test file) |
| t010-review-correction.patch | T010 (#589) review correction of local_lean.py (manifest keys without defaults) | staged in run c1d71012 | yes |
| t012-commit.patch | T012 (005 tasks, v1.1 record) | commit 352c2d3, unpushed (waits on ai#194) | 3-way |
| t012-staged-tasks-md.patch | tasks.md edit staged on top of T012 | index of the T012 checkout | 3-way |
| t011-stash.patch | older T011 working state (stash) | stash@{0} of the T012 checkout | conflicts; T011 is on main as 0393947, so likely superseded |
