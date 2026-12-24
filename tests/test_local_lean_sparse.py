"""The comparison with the base writes only the files that a sparse worktree has."""

from pathlib import Path

from ai_review_ci.local_lean import snapshot
from tests.test_development_tiers import git
from tests.test_local_feedback import published


def test_snapshot_leaves_out_what_a_sparse_worktree_leaves_out(tmp_path: Path) -> None:
    published(tmp_path, {"Demo/Base.lean": "def base := 1\n", "site/large.html": "large\n"})
    for version in ("index", "HEAD"):
        with snapshot(tmp_path, version) as tree:
            assert (tree / "site/large.html").is_file()
    git(tmp_path, "sparse-checkout", "set", "--no-cone", "/*", "!/site/")
    for version in ("index", "HEAD"):
        with snapshot(tmp_path, version) as tree:
            assert (tree / "Demo/Base.lean").read_text() == "def base := 1\n"
            assert not (tree / "site").exists()
