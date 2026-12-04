# Freebuff goal driver

Open Freebuff in a tmux pane in the project where it should work. Use a metered model to run against the hourly allowance. Put the ongoing goal in a UTF-8 text file.

On the same Linux host, run the driver from a second tmux pane. Use the target printed by `tmux list-panes -a -F '#{pane_id} #{pane_current_path}'`. For example, on rack:

```sh
python3 ~/ai-review-ci/worker/freebuff/drive.py %18 ~/goals/task.md
```

After each finished turn, the driver waits for the chat to accept input and sends the original goal again in the same conversation. Detaching the SSH client leaves both panes running. The driver stops when Freebuff reports that the metered allowance is exhausted or when the operator interrupts it. Admission failures are reported in the driver's pane.

To start Freebuff as well, add `--start ~/.config/manicode/freebuff`. The driver opens a new tmux window in the target pane's project directory.

The [TLA+ model](FreebuffGoal.tla) specifies the decision procedure. Run `just -f worker/freebuff/justfile machine` from the repository root to check it with TLC.
