"""Execute a GitHub run step inside the ordinary Sage caller container.

Persist only container-local command-file environment and PATH changes.
Never publish consumer-controlled environment changes to the host runner.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def updates(text: str) -> dict[str, str]:
    lines = iter(text.splitlines())
    result = {}
    for line in lines:
        if not line:
            continue
        if "=" in line and ("<<" not in line or line.index("=") < line.index("<<")):
            name, value = line.split("=", 1)
        elif "<<" in line:
            name, end = line.split("<<", 1)
            body = []
            for value_line in lines:
                if value_line == end:
                    break
                body.append(value_line)
            else:
                raise ValueError("Unterminated GitHub environment command")
            value = "\n".join(body)
        else:
            raise ValueError("Malformed GitHub environment command")
        if not name or "\x00" in name or "\x00" in value:
            raise ValueError("Invalid GitHub environment command")
        if not name.startswith(("GITHUB_", "RUNNER_")) and name != "NODE_OPTIONS":
            result[name] = value
    return result


def main() -> int:
    state = Path("/opt/ai-review-ci/step-state")
    state.mkdir(exist_ok=True)
    persisted = state / "environment.json"
    paths = state / "paths.json"
    env = os.environ.copy()
    previous = json.loads(persisted.read_text()) if persisted.exists() else {}
    path_entries = json.loads(paths.read_text()) if paths.exists() else []
    env.update(previous)
    env["PATH"] = os.pathsep.join([*path_entries, env["PATH"]])
    env["RUNNER_TEMP"] = "/tmp/ai-review-ci-runner"
    env["GITHUB_EVENT_PATH"] = env["RUNNER_TEMP"] + "/event.json"
    with tempfile.TemporaryDirectory(prefix="step-", dir=state) as directory:
        step = Path(directory)
        for name in ("GITHUB_ENV", "GITHUB_PATH", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
            command_file = step / name
            command_file.touch()
            env[name] = str(command_file)
        script = step / "script.sh"
        script.write_bytes(sys.stdin.buffer.read())
        result = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)], env=env)
        previous.update(updates((step / "GITHUB_ENV").read_text()))
        for entry in (step / "GITHUB_PATH").read_text().splitlines():
            if entry:
                path_entries = [entry, *(path for path in path_entries if path != entry)]
        persisted.write_text(json.dumps(previous))
        paths.write_text(json.dumps(path_entries))
        (state / "last-output").write_bytes((step / "GITHUB_OUTPUT").read_bytes())
        (state / "last-summary").write_bytes((step / "GITHUB_STEP_SUMMARY").read_bytes())
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
