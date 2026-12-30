"""Check the files that a commit stages or a push publishes, within the budget of the fast loop.

Python, Sage, JSON and TOML files are parsed; local_feedback then finds the defects that
the change introduces and, for a push, runs the tests that can refute it. local_lean compiles
the Lean files of the change and the files that import them.
Use ai-review-ci local-check --scope staged|push. Read Git blobs, never the worktree.
The pre-push hook sets AI_REVIEW_CI_PRE_PUSH_REMOTE and leaves the outgoing refs
on stdin; a manual push check compares HEAD with its tracked upstream.
GIT_INDEX_FILE is retained because git commit --only supplies a temporary index.
"""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from functools import cache
from pathlib import Path
from typing import Literal

from ai_review_ci import local_feedback, local_lean
from ai_review_ci.local_feedback import Change

SYNTAX_SUFFIXES = (".py", ".pyi", ".json", ".toml", ".sage")


def interpreter(path: str, content: bytes) -> str | None:
	"""Recognize Python and POSIX shell scripts from their Git blob, not the worktree."""
	if path.endswith((".py", ".pyi")):
		return "python"
	if path.endswith(".sh"):
		return "shell"
	first = content.split(b"\n", 1)[0].decode("utf-8", "replace")
	if not first.startswith("#!"):
		return None
	if re.search(r"(?:^|/|\s)(?:python(?:[0-9.]+)?)(?:\s|$)", first):
		return "python"
	if re.search(r"(?:^|/|\s)(?:sh|bash|dash|zsh)(?:\s|$)", first):
		return "shell"
	return None


def parse_sage(candidates: list[tuple[str, str]]) -> int:
	"""Preparse and compile candidate blobs using the installed Sage runtime.

	Resolve the host launcher before changing directories. Running the tracked
	helper relative to its own directory also works in the Sage Docker launcher;
	the caller worktree need not be mounted because blobs use stdin. A successful
	launch is not sufficient: require the helper's completed-batch result.
	"""
	sage = shutil.which(os.environ.get("SAGE_BIN", "sage"))
	if sage is None:
		raise ValueError("Sage syntax checking requires executable SAGE_BIN or sage on PATH")
	helper = Path(__file__).with_name("check-sage-syntax.py")
	if not helper.is_file():
		helper = Path(__file__).resolve().parents[2] / "scripts/check-sage-syntax.py"
	result = subprocess.run(
		[os.path.abspath(sage), helper.name],
		input=json.dumps(candidates), text=True, stdout=subprocess.PIPE,
		cwd=helper.parent, check=False,
	)
	if result.returncode:
		print(result.stdout, end="", file=sys.stderr)
		raise ValueError(f"Sage launcher {sage} exited with status {result.returncode}")
	lines = result.stdout.splitlines()
	prefix = "AI_REVIEW_CI_SAGE_SYNTAX_ERRORS="
	if not lines or not lines[-1].startswith(prefix):
		print(result.stdout, end="", file=sys.stderr)
		raise ValueError("Sage helper did not return a completed syntax result")
	count = lines[-1].removeprefix(prefix)
	if not count.isascii() or not count.isdecimal() or int(count) > len(candidates):
		print(result.stdout, end="", file=sys.stderr)
		raise ValueError("Sage helper returned an invalid syntax result")
	if len(lines) > 1:
		print("\n".join(lines[:-1]))
	return int(count)


def git(*args):
	return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout


def commit_oid(oid):
	"""Peel a ref to a commit; None for a missing, deleted or non-commit ref.

	Missing upstreams are normal on new branches, so probing them must never
	print Git's fatal diagnostic during an otherwise successful check.
	"""
	if not oid or set(oid) == {"0"}:
		return None
	result = subprocess.run(
		["git", "rev-parse", "--verify", oid + "^" + "{" + "commit" + "}"],
		stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
	)
	return result.stdout.decode().strip() if result.returncode == 0 else None


