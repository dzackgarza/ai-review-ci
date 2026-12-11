import json
from pathlib import Path

from tests.test_justfiles import ROOT, run_just


def test_knip_follows_static_site_island_entry(tmp_path: Path) -> None:
    entry = tmp_path / "content/_islands/collection/main.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text('import { mount } from "island-ui";\nmount();\n')
    dependencies = {"island-ui": "1.0.0", "unused-ui": "1.0.0"}
    (tmp_path / "package.json").write_text(json.dumps({"name": "site", "devDependencies": dependencies}))
    for name, version in dependencies.items():
        module = tmp_path / "node_modules" / name
        module.mkdir(parents=True)
        (module / "package.json").write_text(json.dumps({"name": name, "version": version, "type": "module"}))
        (module / "index.js").write_text("export function mount() {}\n")

    result = run_just(ROOT / "justfiles/bun.just", tmp_path, "_knip")
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "unused-ui" in output
    assert "island-ui" not in output
