"""Base controls for the shared command/native-event recorder, reader and publication (QC T002).

Every case drives the real command boundary (``focused_test.run_logged``) or the real
pytest producer in a fixture caller repository and reads the result back through the
contract's reader. Publication sends runs to a local directory in place of the Dropbox archive.
"""

import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_review_ci import timing
from ai_review_ci.focused_test import run_logged
from tests.test_timing_history import PLUGINS, committed_caller, git, read_history, require_command

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A local directory as the archive of the fixture callers, in place of the Dropbox remote."""
    place = tmp_path / "archive"
    monkeypatch.setenv(timing.ARCHIVE_ENV, str(place))
    return place


def stored(archive: Path, caller: Path) -> Path:
    """Where the archive keeps the runs of a fixture caller, which has no origin remote."""
    return archive / "local" / caller.name


@pytest.fixture
def rclone() -> None:
    """Publication sends runs with the host's rclone, so its cases are host-boundary tests."""
    require_command("rclone")


def run_files(caller: Path) -> list[Path]:
    return sorted((caller / ".git" / timing.PENDING).glob("*.jsonl"))


def events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def rows(history: str) -> list[str]:
    return [line for line in history.splitlines() if line.startswith("  ")]


def owner_script(caller: Path, command: list[str], timeout: float, log: str = "owner.log") -> list[str]:
    code = textwrap.dedent(
        f"""
        import sys
        from pathlib import Path
        from ai_review_ci.focused_test import run_logged
        sys.exit(run_logged({command!r}, Path({str(caller)!r}), {timeout!r}, Path({str(caller / log)!r})))
        """
    )
    return [sys.executable, "-c", code]


def wait_for(predicate, what: str, seconds: float = 20) -> None:
    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.05)


