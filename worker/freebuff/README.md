# Freebuff goal driver

Open Freebuff in a tmux pane in the project where it should work. Use a metered model to run against the hourly allowance. Put the goal and its completion condition in a UTF-8 text file.

On the same Linux host, run the driver from a second tmux pane. Use the target printed by `tmux list-panes -a -F '#{pane_id} #{pane_current_path}'`. For example, on rack:

```sh
python3 ~/ai-review-ci/worker/freebuff/drive.py %18 ~/goals/task.md
```

The driver uses the open conversation and its local Freebuff transcript. Detaching the SSH client leaves both panes running. The driver prints the outcome in its own pane. Goal completion means that Freebuff returned the requested completion marker. Include any required acceptance command in the goal.

To start Freebuff as well, add `--start ~/.config/manicode/freebuff`. The driver opens a new tmux window in the target pane's project directory.

The [TLA+ model](FreebuffGoal.tla) specifies the decision procedure. Run `just -f worker/freebuff/justfile machine` from the repository root to check it with TLC.
