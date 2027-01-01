#!/usr/bin/env python3
"""Run the checks of a push to main while no other clone runs its own.

The check of a push can take minutes, and a push that lands meanwhile makes Git refuse this one. So a
repository can have pushes take turns: it has a branch `push-turn` on the remote, and this program replaces
the one commit of that branch, which Git accepts from one of two clones that try at the same time. A
repository without that branch has no turns. `push_turn.py open REMOTE` makes it.

The holder writes the commit again and again while its command runs. A clone that sees the same commit for
as long as the commit says takes the turn, so the turn of a process that is gone ends by itself. The clone
keeps the time of its first sight of a commit in its Git directory, so a push that is stopped while it
waits counts that wait at its next try.
"""

import argparse
import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

BRANCH = "refs/heads/push-turn"
MAINS = ("refs/heads/main", "refs/heads/master")
RENEWAL = float(os.environ.get("PUSH_TURN_RENEWAL", "45"))
LOOK = RENEWAL / 5
HELD, KEPT, LANDING = 4 * RENEWAL, 14 * RENEWAL, 2 * RENEWAL
ABSENT = "0" * 40


def git(*words: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *words], input=stdin, capture_output=True, text=True)


def out(*words: str, stdin: str = "") -> str:
    done = git(*words, stdin=stdin)
    if done.returncode:
        raise ConnectionError(done.stderr.strip())
    return done.stdout.strip()


def say(text: str) -> None:
    print(f"ai-review-ci push turn: {text}", file=sys.stderr, flush=True)


def own_name(place: Path) -> str:
    """The name of this clone, kept in its Git directory. Containers can share host name and path, so neither tells clones apart."""
    with contextlib.suppress(FileExistsError), place.open("x") as file:
        file.write(uuid.uuid4().hex)
    return place.read_text()


class Turn:
    """The turn of one remote as this clone sees it."""

    def __init__(self, remote: str) -> None:
        self.remote = remote
        self.clone = own_name(Path(out("rev-parse", "--git-path", "push-turn-clone")))
        self.memory = Path(out("rev-parse", "--git-path", "push-turn-seen"))
        self.tip = ABSENT

    def first_seen(self) -> float:
        """When this clone first saw the present commit. A later try of the clone counts from then, so a push that was stopped while it waited does not wait anew."""
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            kept = json.loads(self.memory.read_text())
            if kept["tip"] == self.tip:
                return float(kept["since"])
        now = time.time()
        self.memory.write_text(json.dumps({"tip": self.tip, "since": now}))
        return now

    def look(self) -> dict | None:
        """What the branch says now, or None when the repository has no turns."""
        self.tip = (out("ls-remote", self.remote, BRANCH).split() or [ABSENT])[0]
        if self.tip == ABSENT:
            return None
        if git("cat-file", "-e", self.tip).returncode:
            out("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", self.remote, BRANCH)
        try:
            return json.loads(out("show", "-s", "--format=%b", self.tip))
        except (ValueError, ConnectionError):
            return {}

    def write(self, patience: float, landing: str = "") -> bool:
        """Replace the commit that this clone saw last. False when another clone was first."""
        facts = {"holder": self.clone if patience else "", "patience": patience, "landing": landing, "at": time.time()}
        text = f"The turn of a push to main [skip ci]\n\n{json.dumps(facts)}\n"
        commit = out("commit-tree", out("mktree"), stdin=text)
        lease = f"--force-with-lease={BRANCH}:{'' if self.tip == ABSENT else self.tip}"
        done = git("push", "--quiet", "--no-verify", lease, self.remote, f"{commit}:{BRANCH}")
        if done.returncode == 0:
            self.tip = commit
            return True
        if "rejected" in done.stderr or "stale info" in done.stderr:
            return False
        raise ConnectionError(done.stderr.strip())

    def landed(self, commit: str) -> bool:
        return bool(commit) and commit in out("ls-remote", self.remote, *MAINS).split()

    def take(self) -> bool:
        """Wait for the turn and take it. False when the repository has no turns."""
        told = False
        while (facts := self.look()) is not None:
            holder = facts.get("holder", "")
            over = time.time() - self.first_seen() > facts.get("patience", 0)
            if (holder in ("", self.clone) or over or self.landed(facts.get("landing", ""))) and self.write(HELD):
                return True
            if not told:
                say("another clone is pushing to main. This push waits for its turn.")
                told = True
            time.sleep(LOOK)
        return False

    @contextlib.contextmanager
    def renewed(self):
        """Keep the turn alive while the body runs."""
        ended = threading.Event()

        def renew() -> None:
            while not ended.wait(RENEWAL):
                with contextlib.suppress(ConnectionError):
                    if not self.write(HELD):
                        say("another clone took the turn, because this one was not heard of for too long.")
                        return

        keeper = threading.Thread(target=renew)
        keeper.start()
        try:
            yield
        finally:
            ended.set()
            keeper.join()


def pushed(refs: Path | None) -> tuple[str, str, str] | None:
    """The commit, the branch and the former tip of the update of main in the input of a pre-push hook."""
    for line in refs.read_text().splitlines() if refs else []:
        _, commit, branch, former = line.split()
        if branch in MAINS and commit != ABSENT:
            return commit, branch, former
    return None


def moved(remote: str, update: tuple[str, str, str]) -> bool:
    """Whether main has commits that the pushed one lacks and that this push did not know of."""
    commit, branch, former = update
    tip = (out("ls-remote", remote, branch).split() or [ABSENT])[0]
    if tip in (former, commit, ABSENT):
        return False
    out("fetch", "--quiet", remote, branch)
    return git("merge-base", "--is-ancestor", tip, commit).returncode != 0


def run(command: list[str], refs: Path | None) -> int:
    with refs.open() if refs else contextlib.nullcontext(None) as stdin:
        return subprocess.run(command, stdin=stdin).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--refs", type=Path, help="the input of the pre-push hook; without it the command always runs in a turn")
    parser.add_argument("action", choices=["open", "run"])
    parser.add_argument("remote")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    chosen = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    update = pushed(chosen.refs)
    if chosen.action == "run" and chosen.refs and update is None:
        return run(chosen.command, chosen.refs)
    try:
        turn = Turn(chosen.remote)
        if chosen.action == "open":
            return 0 if turn.look() is not None or turn.write(0) else 1
        taken = turn.take()
        if taken and update and moved(chosen.remote, update):
            turn.write(KEPT)
            say(
                "main moved, so Git would refuse this push. The next turn is yours, and others wait for it: "
                f"run git pull --rebase {chosen.remote} {update[1].removeprefix('refs/heads/')}, "
                "generate again what your repository generates, and push again. No check ran."
            )
            return 1
    except ConnectionError as problem:
        say(f"the remote gave no turn, so the checks run without one. {problem}")
        taken = False
    if not taken:
        return run(chosen.command, chosen.refs)
    code = 1
    try:
        with turn.renewed():
            code = run(chosen.command, chosen.refs)
    finally:
        with contextlib.suppress(ConnectionError):
            if update and code == 0:
                turn.write(LANDING, update[0])
            else:
                turn.write(0)
    return code


if __name__ == "__main__":
    sys.exit(main())
