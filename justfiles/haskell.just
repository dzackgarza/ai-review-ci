infra := justfile_directory() / ".."
justfiles := infra / "justfiles"

[doc("Check staged Haskell changes using shared local policy")]
[private]
test-commit:
    @just -f {{justfile()}} -d . _haskell-toolchain
    @just -f {{justfiles}}/shared.just -d . _local-check staged

[doc("Check outgoing Haskell changes using shared local policy")]
[private]
test-push:
    @just -f {{justfile()}} -d . _haskell-toolchain
    @just -f {{justfiles}}/shared.just -d . _local-check push

[doc("Run Haskell compiler, tests, lint, formatting, and shared CI diagnostics")]
[private]
test-ci:
    @LANG=C.UTF-8 LC_ALL=C.UTF-8 python3 "{{justfile_directory()}}/../scripts/ci-triage.py" haskell

[private]
_haskell-tests:
    #!/usr/bin/env bash
    set -euo pipefail
    export LANG=C.UTF-8 LC_ALL=C.UTF-8
    if [[ -f stack.yaml ]]; then
        stack test --no-terminal
    elif [[ -f cabal.project ]] || compgen -G '*.cabal' >/dev/null; then
        cabal test all
    else
        echo 'Haskell QC: expected stack.yaml or a Cabal project' >&2
        exit 2
    fi

[private]
_haskell-typecheck:
    #!/usr/bin/env bash
    set -euo pipefail
    export LANG=C.UTF-8 LC_ALL=C.UTF-8
    if [[ -f stack.yaml ]]; then
        stack build --no-terminal --test --no-run-tests --ghc-options='-Wall -Werror'
    elif [[ -f cabal.project ]] || compgen -G '*.cabal' >/dev/null; then
        cabal build all --ghc-options='-Wall -Werror'
    else
        echo 'Haskell QC: expected stack.yaml or a Cabal project' >&2
        exit 2
    fi

[private]
_haskell-hlint:
    #!/usr/bin/env bash
    set -euo pipefail
    command -v hlint >/dev/null || { echo 'Haskell QC requires HLint' >&2; exit 127; }
    mapfile -d '' -t sources < <(git ls-files -z -- '*.hs' '*.lhs')
    if ((${#sources[@]})); then hlint "${sources[@]}"; fi

[private]
_haskell-format:
    #!/usr/bin/env bash
    set -euo pipefail
    command -v ormolu >/dev/null || { echo 'Haskell QC requires Ormolu' >&2; exit 127; }
    mapfile -d '' -t sources < <(git ls-files -z -- '*.hs' '*.lhs')
    if ((${#sources[@]})); then ormolu --mode check "${sources[@]}"; fi

[doc("Verify mandatory Haskell compiler, editor, lint, and navigation tools")]
[private]
_haskell-toolchain:
    @python3 "{{justfile_directory()}}/../src/ai_review_ci/haskell_toolchain.py" --root .

[doc("Prepare the mandatory Haskell development tools outside the focused feedback loop")]
[private]
prepare:
    #!/usr/bin/env bash
    set -euo pipefail
    command -v ghcup >/dev/null || { echo 'Install GHCup first: https://www.haskell.org/ghcup/' >&2; exit 127; }
    ghcup install ghc 9.6.7 --set
    ghcup install hls
    ghcup install stack
    stack install hlint ormolu ghcid
    command -v ctags >/dev/null || { echo 'Install universal-ctags through the system package manager' >&2; exit 127; }
    python3 "{{justfile_directory()}}/../src/ai_review_ci/haskell_toolchain.py" --root .
