infra := justfile_directory() / ".."

[doc("Show available recipes.")]
[private]
default:
    @just -f {{quote(justfile())}} -d . --list

[doc("Check the syntax of one Haskell source file (no build or type checking).")]
[positional-arguments]
check-file file:
    #!/usr/bin/env python3
    import json
    import subprocess
    import sys
    from pathlib import Path

    source = Path(sys.argv[1])
    if not source.is_file() or source.suffix not in (".hs", ".lhs"):
        sys.exit(f"Expected one existing .hs or .lhs file: {source}")
    result = subprocess.run(
        ["timeout", "--kill-after=1s", "59s", "hlint",
         "--hint={{infra}}/tool-configs/hlint.yaml", "--json", "--", str(source)],
        stdout=subprocess.PIPE, text=True, check=False,
    )
    if result.returncode not in (0, 1) or not result.stdout.strip():
        sys.stdout.write(result.stdout)
        sys.exit(result.returncode or 1)
    findings = json.loads(result.stdout)
    if not isinstance(findings, list) or bool(findings) != (result.returncode == 1):
        print(result.stdout, file=sys.stderr)
        sys.exit("HLint did not return a consistent result.")
    errors = [item for item in findings if item["hint"].startswith("Parse error:")]
    for item in errors:
        print(f'{item["file"]}:{item["startLine"]}:{item["startColumn"]}: {item["hint"]}', file=sys.stderr)
    sys.exit(int(bool(errors)))

[doc("Run HLint on selected files or directories without building the Cabal project.")]
[private]
[positional-arguments]
_hlint +paths:
    @hlint --hint="{{infra}}/tool-configs/hlint.yaml" -- "$@"

[doc("Incrementally build a Cabal target, including test components by default.")]
[private]
_cabal-build target="all":
    @cabal build --enable-tests -- {{quote(target)}}

[doc("Run Cabal test suites with live output; defaults to every suite.")]
[private]
_cabal-test target="all:tests":
    @cabal test --enable-tests --test-show-details=direct -- {{quote(target)}}

[doc("Check supported staged syntax and report every unexamined file kind.")]
[private]
test-commit:
    @just -f "{{infra}}/justfiles/shared.just" -d . _local-check staged

[doc("Check supported outgoing committed syntax and report every unexamined file kind.")]
[private]
test-push:
    @just -f "{{infra}}/justfiles/shared.just" -d . _local-check push

[doc("Build the Cabal project and run its suites. HLint is a separate diagnostic.")]
[private]
test-ci: _cabal-build _cabal-test
