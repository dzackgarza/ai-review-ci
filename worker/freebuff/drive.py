import argparse
import fcntl
import json
import os
import re
import shlex
import subprocess
import termios
import time
from pathlib import Path


def tmux(*args: str, data: str | None = None) -> str:
    return subprocess.run(
        ["tmux", *args], input=data, text=True, capture_output=True, check=True
    ).stdout.strip("\n")


def chat_log(pane: str) -> Path | None:
    tty = tmux("display-message", "-p", "-t", pane, "#{pane_tty}")
    processes = subprocess.run(["ps", "-t", tty, "-o", "pid=,comm="], capture_output=True, text=True).stdout
    for line in processes.splitlines():
        pid, command = line.split(maxsplit=1)
        if command == "freebuff":
            for fd in Path(f"/proc/{pid}/fd").iterdir():
                try:
                    target = fd.readlink()
                except FileNotFoundError:
                    continue
                if target.name == "log.jsonl" and target.parent.parent.name == "chats":
                    return fd
    return None


def start_app(target: str, executable: str) -> str:
    project = tmux("display-message", "-p", "-t", target, "#{pane_current_path}")
    pane = tmux("new-window", "-dP", "-F", "#{pane_id}", "-t", target, "-c", project, "/bin/bash")
    for option in ("window-style", "window-active-style"):
        tmux("set-option", "-wt", pane, option, "fg=#ffffff,bg=#000000")
    tmux("send-keys", "-lt", pane, "exec " + shlex.quote(executable))
    tmux("send-keys", "-t", pane, "Enter")
    tty = tmux("display-message", "-p", "-t", pane, "#{pane_tty}")
    with open(tty, "rb", buffering=0) as terminal:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if not termios.tcgetattr(terminal)[3] & termios.ICANON:
                tmux("send-keys", "-lt", pane, "\x1b]11;rgb:0000/0000/0000\x07")
                break
            time.sleep(0.1)
    return pane


def reply(chat: Path) -> tuple[str, str, str]:
    history = chat / "chat-messages.json"
    if history.exists():
        for msg in reversed(json.loads(history.read_text())):
            if msg["variant"] == "ai" and msg.get("isComplete"):
                return msg["id"], "".join(
                    block["content"] for block in msg["blocks"]
                    if block.get("textType") == "text"
                ).strip(), msg.get("userError", "")
    return "", "", ""


def submit(pane: str, message: str) -> None:
    tty = tmux("display-message", "-p", "-t", pane, "#{pane_tty}")
    with open(tty, "rb", buffering=0) as terminal:
        if termios.tcgetattr(terminal)[3] & termios.ICANON:
            raise SystemExit("Freebuff is not reading terminal input. Check the target pane.")
    buffer = f"freebuff-goal-{os.getpid()}"
    tmux("load-buffer", "-b", buffer, "-", data=message)
    tmux("paste-buffer", "-p", "-d", "-b", buffer, "-t", pane)
    tmux("send-keys", "-t", pane, "Enter")


def cheapest_session(pane: str) -> None:
    seen: set[str] = set()
    previous = ""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        screen = tmux("capture-pane", "-p", "-t", pane)
        row = re.search(r"^\s*│\s*› ([^│]+)│\s*\n((?:\s*│[^\n]*\n)*)", screen, re.M)
        if row and row[1] != previous:
            previous = row[1]
            if previous in seen:
                raise SystemExit("No available one-hour model in the picker.")
            seen.add(previous)
            if re.search(r"\b1x\b", row[2]) and "opens plans" not in row[2]:
                tmux("send-keys", "-t", pane, "Enter")
                return
            tmux("send-keys", "-t", pane, "Down")
            deadline = time.monotonic() + 10
        time.sleep(0.2)
    raise SystemExit("Freebuff did not display the next model choice.")


def drive(pane: str, goal: str) -> str:
    pane = tmux("display-message", "-p", "-t", pane, "#{pane_id}")
    deadline = time.monotonic() + 45
    while (log_fd := chat_log(pane)) is None:
        if time.monotonic() >= deadline:
            raise SystemExit("Freebuff did not open a chat in the target pane.")
        time.sleep(0.5)
    state = "WaitingForFirstMessage"
    path = log_fd.readlink()
    chat = path.parent
    with path.open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        baseline, _, _ = reply(chat)
        confirmed = False
        tried_cheapest = False
        initial = goal + "\nWhen the goal is complete, reply with GOAL_COMPLETE alone."
        message = initial
        while True:
            if log_fd.readlink() != path:
                raise SystemExit("Freebuff switched conversations.")
            screen = tmux("capture-pane", "-p", "-t", pane)
            current, answer, error = reply(chat)
            first = state == "WaitingForFirstMessage"
            fresh = not first and current != baseline
            if fresh and error and not error.startswith("Your free session ended"):
                raise SystemExit(error)
            controls = "\n".join(screen.splitlines()[-14:])
            admission = re.search(r"^\s*│\s*(Enter: [^│]*?)?\s*Esc: back to draft\s*│", controls, re.M)
            if admission:
                if not first and state != "EnteringGoal":
                    state = "HourBoundary"
                button = (admission[1] or "").strip()
                if button == "Enter: confirm and send" and not first:
                    if not confirmed:
                        tmux("send-keys", "-t", pane, "Enter")
                    confirmed = True
                elif button == "Enter: choose another model" or "Not enough hours for" in controls:
                    notice = " ".join(line.strip(" │") for line in controls.splitlines())
                    if "less than an hour left" in notice or re.search(r"an hour on it takes 1 hour\.", notice):
                        state = "DailyUsageExhausted"
                    elif tried_cheapest or button != "Enter: choose another model":
                        raise SystemExit("Freebuff refused the next model session.\n" + controls.strip())
                    else:
                        tmux("send-keys", "-t", pane, "Enter")
                        cheapest_session(pane)
                        tried_cheapest = True
                        confirmed = False
                elif button in {"Enter: retry", "Enter: take over"}:
                    raise SystemExit(controls.strip())
            else:
                confirmed = False
                idle = re.search(r"^\s*│\s*▍?Enter a coding task or / for commands\s*│", controls, re.M)
                if fresh and not error and answer == "GOAL_COMPLETE":
                    state = "GoalComplete"
                elif idle and (first or fresh):
                    if first:
                        state = "EnteringGoal"
                    elif error.startswith("Your free session ended"):
                        state = "HourBoundary"
                    else:
                        state = "ChatIdle"
                    baseline = current
                    if state == "ChatIdle" or (state == "HourBoundary" and "before this message was processed" not in error):
                        message = "Continue the same goal."
                    submit(pane, message)
                elif not first and "Add to the current task" in controls:
                    state = "WorkingOnGoal"
            if state == "GoalComplete":
                return "Goal complete"
            if state == "DailyUsageExhausted":
                return "Metered allowance exhausted"
            time.sleep(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Drive a goal in an open Freebuff tmux pane.")
    parser.add_argument("pane", help="tmux pane target")
    parser.add_argument("goal", type=Path, help="text file containing the goal")
    parser.add_argument("--start", metavar="FREEBUFF", help="launch this Freebuff executable in a new window in the target pane's project")
    args = parser.parse_args()
    goal = args.goal.read_text().strip()
    if not goal:
        parser.error("the goal is empty")
    pane = start_app(args.pane, args.start) if args.start else args.pane
    print(drive(pane, goal))


if __name__ == "__main__":
    main()
