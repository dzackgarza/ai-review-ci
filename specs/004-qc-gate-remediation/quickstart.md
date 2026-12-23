# Quickstart validation: QC gate remediation

**Feature**: `specs/004-qc-gate-remediation`

These are the focused checks planned for future implementation units. They use
the existing `just test-file FILE` runner and prepared repository environment;
no registry/container build is required for this planning deliverable.

## Retention (#570, Unit 1)

```bash
just test-file tests/test_artifact_retention.py
```

Expected: the real temporary consumer repositories assert the exact registered
origins/roots (`dzackgarza/zettlr-pandoc` `release/`,
`dzackgarza/visual-tikz-editor` `test-results/`,
`dzackgarza/math-flashcards` `desktop/test-artifacts/` and XDG
`$XDG_DATA_HOME/math-flashcards/releases/release-*` with active pointer
`$XDG_DATA_HOME/math-flashcards/active`) and remove stale registered output and
an obsolete inactive XDG release through both the shared push recipe and direct
`ai-review-ci local-check --scope push`; they assert printed removals/failures,
unchanged tracked/index/refs, recent/active/running/tracked/unignored/symlink/
nested-Git/invalid-active-pointer and foreign-origin protection, no cleanup on
failed syntax and idempotent repeat. Verify the documented contract in
`README.md` matches these outcomes.

## Just introspection (#566, Units 2-3)

```bash
just test-file tests/test_doctor.py
```

Expected: doctor reports explicit-attribute violations for comment-only public
recipes, does not treat underscore-only names as explicit `[private]`,
interprets combined attributes/aliases/selected defaults through Just's compiled
dump, keeps existing root-recipe file/line evidence, reports imported recipe
violations without fabricating a root-file location and records the provenance
gap, and executes no target recipe body.

## Downstream gate test reduction (#565, Units 4-6)

```bash
just test-file tests/test_justfiles.py
just test-file tests/test_hooks.py
just test-file tests/test_sage_local_check.py
```

The local focused `just test-file tests/test_sage_local_check.py` covers only
the unmarked missing-runtime cases because `pyproject.toml` excludes
`sage_boundary` from the default selection. Preserve `@pytest.mark.sage_boundary`
markers and verify the existing hosted prepared owner `ci.yml` job
`sage-syntax-boundary` (container `ghcr.io/dzackgarza/sage:develop`,
`just -f ci/runner.just setup-infra`, coverage installed in the Sage
interpreter, `pytest -q tests/test_sage_local_check.py -m sage_boundary`) passes
for the marked selection; no local Sage preparation recipe is added.

Expected: all retained real-repository cases pass, the affected consumer test
modules that import shared helpers from the reduced files import/collect without
error, and every baseline test function and distinct class row
R01-R24/H01-H24/S01-S12 in `research.md` has a named retained witness
assertion. Update the before/after `Test reduction census` section in
`research.md` (definitions, fixture code/lines, custom policy checks). Compute
the final census over the three files and their replacement fixture module:

```bash
python3 - <<'PY'
import ast, pathlib
paths = [pathlib.Path(p) for p in (
    "tests/test_justfiles.py", "tests/test_hooks.py",
    "tests/test_sage_local_check.py", "tests/qc_downstream_fixture.py",
)]
for path in paths:
    tree = ast.parse(path.read_text())
    tests = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    print(path, len(tests), len(path.read_text().splitlines()))
PY
```

Expected: at most 20 top-level test functions in the three test files, the
`research.md` census records before/after test-definition, fixture-code/line and
custom-policy-check counts, and every baseline function and failure class maps
to a named retained witness assertion.

## Existing native uv resolution (#567)

No new implementation is planned. Preserve the existing focused regression:

```bash
just test-file tests/test_qc_native_dependencies.py
```

External #567 acceptance remains with active native run `409ac9e8` and its
recorded consumer/source owners; this quickstart does not substitute for it.