def push_base(commit, remote_oid, remote):
	"""A local base for the push, found without fetching or walking history.

	A manual push check uses the tracked upstream to avoid re-auditing an
	already-published feature branch from main. With no known remote base,
	the newest commit bounds initial publication; CI checks the complete tree.
	"""
	if remote_oid and (base := commit_oid(remote_oid)):
		return base
	if remote_oid is None and (upstream := commit_oid("@{upstream}")):
		return upstream
	for candidate in (
		f"refs/remotes/{remote}/HEAD",
		f"refs/remotes/{remote}/main",
		f"refs/remotes/{remote}/master",
		"refs/remotes/origin/main",
		"refs/heads/main",
	):
		if candidate_oid := commit_oid(candidate):
			try:
				base = git("merge-base", commit, candidate_oid).decode().strip()
			except subprocess.CalledProcessError:
				continue
			if base != commit:
				return base
	return commit_oid(f"{commit}^")


def diff_changes(version: str, base: str | None, *arguments: str) -> list[Change]:
	"""Changed files of one diff, each with its path at the base."""
	fields = iter(os.fsdecode(git("diff", "--name-status", "--find-renames", "--diff-filter=ACMR", "-z", *arguments)).split("\0"))
	changes = []
	for status in fields:
		if not status:
			continue
		old_path = next(fields)
		path = next(fields) if status[0] in "CR" else old_path
		changes.append(Change(path, old_path, version, base))
	return changes


def push_ranges() -> list[tuple[str, str | None]]:
	"""Every outgoing commit with its base."""
	remote = os.environ.get("AI_REVIEW_CI_PRE_PUSH_REMOTE")
	if remote is None:
		refs = [(commit, None) for commit in [commit_oid("HEAD")] if commit]
	else:
		refs = []
		for line in sys.stdin.buffer:
			parts = line.decode("utf-8", errors="surrogateescape").split()
			if len(parts) != 4:
				raise ValueError("Malformed Git pre-push ref update")
			_, local_oid, _, remote_oid = parts
			if commit := commit_oid(local_oid):
				refs.append((commit, remote_oid))
	return list(dict.fromkeys((commit, push_base(commit, remote_oid, remote or "origin")) for commit, remote_oid in refs))


def push_changes(ranges: list[tuple[str, str | None]]) -> list[Change]:
	"""Files changed by every outgoing ref, read from the committed trees."""
	changes = []
	for commit, base in ranges:
		if base is None:
			names = os.fsdecode(git("ls-tree", "-r", "--name-only", "-z", commit)).split("\0")
			changes.extend(Change(name, name, commit, None) for name in names if name)
		else:
			changes.extend(diff_changes(commit, base, base, commit))
	return changes


def candidate_blob(path: str, version: str) -> bytes | None:
	"""Read an optional blob from the candidate, not from the worktree."""
	ref = "" if version == "index" else version
	result = subprocess.run(
		["git", "cat-file", "blob", f"{ref}:{path}"], stdout=subprocess.PIPE,
		stderr=subprocess.DEVNULL, check=False,
	)
	return result.stdout if result.returncode == 0 else None


@cache
def highlight_extensions(version: str) -> frozenset[str]:
	"""Identify the root grammar's native highlighting inputs, not programs.

	The canonical QC scope already excludes test/highlight; Tree-sitter's own
	parser suite checks these inputs against the grammar under development.
	Only a declared grammar with a tracked grammar definition and query qualifies.
	"""
	manifest = candidate_blob("tree-sitter.json", version)
	if manifest is None or candidate_blob("grammar.js", version) is None:
		return frozenset()
	try:
		config = json.loads(manifest)
	except ValueError:
		return frozenset()
	if not isinstance(config, dict) or not isinstance(config.get("grammars"), list):
		return frozenset()
	extensions: set[str] = set()
	for grammar in config["grammars"]:
		if not isinstance(grammar, dict) or grammar.get("path", ".") != ".":
			continue
		query = grammar.get("highlights")
		file_types = grammar.get("file-types")
		if not isinstance(query, str) or not isinstance(file_types, list):
			continue
		if candidate_blob(query, version) is None:
			continue
		extensions.update(f".{kind}" for kind in file_types if isinstance(kind, str))
	return frozenset(extensions)


