import json
import os
import secrets
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=dzackgarza@gmail.com", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        check=True,
    )


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _invoke_worker_cli(
    work: Path,
    bin_dir: Path,
    artifacts: Path,
    *,
    model: str = "auto",
    max_attempts: int = 3,
    publish_mode: str = "push",
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "ai_review_ci.cli",
            "run-itree-worker",
            "--repo",
            "dzackgarza/example",
            "--target",
            str(work),
            "--artifact-dir",
            str(artifacts),
            "--model",
            model,
            "--max-attempts",
            str(max_attempts),
            "--turn-timeout-seconds",
            "60",
            "--publish-mode",
            publish_mode,
            "--branch",
            "main",
        ],
        env=os.environ | {"PATH": f"{bin_dir}:{os.environ['PATH']}"},
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.fixture
def target_checkout(tmp_path: Path) -> tuple[Path, Path]:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=main", str(origin)], check=True)
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q", "-b", "main")
    _git(work, "config", "user.name", "Test")
    _git(work, "config", "user.email", "dzackgarza@gmail.com")
    _git(work, "config", "core.hooksPath", "/dev/null")
    (work / "README.md").write_text("# Target\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-qm", "initial")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "push", "-q", "origin", "main")
    return work, origin


def test_runner_selects_next_itree_issue_embeds_work_package_and_pushes_verified_commit(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    token = secrets.token_hex(8)
    issue_number = 245
    issue_url = f"https://github.com/dzackgarza/example/issues/{issue_number}"
    work_package = f"# Work package: dzackgarza/example#{issue_number}\nREQUIRED_TOKEN={token}\n#### Comment id=91\nVerify end-to-end commit for {token}.\n"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / "next.json").write_text(
        json.dumps({"number": issue_number, "title": f"Deliver {token}", "html_url": issue_url}),
        encoding="utf-8",
    )
    (state_dir / "work.md").write_text(work_package, encoding="utf-8")

    _write_executable(
        bin_dir / "itree",
        f"#!/usr/bin/env python3\nimport pathlib, sys\nstate = pathlib.Path({str(state_dir)!r})\n"
        f"if sys.argv[1:] == ['next', '--json', 'dzackgarza/example']:\n    sys.stdout.write((state / 'next.json').read_text()); sys.exit(0)\n"
        f"if sys.argv[1:] == ['work', 'dzackgarza/example#{issue_number}']:\n    sys.stdout.write((state / 'work.md').read_text()); sys.exit(0)\n"
        f"sys.exit(2)\n",
    )
    _write_executable(
        bin_dir / "opencode",
        "#!/usr/bin/env python3\nimport os, pathlib, subprocess, sys\nargs = sys.argv[1:]\n"
        "if args == ['models', '--standalone']:\n    print('ollama/qwen3.5:cloud\\nopencode/big-pickle\\nopencode/deepseek-v4.1-flash-free'); sys.exit(0)\n"
        "if args[:1] == ['run']:\n"
        "    assert args == ['run', '--standalone', '--auto', '--model', 'opencode/big-pickle'], args\n"
        "    assert 'OPENCODE_API_KEY' not in os.environ\n"
        "    marker = [line.split('=', 1)[1] for line in sys.stdin.read().splitlines() if line.startswith('REQUIRED_TOKEN=')][0]\n"
        "    pathlib.Path('delivered.txt').write_text(marker + '\\n')\n"
        "    subprocess.run(['git', 'add', 'delivered.txt'], check=True)\n"
        "    subprocess.run(['git', 'commit', '-qm', f'feat: deliver {marker}'], check=True); sys.exit(0)\n"
        "sys.exit(2)\n",
    )

    artifacts = tmp_path / "artifacts"
    summary_file = tmp_path / "step-summary.md"
    env = os.environ | {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "GITHUB_WORKSPACE": str(work),
        "GITHUB_REPOSITORY": "dzackgarza/example",
        "GITHUB_REF_NAME": "main",
        "GITHUB_STEP_SUMMARY": str(summary_file),
        "OPENCODE_API_KEY": "",
        "WORKER_ARTIFACT_DIR": str(artifacts),
        "WORKER_MODEL": "auto",
        "WORKER_MAX_ATTEMPTS": "3",
        "WORKER_TURN_TIMEOUT_SECONDS": "120",
        "WORKER_PUBLISH_MODE": "push",
    }
    result = subprocess.run(
        ["just", "-f", str(ROOT / "ci" / "runner.just"), "run-itree-worker"],
        cwd=work,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(work, "status", "--porcelain", "--untracked-files=all").stdout == ""
    assert _git(origin, "rev-parse", "refs/heads/main").stdout == _git(work, "rev-parse", "HEAD").stdout
    assert _git(origin, "show", "refs/heads/main:delivered.txt").stdout == f"{token}\n"
    prompt_saved = (artifacts / "prompt-attempt-1.md").read_text(encoding="utf-8")
    assert work_package in prompt_saved
    assert json.loads((artifacts / "selected-issue.json").read_text(encoding="utf-8")) == {
        "html_url": issue_url,
        "number": issue_number,
        "repo": "dzackgarza/example",
        "title": f"Deliver {token}",
    }
    assert f"+{token}" in (artifacts / "changes.patch").read_text(encoding="utf-8")
    summary_text = summary_file.read_text(encoding="utf-8")
    assert f"dzackgarza/example#{issue_number}" in summary_text and "opencode/big-pickle" in summary_text


def test_runner_forces_continuation_on_zero_commit_and_dirty_turns_until_clean_commit(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    start_head = _git(work, "rev-parse", "HEAD").stdout.strip()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / "attempt.txt").write_text("0", encoding="utf-8")

    _write_executable(
        bin_dir / "itree",
        "#!/usr/bin/env python3\nimport json, sys\n"
        "if sys.argv[1:] == ['next', '--json', 'dzackgarza/example']:\n"
        "    print(json.dumps({'number': 12, 'title': 'Fix parser', 'html_url': 'https://github.com/dzackgarza/example/issues/12'})); sys.exit(0)\n"
        "if sys.argv[1:] == ['work', 'dzackgarza/example#12']:\n    print('# Work package: dzackgarza/example#12'); sys.exit(0)\n"
        "sys.exit(2)\n",
    )
    _write_executable(
        bin_dir / "opencode",
        f"#!/usr/bin/env python3\nimport pathlib, subprocess, sys\nstate = pathlib.Path({str(state_dir)!r})\nargs = sys.argv[1:]\n"
        f"if args == ['models', '--standalone']:\n    print('opencode/deepseek-v4.1-flash-free'); sys.exit(0)\n"
        f"prompt = sys.stdin.read()\n"
        f"n = int((state / 'attempt.txt').read_text()) + 1\n"
        f"(state / 'attempt.txt').write_text(str(n))\n"
        f"if n == 1:\n    assert '--continue' not in args; print('Analysis only'); sys.exit(0)\n"
        f"if n == 2:\n"
        f"    assert '--continue' in args\n"
        f"    pathlib.Path('parser.py').write_text('x = 1\\n'); pathlib.Path('leftover.tmp').write_text('debris\\n'); sys.exit(0)\n"
        f"assert '--continue' in args and 'parser.py' in prompt and 'leftover.tmp' in prompt\n"
        f"pathlib.Path('leftover.tmp').unlink()\n"
        f"subprocess.run(['git', 'add', 'parser.py'], check=True)\n"
        f"subprocess.run(['git', 'commit', '-qm', 'fix: parser'], check=True)\n",
    )

    artifacts = tmp_path / "artifacts"
    result = _invoke_worker_cli(
        work,
        bin_dir,
        artifacts,
        model="opencode/deepseek-v4.1-flash-free",
        max_attempts=3,
        publish_mode="local",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    records = [json.loads(line) for line in (artifacts / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(item["attempt"], item["mode"], item["outcome"]) for item in records] == [
        (1, "initial", "no_commit"),
        (2, "continue", "dirty_tree"),
        (3, "continue", "committed"),
    ]
    assert _git(origin, "rev-parse", "refs/heads/main").stdout.strip() == start_head
    assert _git(work, "show", "HEAD:parser.py").stdout == "x = 1\n"


def test_runner_fails_nonzero_when_agent_exhausts_attempts_without_commit(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, origin = target_checkout
    start_head = _git(work, "rev-parse", "HEAD").stdout.strip()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    _write_executable(
        bin_dir / "itree",
        "#!/usr/bin/env python3\nimport json, sys\n"
        "if sys.argv[1] == 'next':\n"
        "    print(json.dumps({'number': 7, 'title': 'Unfinished', 'html_url': 'https://github.com/dzackgarza/example/issues/7'})); sys.exit(0)\n"
        "print('# Work package: dzackgarza/example#7')\n",
    )
    _write_executable(
        bin_dir / "opencode",
        "#!/usr/bin/env python3\nimport sys\n"
        "if sys.argv[1:] == ['models', '--standalone']:\n    print('opencode/big-pickle'); sys.exit(0)\n"
        "sys.stdin.read(); print('Still thinking...')\n",
    )

    artifacts = tmp_path / "artifacts"
    result = _invoke_worker_cli(work, bin_dir, artifacts, max_attempts=2, publish_mode="push")

    assert result.returncode == 1
    assert _git(work, "rev-parse", "HEAD").stdout.strip() == start_head
    assert _git(origin, "rev-parse", "refs/heads/main").stdout.strip() == start_head
    records = [json.loads(line) for line in (artifacts / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(item["attempt"], item["mode"], item["outcome"]) for item in records] == [
        (1, "initial", "no_commit"),
        (2, "continue", "no_commit"),
    ]


def test_empty_ready_queue_exits_zero_without_invoking_opencode(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    opencode_called = tmp_path / "opencode-called"

    _write_executable(
        bin_dir / "itree",
        "#!/usr/bin/env python3\nimport sys\n"
        "if sys.argv[1:] == ['next', '--json', 'dzackgarza/example']:\n    print('{}'); sys.exit(0)\n"
        "if sys.argv[1:] == ['next', 'dzackgarza/example']:\n    print('No ready work units found. Blocked open work units:\\n  #9 Blocked item'); sys.exit(0)\n"
        "sys.exit(2)\n",
    )
    _write_executable(
        bin_dir / "opencode",
        f"#!/usr/bin/env python3\nimport pathlib, sys\npathlib.Path({str(opencode_called)!r}).write_text('called'); sys.exit(99)\n",
    )

    artifacts = tmp_path / "artifacts"
    result = _invoke_worker_cli(work, bin_dir, artifacts)

    assert result.returncode == 0, result.stdout + result.stderr
    assert not opencode_called.exists()
    assert json.loads((artifacts / "selected-issue.json").read_text(encoding="utf-8")) == {"status": "empty"}
    assert "No ready work units found" in (artifacts / "summary.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(("itree_exit", "model"), [(3, "auto"), (0, "opencode/unavailable-model")])
def test_itree_failure_or_unavailable_model_fails_loudly(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
    itree_exit: int,
    model: str,
) -> None:
    work, _ = target_checkout
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    run_called = tmp_path / "opencode-run-called"

    _write_executable(
        bin_dir / "itree",
        f"#!/usr/bin/env python3\nimport json, sys\n"
        f"if {itree_exit} != 0:\n    sys.stderr.write('Error: missing root ledger\\n'); sys.exit({itree_exit})\n"
        f"if sys.argv[1] == 'next':\n    print(json.dumps({{'number': 3, 'title': 'Item', 'html_url': 'https://github.com/dzackgarza/example/issues/3'}})); sys.exit(0)\n"
        f"print('# Work package: dzackgarza/example#3')\n",
    )
    _write_executable(
        bin_dir / "opencode",
        f"#!/usr/bin/env python3\nimport pathlib, sys\n"
        f"if sys.argv[1:] == ['models', '--standalone']:\n    print('opencode/big-pickle'); sys.exit(0)\n"
        f"pathlib.Path({str(run_called)!r}).write_text('called'); sys.exit(0)\n",
    )

    artifacts = tmp_path / "artifacts"
    result = _invoke_worker_cli(work, bin_dir, artifacts, model=model, max_attempts=2, publish_mode="local")

    assert result.returncode == 1
    assert not run_called.exists()


def test_push_failure_exits_nonzero_and_retains_artifacts(
    tmp_path: Path,
    target_checkout: tuple[Path, Path],
) -> None:
    work, _ = target_checkout
    _git(work, "remote", "set-url", "origin", str(tmp_path / "missing-origin.git"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    _write_executable(
        bin_dir / "itree",
        "#!/usr/bin/env python3\nimport json, sys\n"
        "if sys.argv[1] == 'next':\n"
        "    print(json.dumps({'number': 19, 'title': 'Push fail', 'html_url': 'https://github.com/dzackgarza/example/issues/19'})); sys.exit(0)\n"
        "print('# Work package: dzackgarza/example#19')\n",
    )
    _write_executable(
        bin_dir / "opencode",
        "#!/usr/bin/env python3\nimport pathlib, subprocess, sys\n"
        "if sys.argv[1:] == ['models', '--standalone']:\n    print('opencode/big-pickle'); sys.exit(0)\n"
        "sys.stdin.read()\n"
        "pathlib.Path('fixed.py').write_text('ok = 1\\n')\n"
        "subprocess.run(['git', 'add', 'fixed.py'], check=True)\n"
        "subprocess.run(['git', 'commit', '-qm', 'fix: issue 19'], check=True)\n",
    )

    artifacts = tmp_path / "artifacts"
    result = _invoke_worker_cli(work, bin_dir, artifacts, max_attempts=2, publish_mode="push")

    assert result.returncode == 1
    assert (artifacts / "selected-issue.json").is_file()
    assert (artifacts / "attempts.jsonl").is_file()
    assert "+ok = 1" in (artifacts / "changes.patch").read_text(encoding="utf-8")
    assert "git push failed" in (artifacts / "summary.md").read_text(encoding="utf-8")


def test_inspect_worktree_rejects_non_fast_forward_history_rewrite(
    target_checkout: tuple[Path, Path],
) -> None:
    from ai_review_ci.opencode_itree import _inspect_worktree

    work, _ = target_checkout
    start_head = _git(work, "rev-parse", "HEAD").stdout.strip()
    (work / "README.md").write_text("# Rewritten\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-q", "--amend", "-m", "amended initial")
    verification = _inspect_worktree(work, start_head, os.environ)
    assert type(verification).__name__ == "TurnNonFastForward"
