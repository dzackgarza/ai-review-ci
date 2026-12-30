"""A stand-in for `docker` that keeps containers in a JSON file."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile


VALUED = {"--net", "--user", "--entrypoint", "-v", "--env", "-e", "--name", "--label", "--restart", "--publish", "-w", "--format"}
Containers = dict[str, dict[str, str]]


def install(bin_dir: Path, state: Path, containers: Containers | None = None) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    (state / "containers.json").write_text(json.dumps(containers or {}))
    docker = bin_dir / "docker"
    docker.write_text(f"#!/bin/sh\nexec {sys.executable} {Path(__file__).resolve()} {state} \"$@\"\n")
    docker.chmod(0o755)
    return state


def calls(state: Path) -> list[list[str]]:
    record = state / "calls.jsonl"
    if not record.exists():
        return []
    return [json.loads(line) for line in record.read_text().splitlines()]


def containers(state: Path) -> Containers:
    return json.loads((state / "containers.json").read_text())


def _split(args: list[str]) -> tuple[dict[str, list[str]], list[str]]:
    options: dict[str, list[str]] = {}
    index = 0
    while index < len(args) and args[index].startswith("-"):
        if args[index] in VALUED:
            options.setdefault(args[index], []).append(args[index + 1])
            index += 2
        else:
            options.setdefault(args[index], []).append("")
            index += 1
    return options, args[index:]


def _main(state: Path, args: list[str]) -> int:
    if args[0] == "info":
        print("[name=rootless]" if (state / "rootless").exists() else "[name=seccomp,profile=builtin]")
        return 0
    with (state / "calls.jsonl").open("a") as record:
        record.write(json.dumps(args) + "\n")
    store = state / "containers.json"
    known: Containers = json.loads(store.read_text())
    verb, rest = args[0], args[1:]
    options, operands = _split(rest)
    if verb == "ps":
        print("\n".join(known))
        return 0
    if verb in {"inspect", "start", "stop", "exec", "rename"} and operands[0] not in known:
        print(f"no such container: {operands[0]}", file=sys.stderr)
        return 1
    if verb == "inspect":
        container = known[operands[0]]
        template = options["--format"][0]
        if template == "{{.Config.Image}}":
            print(container["image"])
            return 0
        print(container["running"] if template == "{{.State.Running}}" else container[template.split('"')[1]])
        return 0
    if verb in {"start", "stop"}:
        known[operands[0]]["running"] = "true" if verb == "start" else "false"
    elif verb == "rename":
        known[operands[1]] = known.pop(operands[0])
    elif verb == "rm":
        known.pop(operands[0], None)
    elif verb == "run" and "-d" in options:
        labels = dict(label.split("=", 1) for label in options["--label"])
        known[options["--name"][0]] = {"running": "true", "image": operands[0], **labels}
    elif verb == "run" and "remote.origin.url" in " ".join(operands):
        checkouts = state / "checkouts.txt"
        if checkouts.exists():
            print(checkouts.read_text(), end="")
    elif verb == "run" and "tar -cf" in " ".join(operands):
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|"):
            pass
    elif verb == "exec" and known[operands[0]]["running"] != "true":
        print(f"container {operands[0]} is not running", file=sys.stderr)
        return 1
    elif verb == "exec" and (operands[1] == "setsid" or operands[1:3] == ["/bin/sh", "-c"]):
        environment = {"PATH": os.environ["PATH"]}
        for entry in options.get("-e", []):
            name, value = entry.split("=", 1)
            if name != "PATH":
                environment[name] = value
        workdir = options.get("-w", [os.getcwd()])[0]
        return subprocess.run(operands[1:], cwd=workdir, env=environment, check=False).returncode
    store.write_text(json.dumps(known))
    return 0


if __name__ == "__main__":
    sys.exit(_main(Path(sys.argv[1]), sys.argv[2:]))