def is_highlight_input(path: str, version: str) -> bool:
	return (
		path.startswith("test/highlight/")
		and path.endswith((".py", ".pyi", ".sage"))
		and any(path.endswith(suffix) for suffix in highlight_extensions(version))
	)


def parse(path, content):
	text = content.decode("utf-8-sig")
	if path.endswith((".py", ".pyi")):
		ast.parse(text, filename=path)
	elif path.endswith(".json"):
		json.loads(text)
	elif path.endswith(".toml"):
		tomllib.loads(text)


def local_check(*, scope: Literal["staged", "push"]) -> None:
	"""Check the Git candidate within the time budget and explicitly report unexamined files."""
	deadline = local_feedback.budget()
	try:
		if scope == "staged":
			ranges = [("index", commit_oid("HEAD"))]
			changes = diff_changes("index", commit_oid("HEAD"), "--cached")
		else:
			ranges = push_ranges()
			changes = push_changes(ranges)
	except (ValueError, UnicodeError, subprocess.CalledProcessError) as error:
		sys.exit(f"Cannot inspect candidate source: {error}")

	checked = errors = environment_errors = 0
	sage_candidates = []
	unexamined = []
	for path, version in dict.fromkeys((change.path, change.version) for change in changes):
		content = candidate_blob(path, version)
		kind = interpreter(path, content) if content is not None else None
		if not path.endswith(SYNTAX_SUFFIXES) and kind is None:
			if path.endswith((*local_feedback.SCRIPT, ".lean")):
				continue
			unexamined.append((path, "unsupported syntax"))
			continue
		if is_highlight_input(path, version):
			unexamined.append((path, "grammar highlighting input"))
			continue
		try:
			if content is None:
				raise subprocess.CalledProcessError(1, ["git", "cat-file", "blob", path])
			if kind == "shell":
				result = subprocess.run(["bash", "-n"], input=content, capture_output=True, check=False)
				if result.returncode:
					raise SyntaxError(result.stderr.decode("utf-8", "replace").strip())
			elif kind == "python":
				ast.parse(content.decode("utf-8-sig"), filename=path)
			if path.endswith(".sage"):
				sage_candidates.append((path, content.decode("utf-8-sig")))
				continue
			elif kind is None:
				parse(path, content)
		except (SyntaxError, UnicodeError, json.JSONDecodeError, tomllib.TOMLDecodeError, subprocess.CalledProcessError) as error:
			print(f"{path}: {error}", file=sys.stderr)
			errors += 1
		checked += 1
		print(f"Checked: {path}")
	if sage_candidates:
		try:
			errors += parse_sage(sage_candidates)
		except (OSError, ValueError) as error:
			print(
				f"ERROR: SAGE_BIN environment is unavailable: {error}. "
				"No completed Sage syntax result; this is not a judgment of the Sage source. "
				"Repair the Sage runtime or wait for its rebuild to finish, then retry.",
				file=sys.stderr,
			)
			environment_errors += 1
			unexamined.extend((path, "Sage runtime unavailable") for path, _ in sage_candidates)
		else:
			checked += len(sage_candidates)
			for path, _ in sage_candidates:
				print(f"Checked: {path}")
	for path, reason in unexamined:
		print(f"Not checked ({reason}): {path}")
	print(f"{'Push' if scope == 'push' else 'Staged'} syntax: {checked} file(s) checked; {errors} syntax error(s); {len(unexamined)} file(s) not checked; {environment_errors} environment failure(s).")
	if errors or environment_errors:
		sys.exit(1)
	candidates = [change for change in changes if not is_highlight_input(change.path, change.version)]
	defects = local_feedback.lint(candidates, candidate_blob, deadline)
	if scope == "push" and not defects:
		defects = local_feedback.verify(candidates)
	try:
		# Lean has its own full step budget; preceding lint and tests must not consume it.
		defects += local_lean.check(ranges, scope, [change.path for change in changes], local_feedback.budget())
	except subprocess.CalledProcessError as error:
		sys.exit(f"Cannot inspect the Lean files of the candidate: {error}")
	print(f"{'Push' if scope == 'push' else 'Staged'} feedback: {defects} defect(s) that this change introduces. Full suites run in CI.")
	sys.exit(bool(defects))