def test_start_is_durable_before_the_native_command_runs(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    probe = textwrap.dedent(
        """
        import json, os, pathlib
        lines = pathlib.Path(os.environ["AI_REVIEW_CI_TIMING_RUN"]).read_text().splitlines()
        print("STARTED-BEFORE-EXEC" if any(json.loads(line)["type"] == "start" for line in lines) else "NO-START")
        """
    )

    status = run_logged([sys.executable, "-c", probe], caller, 30, tmp_path / "out.log")

    assert status == 0
    assert "STARTED-BEFORE-EXEC" in (tmp_path / "out.log").read_text()


def test_bound_interruption_keeps_native_and_reported_status(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")

    status = run_logged([sys.executable, "-c", "import time; time.sleep(30)"], caller, 0.5, tmp_path / "out.log")

    assert status == 124
    (run,) = run_files(caller)
    recorded = events(run)
    (interrupt,) = [event for event in recorded if event["type"] == "interrupt"]
    assert interrupt["reason"] == "process bound exceeded"
    (end,) = [event for event in recorded if event["type"] == "end"]
    assert end["result"] == {"signal": signal.SIGKILL, "reported": 124}
    (row,) = rows(read_history(caller, "time.sleep(30)").stdout)
    assert "interrupted: process bound exceeded" in row and "signal 9 (reported 124)" in row


def test_keyboard_interrupt_is_recorded_as_interruption(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    owner = subprocess.Popen(owner_script(caller, [sys.executable, "-c", "import time; time.sleep(30)"], 60), cwd=caller)
    wait_for(lambda: any('"spawned"' in path.read_text() for path in run_files(caller)), "the native command to start")

    owner.send_signal(signal.SIGINT)

    assert owner.wait(timeout=30) == 130
    (row,) = rows(read_history(caller, "time.sleep(30)").stdout)
    assert "interrupted: keyboard interrupt" in row


def test_unfinished_owner_is_pending_then_incomplete_never_interrupted(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    owner = subprocess.Popen(owner_script(caller, [sys.executable, "-c", "import time; time.sleep(30)"], 60), cwd=caller)
    wait_for(lambda: any('"spawned"' in path.read_text() for path in run_files(caller)), "the native command to start")

    live = rows(read_history(caller, "time.sleep(30)").stdout)
    owner.kill()
    owner.wait(timeout=30)
    gone = rows(read_history(caller, "time.sleep(30)").stdout)

    assert len(live) == 1 and "unfinished" in live[0] and "(pending)" in live[0]
    assert len(gone) == 1 and "(incomplete: recorder ended without closing)" in gone[0]
    assert "interrupted" not in live[0] + gone[0]


def test_concurrent_and_nested_commands_keep_their_own_context(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    nested = owner_script(caller, [sys.executable, "-c", "raise SystemExit(3)"], 30, "inner.log")
    owners = [
        subprocess.Popen(owner_script(caller, nested, 60, "outer.log"), cwd=caller),
        subprocess.Popen(owner_script(caller, [sys.executable, "-c", "raise SystemExit(5)"], 60, "sibling.log"), cwd=caller),
    ]

    assert sorted(owner.wait(timeout=60) for owner in owners) == [3, 5]
    runs = run_files(caller)
    assert len(runs) == 2
    by_exit = {}
    for run in runs:
        recorded = events(run)
        assert {event["run"] for event in recorded} == {run.stem}
        ends = {event["span"]: event["result"]["exit"] for event in recorded if event["type"] == "end"}
        by_exit[tuple(sorted(ends.values()))] = recorded
    nested_run = by_exit[(3, 3)]
    starts = [event for event in nested_run if event["type"] == "start"]
    outer, inner = starts
    assert inner["parent"] == outer["span"] and outer["parent"] != outer["span"]
    assert [event["type"] for event in nested_run if event["type"] in {"run", "join"}] == ["run", "join"]
    assert by_exit[(5,)][0]["type"] == "run"


def test_a_nested_command_in_another_checkout_records_there(tmp_path: Path) -> None:
    outer_caller, _ = committed_caller(tmp_path / "outer")
    inner_caller, inner_revision = committed_caller(tmp_path / "inner")
    nested = owner_script(inner_caller, [sys.executable, "-c", "raise SystemExit(3)"], 30, "inner.log")

    assert run_logged(nested, outer_caller, 60, tmp_path / "outer.log") == 3

    (outer_run,) = run_files(outer_caller)
    (inner_run,) = run_files(inner_caller)
    outer_events, inner_events = events(outer_run), events(inner_run)
    assert [event["type"] for event in outer_events if event["type"] in {"run", "join"}] == ["run"]
    assert inner_events[0]["type"] == "run" and inner_events[0]["parent_run"] == outer_run.stem
    assert inner_events[0]["source"]["revision"] == inner_revision
    outer_span = next(event["span"] for event in outer_events if event["type"] == "start")
    assert next(event["parent"] for event in inner_events if event["type"] == "start") == outer_span
    assert "exit 3" in read_history(inner_caller, "SystemExit(3)").stdout


def test_sink_failure_is_explicit_and_keeps_the_native_result(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    store = caller / ".git" / timing.PENDING
    store.parent.mkdir(parents=True)
    store.write_text("not a directory\n")

    status = run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, tmp_path / "out.log")

    assert status == 7
    log = (tmp_path / "out.log").read_text()
    assert "Timing record incomplete: start" in log
    assert "Exit status: 7" in log


def test_environment_is_recorded_by_presence_and_fingerprint_only(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    env = {key: value for key, value in os.environ.items() if key not in {"LC_ALL", "PYTEST_ADDOPTS"}}
    env["PYTEST_ADDOPTS"] = "raw-value-must-not-persist"
    env["TZ"] = ""

    run_logged([sys.executable, "-c", "pass"], caller, 30, tmp_path / "out.log", env)

    (run,) = run_files(caller)
    text = run.read_text()
    assert "raw-value-must-not-persist" not in text
    (start,) = [event for event in events(run) if event["type"] == "start"]
    environment = start["operation"]["environment"]
    assert environment["LC_ALL"] == {"present": False}
    assert environment["TZ"]["present"] is True and len(environment["TZ"]["sha256"]) == 64
    assert environment["PYTEST_ADDOPTS"]["present"] is True


@pytest.mark.host_boundary
@pytest.mark.usefixtures("rclone")
def test_publication_moves_finalized_runs_once_and_keeps_live_runs_pending(tmp_path: Path, archive: Path) -> None:
    caller, revision = committed_caller(tmp_path / "caller")
    run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, tmp_path / "a.log")
    run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, tmp_path / "b.log")
    owner = subprocess.Popen(owner_script(caller, [sys.executable, "-c", "import time; time.sleep(30)"], 60), cwd=caller)
    try:
        wait_for(lambda: any("time.sleep(30)" in path.read_text() and '"spawned"' in path.read_text() for path in run_files(caller)), "the live command to start")
        before = rows(read_history(caller, "SystemExit(7)").stdout)

        result = timing.publish(caller)

        after = rows(read_history(caller, "SystemExit(7)", history=stored(archive, caller)).stdout)
        assert len(result.published) == 2 and len(result.pending) == 1 and result.failures == [] and result.unreached is None
        assert sorted(before) == sorted(after) and len(after) == 2
        assert all(revision[:12] in row and "exit 7" in row for row in after)
        assert timing.publish(caller).published == []
        assert not (caller / "records").exists()
        assert git(caller, "diff", "--cached", "--name-only") == ""
    finally:
        owner.kill()
        owner.wait(timeout=30)


@pytest.mark.host_boundary
@pytest.mark.usefixtures("rclone")
def test_runs_opened_after_the_cut_stay_pending(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, tmp_path / "a.log")
    cut = datetime.now(UTC)
    time.sleep(0.01)
    run_logged([sys.executable, "-c", "raise SystemExit(8)"], caller, 30, tmp_path / "b.log")

    first = timing.publish(caller, cut)

    assert len(first.published) == 1 and "SystemExit(7)" in Path(first.published[0]).read_text()
    assert len(first.pending) == 1 and "SystemExit(8)" in first.pending[0].read_text()
    second = timing.publish(caller)
    assert len(second.published) == 1 and "SystemExit(8)" in Path(second.published[0]).read_text()


@pytest.mark.host_boundary
@pytest.mark.usefixtures("rclone")
def test_an_archive_that_is_not_reached_keeps_the_runs_pending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, tmp_path / "a.log")
    (pending,) = run_files(caller)
    (tmp_path / "occupied").write_text("not a directory\n")
    monkeypatch.setenv(timing.ARCHIVE_ENV, str(tmp_path / "occupied" / "archive"))

    result = subprocess.run([sys.executable, "-m", "ai_review_ci.cli", "timing-publish", "."], cwd=caller, capture_output=True, text=True, check=False)

    assert result.returncode == 0, result.stderr
    assert "Timing archive not reached:" in result.stderr and "archived 0 run file(s)" in result.stdout and "1 still pending" in result.stdout
    assert pending.exists() and not (caller / "records").exists()
    assert "SystemExit(7)" in read_history(caller, "SystemExit(7)").stdout


@pytest.mark.host_boundary
@pytest.mark.usefixtures("rclone")
def test_cut_includes_runs_recorded_in_other_worktrees(tmp_path: Path, archive: Path) -> None:
    caller, revision = committed_caller(tmp_path / "caller")
    other = tmp_path / "other"
    git(caller, "worktree", "add", "-q", "--detach", str(other))
    run_logged([sys.executable, "-c", "raise SystemExit(7)"], other, 30, tmp_path / "a.log")
    session = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "qc_test_history", "--qc-history-dir", ".ai-review-ci/python/pytest-history", "tests"],
        cwd=other,
        env={**os.environ, "PYTHONPATH": str(PLUGINS)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert session.returncode == 0, session.stdout + session.stderr
    (recorded,) = (other / ".ai-review-ci/python/pytest-history").glob("*.jsonl")

    result = timing.publish(caller)

    assert result.failures == [] and result.pending == []
    assert recorded.name in [Path(path).name for path in result.published]
    assert len(result.published) == 2 and all(Path(path).parent == stored(archive, caller) for path in result.published)
    assert not recorded.exists() and run_files(caller) == [] and not (caller / "records").exists()
    (command_row,) = rows(read_history(caller, "SystemExit(7)", history=stored(archive, caller)).stdout)
    assert "exit 7" in command_row and revision[:12] in command_row
    (row,) = rows(read_history(caller, "test_selected", history=stored(archive, caller)).stdout)
    assert revision[:12] in row
    assert timing.publish(caller).published == [] and timing.publish(other).published == []


@pytest.mark.host_boundary
@pytest.mark.usefixtures("rclone")
def test_published_runs_hold_no_path_of_the_checkout_or_the_home(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    run_logged([sys.executable, "-c", "raise SystemExit(7)", str(caller / "case.py"), str(Path.home() / "tool")], caller, 30, tmp_path / "a.log")

    (published,) = [Path(path) for path in timing.publish(caller).published]

    text = published.read_text()
    assert str(caller) not in text and f"{Path.home()}/" not in text
    (operation,) = [event["operation"] for event in events(published) if event["type"] == "start"]
    assert operation["cwd"] == "." and operation["argv"][-2:] == ["./case.py", "~/tool"]


def test_publication_fails_when_the_worktrees_cannot_be_listed(tmp_path: Path) -> None:
    with pytest.raises(subprocess.CalledProcessError):
        timing.publish(tmp_path)


@pytest.mark.host_boundary
@pytest.mark.usefixtures("rclone")
def test_archived_history_reads_from_a_fresh_checkout(tmp_path: Path, archive: Path) -> None:
    caller, revision = committed_caller(tmp_path / "caller")
    run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, tmp_path / "a.log")
    timing.publish(caller)
    fresh = tmp_path / "fresh"
    subprocess.run(["git", "clone", "-q", str(caller), str(fresh)], check=True)

    (row,) = rows(read_history(fresh, "SystemExit(7)", history=stored(archive, caller)).stdout)

    assert revision[:12] in row and "exit 7" in row and not (fresh / "records").exists()


@pytest.mark.host_boundary
@pytest.mark.usefixtures("rclone")
def test_the_archive_files_a_repository_under_its_owner_and_name(tmp_path: Path, archive: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    git(caller, "remote", "add", "origin", "git@github.com:example-owner/example-repository.git")
    run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, tmp_path / "a.log")

    (published,) = timing.publish(caller).published

    assert Path(published).parent == archive / "example-owner" / "example-repository"
    assert timing.archive_target(caller) == f"{archive}/example-owner/example-repository"


def test_legacy_records_keep_their_actual_fields(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    store = caller / ".ai-review-ci/python/pytest-history"
    store.mkdir(parents=True)
    (store / "20261001T000000000000Z-0123456789ab.jsonl").write_text(
        '{"type": "session", "started": "2026-10-01T00:00:00+00:00", "commit": "0123456789abcdef", "dirty": false, "args": []}\n'
        '{"type": "start", "nodeid": "tests/test_old.py::test_old", "at": "2026-10-01T00:00:01+00:00"}\n'
        "not json\n"
    )

    history = read_history(caller, "test_old")

    (row,) = rows(history.stdout)
    assert "0123456789ab" in row and "unfinished" in row and "(no finish line recorded)" in row
    assert "interrupted" not in row
    assert "20261001T000000000000Z-0123456789ab.jsonl:3 is not a JSON record" in history.stderr
    assert "not json" not in history.stderr


def test_sampled_out_inherited_parent_still_records(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    run = caller / ".git" / timing.PENDING / "joined.jsonl"
    env = {**os.environ, timing.RUN_ENV: str(run), "TRACEPARENT": "00-" + "1" * 32 + "-" + "2" * 16 + "-00"}

    run_logged([sys.executable, "-c", "raise SystemExit(7)"], caller, 30, tmp_path / "out.log", env)

    (start,) = [event for event in events(run) if event["type"] == "start"]
    assert start["parent"] == "2" * 16
    assert [event["result"] for event in events(run) if event["type"] == "end"] == [{"exit": 7, "reported": 7}]


def test_capture_owned_outside_the_native_group_outlives_the_caller(tmp_path: Path) -> None:
    caller, _ = committed_caller(tmp_path / "caller")
    release = tmp_path / "release"
    survivor = textwrap.dedent(
        f"""
        import time
        from pathlib import Path
        from ai_review_ci import timing
        run = timing.Run(Path({str(caller)!r}))
        with run.span("capture", {{"kind": "capture", "argv": ["late", "capture"]}}) as span:
            while not Path({str(release)!r}).exists():
                time.sleep(0.05)
            span.set_attribute("ai_review_ci.result", '{{"exit": 0}}')
        run.close()
        """
    )
    launcher = f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {survivor!r}], start_new_session=True)"

    try:
        status = run_logged([sys.executable, "-c", launcher], caller, 30, tmp_path / "out.log")

        assert status == 0
        wait_for(lambda: "late capture" in read_history(caller, "late capture").stdout, "the surviving capture to start")
        (pending,) = rows(read_history(caller, "late capture").stdout)
        assert "unfinished" in pending and "(pending)" in pending
    finally:
        release.write_text("")
    wait_for(lambda: "exit 0" in read_history(caller, "late capture").stdout, "the surviving capture to close")
    (closed,) = rows(read_history(caller, "late capture").stdout)
    assert "pending" not in closed and "incomplete" not in closed
    (run,) = run_files(caller)
    assert [event["type"] for event in events(run) if event["type"] in {"run", "join", "close"}].count("close") == 2
